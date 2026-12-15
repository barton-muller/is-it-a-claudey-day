"""usage-tracker report | compare | badge"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from . import pricing
from .core import DEFAULT_ROOT, Usage, aggregate


def _sum(buckets):
    """-> (Usage, cost, unpriced_models) over buckets."""
    tot, c, missing = Usage(), 0.0, set()
    for b in buckets:
        for model, u in b.by_model.items():
            tot.add(u)
            x = pricing.cost(model, u)
            if x is None:
                missing.add(model)
            else:
                c += x
    return tot, c, missing


def _models(buckets):
    d = defaultdict(Usage)
    for b in buckets:
        for m, u in b.by_model.items():
            d[m].add(u)
    return d


def _fmt(n):
    for s, d in (("B", 1e9), ("M", 1e6), ("k", 1e3)):
        if n >= d:
            return f"{n / d:.1f}{s}"
    return str(n)


def _period(day, by):
    return {"day": day, "month": day[:7], "all": "all"}[by]


def rows(data, project=None, by="all"):
    """-> {(project, period): [Bucket...]}"""
    out = defaultdict(list)
    for proj, days in data.items():
        if project and proj != project:
            continue
        for day, b in days.items():
            out[(proj, _period(day, by))].append(b)
    return out


def cmd_report(a):
    data = aggregate(Path(a.root), a.since, a.until)
    r = rows(data, a.project, a.by)
    result = []
    for (proj, per), bs in sorted(r.items()):
        tot, c, missing = _sum(bs)
        kwh, co2 = 0.0, 0.0
        for m, u in _models(bs).items():
            k, g = pricing.footprint(u)
            kwh, co2 = kwh + k, co2 + g
        result.append(dict(project=proj, period=per, tokens=tot.total, output=tot.output, cost_usd=round(c, 2),
                           kwh=round(kwh, 3), kgco2e=round(co2, 3), unpriced=sorted(missing)))
    if a.json:
        print(json.dumps(result, indent=1))
        return
    result.sort(key=lambda x: (x["period"], -x["cost_usd"]))
    print(f"{'project':28} {'period':10} {'tokens':>8} {'output':>8} {'cost $':>9} {'kWh':>7} {'kgCO2e':>7}")
    for x in result:
        flag = " *" if x["unpriced"] else ""
        print(f"{x['project'][:28]:28} {x['period']:10} {_fmt(x['tokens']):>8} {_fmt(x['output']):>8} "
              f"{x['cost_usd']:>9.2f} {x['kwh']:>7.2f} {x['kgco2e']:>7.2f}{flag}")
    print(f"{'TOTAL':28} {'':10} {_fmt(sum(x['tokens'] for x in result)):>8} {_fmt(sum(x['output'] for x in result)):>8} "
          f"{sum(x['cost_usd'] for x in result):>9.2f} {sum(x['kwh'] for x in result):>7.2f} {sum(x['kgco2e'] for x in result):>7.2f}")
    print(f"footprint is a rough estimate (low x{pricing.FP['low_factor']}, high x{pricing.FP['high_factor']}); see data/footprint.json. * = model has no price")


def cmd_compare(a):
    data = aggregate(Path(a.root), a.since, a.until)
    bs = [b for p, days in data.items() if not a.project or p == a.project for b in days.values()]
    models = _models(bs)
    actual = sum(pricing.cost(m, u) or 0 for m, u in models.items())
    print(f"Actual spend at API list price: ${actual:,.2f}  (a subscription may differ; compare to what you pay)")
    print("Same tokens, repriced (same cache mix; other providers' caching rules differ, treat as indicative):")
    for alt in pricing.COMPARE:
        if pricing.rates(alt) is None:
            continue
        x = sum(pricing.cost(m, u, as_model=alt) or 0 for m, u in models.items())
        print(f"  {alt:20} ${x:>10,.2f}  ({x / actual:>5.0%} of actual)" if actual else f"  {alt}")
    print("Caveat: price is not quality; the same task may need more or fewer tokens on another model.")


def cmd_badge(a):
    data = aggregate(Path(a.root))
    if a.project not in data:
        raise SystemExit(f"no usage for project '{a.project}'. Known: {', '.join(sorted(data))}")
    tot, c, _ = _sum(data[a.project].values())
    kwh = sum(pricing.footprint(u)[0] for u in _models(data[a.project].values()).values())
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for name, label, msg, color in (
        ("tokens", "claude tokens", _fmt(tot.total), "d97757"),
        ("cost", "claude cost", f"${c:,.0f}", "d97757"),
        ("energy", "claude energy (est.)", f"{kwh:.1f} kWh", "5b8c5a"),
    ):
        (out / f"{name}.json").write_text(json.dumps(
            dict(schemaVersion=1, label=label, message=msg, color=color), indent=1) + "\n")
    print(f"wrote {out}/{{tokens,cost,energy}}.json")
    print("README: ![tokens](https://img.shields.io/endpoint?url=<raw url of tokens.json>)")


HOOK_MARK = "# >>> is-it-a-claudey-day >>>"
HOOK = HOOK_MARK + """
# Refresh the Claude usage badges on every commit. Never blocks a commit.
root=$(git rev-parse --show-toplevel); name=$(basename "$root")
if [ -d "$root/tools/usage-tracker" ]; then run="uv run --project $root/tools/usage-tracker usage-tracker"
elif command -v usage-tracker >/dev/null 2>&1; then run=usage-tracker
else run=""; fi
if [ -n "$run" ]; then (cd "$root" && $run badge "$name" --out .usage-badge >/dev/null 2>&1 && git add .usage-badge) || true; fi
# <<< is-it-a-claudey-day <<<
"""


def cmd_install_hook(a):
    import stat
    import subprocess
    path = Path(subprocess.check_output(["git", "rev-parse", "--git-path", "hooks/pre-commit"], text=True).strip())
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_text() if path.exists() else "#!/bin/sh\n"
    if HOOK_MARK in old:
        print(f"hook already installed in {path}")
        return
    path.write_text(old.rstrip("\n") + "\n\n" + HOOK)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    print(f"installed {path}: badges in .usage-badge/ refresh on each commit (project name = folder name)")


def main(argv=None):
    p = argparse.ArgumentParser(prog="usage-tracker", description=__doc__)
    p.add_argument("--root", default=str(DEFAULT_ROOT), help="transcripts dir (default ~/.claude/projects)")
    sub = p.add_subparsers(dest="cmd")
    for name, fn in (("report", cmd_report), ("compare", cmd_compare)):
        s = sub.add_parser(name)
        s.add_argument("--project")
        s.add_argument("--since", help="YYYY-MM-DD")
        s.add_argument("--until")
        s.set_defaults(fn=fn)
        if name == "report":
            s.add_argument("--by", choices=["all", "month", "day"], default="all")
            s.add_argument("--json", action="store_true")
    b = sub.add_parser("badge")
    b.add_argument("project", help="project name as shown in `report`")
    b.add_argument("--out", default=".usage-badge")
    b.set_defaults(fn=cmd_badge)
    h = sub.add_parser("install-hook", help="git pre-commit hook that refreshes the badge JSON")
    h.set_defaults(fn=cmd_install_hook)
    a = p.parse_args(argv)
    if not a.cmd:
        a = p.parse_args(["report"] + (argv or []))
    a.fn(a)


if __name__ == "__main__":
    main()
