import json

from usage_tracker import pricing
from usage_tracker.cli import main
from usage_tracker.core import Usage, aggregate, project_name


def rec(i, ts="2026-12-01T10:00:00Z", model="claude-sonnet-5-5", cwd="/nowhere/x", **u):
    return json.dumps(dict(timestamp=ts, cwd=cwd, requestId=f"r{i}",
                           message=dict(id=f"m{i}", model=model, usage=dict(
                               input_tokens=u.get("i", 10), output_tokens=u.get("o", 5),
                               cache_read_input_tokens=u.get("cr", 100),
                               cache_creation=dict(ephemeral_1h_input_tokens=u.get("w", 20), ephemeral_5m_input_tokens=0)))))


def make(tmp_path, lines):
    d = tmp_path / "-p"
    d.mkdir()
    (d / "s.jsonl").write_text("\n".join(lines) + "\n")
    return tmp_path


def test_dedup_and_totals(tmp_path):
    root = make(tmp_path, [rec(1), rec(1), rec(2)])
    data = aggregate(root)
    (days,) = data.values()
    u = next(iter(days.values())).by_model["claude-sonnet-5-5"]
    assert (u.input, u.output, u.cache_read, u.cache_write_1h) == (20, 10, 200, 40)


def test_cost_uses_cache_rates():
    u = Usage(input=1_000_000, output=1_000_000, cache_read=1_000_000, cache_write_1h=1_000_000)
    p = pricing.rates("claude-sonnet-5-5")
    expect = sum(x * 1e6 for x in (p["input_cost_per_token"], p["output_cost_per_token"],
                                   p["cache_read_input_token_cost"], p["cache_creation_input_token_cost_above_1hr"]))
    assert abs(pricing.cost("claude-sonnet-5-5", u) - expect) < 1e-9


def test_repriced_other_model():
    u = Usage(input=1_000_000)
    assert abs(pricing.cost("claude-sonnet-5-5", u, as_model="gpt-5.5") - 5.0) < 1e-9


def test_project_name():
    assert project_name("/Users/barton/dev/foo/src", "f", "/Users/barton") == "foo"
    assert project_name(None, "-folder") == "-folder"


def test_badge(tmp_path, capsys):
    root = make(tmp_path / "t", [rec(1)]) if (tmp_path / "t").mkdir() is None else None
    main(["--root", str(root), "badge", "nowhere/x", "--out", str(tmp_path / "b")])
    b = json.loads((tmp_path / "b" / "tokens.json").read_text())
    assert b["schemaVersion"] == 1 and b["message"] == "135"


def test_install_hook(tmp_path, monkeypatch):
    import subprocess
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    main(["install-hook"])
    main(["install-hook"])  # idempotent
    hook = (tmp_path / ".git" / "hooks" / "pre-commit").read_text()
    assert hook.count("is-it-a-claudey-day >>>") == 1 and hook.startswith("#!/bin/sh")


def test_attribution_by_touched_repo(tmp_path, monkeypatch):
    """A chat started in a workspace folder is split by the repo its tool calls touched."""
    home = (tmp_path / "home").resolve()
    ws, app = home / "dev" / "ws", home / "dev" / "ws" / "app"
    (app / ".git").mkdir(parents=True)
    (ws / ".git").mkdir()
    monkeypatch.setattr("usage_tracker.core.Path.home", lambda: home)
    monkeypatch.setattr("usage_tracker.core._root_cache", {})
    monkeypatch.setattr("usage_tracker.core.ALIASES_FILE", tmp_path / "none.json")

    def msg(i, content):
        return json.dumps(dict(timestamp="2026-12-01T10:00:00Z", cwd=str(ws), requestId=f"r{i}",
                               message=dict(id=f"m{i}", model="claude-sonnet-5-5", content=content,
                                            usage=dict(input_tokens=1, output_tokens=1))))
    edit = lambda p: [dict(type="tool_use", input=dict(file_path=p))]
    lines = [msg(1, []),                                    # plain text, before any work: chat's cwd repo
             msg(2, edit(str(app / "src" / "a.ts"))),       # edits the nested repo
             msg(3, []),                                    # text reply stays with the last repo
             msg(4, [dict(type="tool_use", input=dict(command="cd app && ls"))]),
             msg(5, edit(str(ws / "TODOS.md")))]            # back to the workspace
    d = tmp_path / "proj" / "-p"
    d.mkdir(parents=True)
    (d / "s.jsonl").write_text("\n".join(lines) + "\n")
    out = {p: sum(b.by_model["claude-sonnet-5-5"].input for b in days.values())
           for p, days in aggregate(tmp_path / "proj").items()}
    assert out == {"ws": 2, "app": 3}
