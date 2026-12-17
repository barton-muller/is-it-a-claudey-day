"""Parse Claude Code transcripts into per-project, per-day token usage."""
import json
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

DEFAULT_ROOT = Path.home() / ".claude" / "projects"


@dataclass
class Usage:
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cache_write_5m: int = 0
    cache_write_1h: int = 0

    def add(self, o: "Usage"):
        for f in self.__dataclass_fields__:
            setattr(self, f, getattr(self, f) + getattr(o, f))

    @property
    def total(self):
        return self.input + self.output + self.cache_read + self.cache_write_5m + self.cache_write_1h


@dataclass
class Bucket:
    """Usage keyed by model, for one (project, day)."""
    by_model: dict = field(default_factory=lambda: defaultdict(Usage))


_root_cache: dict = {}


def _git_root(path: Path) -> Path | None:
    if path in _root_cache:
        return _root_cache[path]
    r = None
    for d in (path, *path.parents):
        if (d / ".git").exists():
            r = d
            break
        if d == Path.home():
            break
    _root_cache[path] = r
    return r


def project_name(cwd: str | None, folder: str, home: str | None = None) -> str:
    """Project = git root of the real cwd (folder names are lossy: '-' replaces '/' and '.').
    Falls back to the path under ~ when the directory is gone or not in a repo."""
    home = home or str(Path.home())
    if not cwd:
        return folder
    root = _git_root(Path(cwd)) if Path(cwd).exists() else None
    p = str(root or cwd)
    p = p[len(home) + 1:] if p.startswith(home + "/") else p
    parts = p.lstrip("/").split("/")
    if parts[:1] == ["dev"] and len(parts) > 1:
        # ~/dev/<repo>/... -> <repo>; a repo nested in a workspace folder (~/dev/appdev/<repo>) -> <repo>
        return parts[-1] if root else parts[1]
    return "/".join(parts[:2]) if not root and p else (p or "~")


ALIASES_FILE = Path.home() / ".config" / "usage-tracker" / "aliases.json"
_SKIP = ("/.claude/", "/.config/", "/.cache/")
_CD = re.compile(r"""\bcd\s+(?:--\s+)?["']?([^\s;&|"')]+)|\bgit\s+-C\s+["']?([^\s"']+)""")


def load_aliases() -> dict:
    """Optional {old_name: new_name}, for repos renamed or deleted after the work was done."""
    try:
        return json.loads(ALIASES_FILE.read_text())
    except (OSError, ValueError):
        return {}


def _paths_in(block: dict, cwd: str) -> list:
    """Absolute paths a tool_use block works on: file_path/path args, plus `cd X` / `git -C X` in Bash."""
    inp = block.get("input") or {}
    raw = [inp[k] for k in ("file_path", "notebook_path", "path") if isinstance(inp.get(k), str)]
    if isinstance(inp.get("command"), str):
        raw += [a or b for a, b in _CD.findall(inp["command"])]
    out = []
    for x in raw:
        if "$" in x or "`" in x:
            continue  # unexpanded shell variable: can't resolve
        x = os.path.expanduser(x)
        out.append(os.path.normpath(x if x.startswith("/") else os.path.join(cwd or "", x)))
    return out


def repo_of_path(path: str, cwd_root: Path | None, home: str | None = None) -> str | None:
    """Repo name for a path, or None when it says nothing (outside ~, tool config, temp)."""
    home = home or str(Path.home())
    if not path.startswith(home + "/") or any(x in path for x in _SKIP):
        return None
    p = Path(path)
    root = _git_root(p)
    if (root is None or root == cwd_root) and cwd_root is not None:
        rel = p.relative_to(cwd_root).parts if p.is_relative_to(cwd_root) else ()
        # a top-level folder that no longer exists (renamed repo) or has no .git yet: name it after the folder
        if len(rel) >= 2 and not (cwd_root / rel[0]).exists():
            return rel[0]
    return project_name(str(root), "") if root else None


def iter_records(root: Path = DEFAULT_ROOT):
    """Yield (project, date, model, Usage), deduplicated by message id + request id.

    A chat started in a workspace folder (e.g. ~/dev/appdev) may edit several repos. Each message is
    attributed to the repo its tool calls touched (majority of paths); messages with no paths (plain
    text replies) stay with the last repo worked on, starting from the chat's cwd repo."""
    seen = set()
    aliases = load_aliases()
    for f in sorted(root.glob("*/**/*.jsonl")):
        folder = f.relative_to(root).parts[0]
        recs = []
        for line in f.open(errors="replace"):
            if '"usage"' not in line and '"tool_use"' not in line:
                continue
            try:
                recs.append(json.loads(line))
            except ValueError:
                continue
        # each content block of one message is its own record: gather every message's paths first
        votes: dict = defaultdict(Counter)
        for r in recs:
            m = r.get("message")
            if not isinstance(m, dict) or not isinstance(m.get("content"), list):
                continue
            cwd = r.get("cwd") or ""
            croot = _git_root(Path(cwd)) if cwd and Path(cwd).exists() else None
            for b in m["content"]:
                if isinstance(b, dict) and b.get("type") == "tool_use":
                    for x in _paths_in(b, cwd):
                        name = repo_of_path(x, croot)
                        if name:
                            votes[(m.get("id"), r.get("requestId"))][name] += 1
        current = None
        for r in recs:
            m = r.get("message")
            if not isinstance(m, dict) or not m.get("usage") or m.get("model") == "<synthetic>":
                continue
            key = (m.get("id"), r.get("requestId"))
            if current is None:
                current = project_name(r.get("cwd"), folder)
            if votes.get(key):
                current = votes[key].most_common(1)[0][0]
            if key != (None, None):
                if key in seen:
                    continue
                seen.add(key)
            u = m["usage"]
            cc = u.get("cache_creation") or {}
            w1h = cc.get("ephemeral_1h_input_tokens", 0)
            w5m = cc.get("ephemeral_5m_input_tokens", 0)
            if not cc:
                w5m = u.get("cache_creation_input_tokens", 0)
            ts = r.get("timestamp", "")
            try:
                day = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().date().isoformat()
            except ValueError:
                continue
            yield (aliases.get(current, current), day, m.get("model", "?"),
                   Usage(u.get("input_tokens", 0), u.get("output_tokens", 0),
                         u.get("cache_read_input_tokens", 0), w5m, w1h))


def aggregate(root: Path = DEFAULT_ROOT, since: str | None = None, until: str | None = None):
    """-> {project: {day: Bucket}}"""
    out = defaultdict(lambda: defaultdict(Bucket))
    for proj, day, model, u in iter_records(root):
        if (since and day < since) or (until and day > until):
            continue
        out[proj][day].by_model[model].add(u)
    return out
