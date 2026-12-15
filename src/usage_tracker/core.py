"""Parse Claude Code transcripts into per-project, per-day token usage."""
import json
from collections import defaultdict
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


def project_name(cwd: str | None, folder: str, home: str = str(Path.home())) -> str:
    """Project = git root of the real cwd (folder names are lossy: '-' replaces '/' and '.').
    Falls back to the path under ~ when the directory is gone or not in a repo."""
    if not cwd:
        return folder
    root = _git_root(Path(cwd)) if Path(cwd).exists() else None
    p = str(root or cwd)
    p = p[len(home) + 1:] if p.startswith(home + "/") else p
    parts = p.lstrip("/").split("/")
    if parts[:1] == ["dev"] and len(parts) > 1:
        return parts[1]  # ~/dev/<repo>/... -> <repo>
    return "/".join(parts[:2]) if not root and p else (p or "~")


def iter_records(root: Path = DEFAULT_ROOT):
    """Yield (project, date, model, Usage), deduplicated by message id + request id."""
    seen = set()
    for f in sorted(root.glob("*/**/*.jsonl")):
        folder = f.relative_to(root).parts[0]
        for line in f.open(errors="replace"):
            if '"usage"' not in line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            m = r.get("message")
            if not isinstance(m, dict) or not m.get("usage") or m.get("model") == "<synthetic>":
                continue
            key = (m.get("id"), r.get("requestId"))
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
            yield (project_name(r.get("cwd"), folder), day, m.get("model", "?"),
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
