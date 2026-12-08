#!/usr/bin/env python3
"""AGI 探索路线图：确定性生成、校验、调度。

用法：
  python3 tools/roadmap.py build                 # 生成 roadmap/steps.jsonl
  python3 tools/roadmap.py validate              # 校验已生成路线图
  python3 tools/roadmap.py next --n 20           # 依赖已完成的下一步
  python3 tools/roadmap.py view                  # 生成 roadmap/ROADMAP.md
  python3 tools/roadmap.py --selftest
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "roadmap" / "config.json"
STEPS = ROOT / "roadmap" / "steps.jsonl"
LEDGER = ROOT / "roadmap" / "ledger.jsonl"
ROADMAP_MD = ROOT / "roadmap" / "ROADMAP.md"
SCORES = ROOT / "evidence" / "path_scores.json"

REQUIRED = ("id", "phase", "path", "criterion", "kind", "stage",
            "title", "action", "acceptance", "evidence", "depends_on",
            "effort_h", "priority")


def load_config(path: Path = CONFIG) -> dict:
    cfg = json.loads(path.read_text(encoding="utf-8"))
    for key in ("total", "paths", "criteria", "criterion_abbr", "path_docs",
                "stages", "stage_effort", "stage_acceptance", "phases", "kinds",
                "phase_decay"):
        if key not in cfg:
            raise ValueError(f"config missing {key!r}")
    if len(set(cfg["paths"])) != len(cfg["paths"]):
        raise ValueError("duplicate path in config")
    if len(set(cfg["criteria"])) != len(cfg["criteria"]):
        raise ValueError("duplicate criterion in config")
    for c in cfg["criteria"]:
        if c not in cfg["criterion_abbr"]:
            raise ValueError(f"criterion {c!r} has no abbreviation")
    ids = [p["id"] for p in cfg["phases"]]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate phase id in config")
    for p in cfg["phases"]:
        if p["id"] not in cfg["kinds"]:
            raise ValueError(f"phase {p['id']} has no kinds")
        for st in p["stages"]:
            if st not in cfg["stages"]:
                raise ValueError(f"phase {p['id']} uses unknown stage {st!r}")
            if st not in cfg["stage_effort"] or st not in cfg["stage_acceptance"]:
                raise ValueError(f"stage {st!r} missing effort/acceptance")
    return cfg


def _score_inputs() -> tuple[dict[str, float], dict[str, float]]:
    """从评分证据取路径分数与判据权重；缺失时退化为等权 0.5。"""
    if not SCORES.exists():
        return {}, {}
    data = json.loads(SCORES.read_text(encoding="utf-8"))
    weights = {k: v["weight"] for k, v in data.get("criteria", {}).items()}
    scores = {p["id"]: sum(p["scores"].get(k, 0.0) * w for k, w in weights.items())
              / sum(weights.values()) for p in data.get("paths", [])}
    return scores, weights


def build(cfg: dict) -> list[dict]:
    path_scores, weights = _score_inputs()
    steps: list[dict] = []
    seq = {p["id"]: 0 for p in cfg["phases"]}
    chain_last: dict[tuple[str, str], str] = {}
    for phase in cfg["phases"]:
        pid = phase["id"]
        for kind in cfg["kinds"][pid]:
            for stage in phase["stages"]:
                for path in cfg["paths"]:
                    for criterion in cfg["criteria"]:
                        seq[pid] += 1
                        sid = (f"{pid}-{path}-{cfg['criterion_abbr'][criterion]}"
                               f"-{seq[pid]:04d}")
                        dep = chain_last.get((path, kind))
                        steps.append({
                            "id": sid,
                            "phase": pid,
                            "path": path,
                            "criterion": criterion,
                            "kind": kind,
                            "stage": stage,
                            "title": f"{path} · {criterion} · {kind}｜{stage}",
                            "action": (f"读 {cfg['path_docs'][path]} 与相关证据，在 {path} "
                                       f"路径上围绕 {criterion} 做「{kind}」的{stage}阶段；"
                                       "记录假设、命令与结果。"),
                            "acceptance": (f"{cfg['stage_acceptance'][stage]}；"
                                           f"产物 notes/roadmap/{sid}.md 落盘并含命令输出"),
                            "evidence": f"notes/roadmap/{sid}.md",
                            "depends_on": [dep] if dep else [],
                            "effort_h": cfg["stage_effort"][stage],
                        })
                        chain_last[(path, kind)] = sid
    dependents: dict[str, int] = {s["id"]: 0 for s in steps}
    for s in steps:
        for d in s["depends_on"]:
            dependents[d] += 1
    for s in steps:
        base = path_scores.get(s["path"], 0.5)
        weight = weights.get(s["criterion"], 0.2)
        s["priority"] = round(base * weight * cfg["phase_decay"][s["phase"]]
                              * (1 + 0.1 * dependents[s["id"]]), 6)
    return steps


def validate(cfg: dict, steps: list[dict]) -> None:
    if not steps:
        raise ValueError("roadmap is empty")
    paths, criteria = set(cfg["paths"]), set(cfg["criteria"])
    quota = {p["id"]: p["quota"] for p in cfg["phases"]}
    seen_ids: set[str] = set()
    seen_combo: set[tuple] = set()
    index: dict[str, int] = {}
    counts = {pid: 0 for pid in quota}
    for i, s in enumerate(steps):
        missing = [k for k in REQUIRED if k not in s]
        if missing:
            raise ValueError(f"step #{i} missing fields {missing}")
        sid = s["id"]
        if not isinstance(sid, str) or not sid.startswith(tuple(p + "-" for p in quota)):
            raise ValueError(f"bad id {sid!r}")
        if sid in seen_ids:
            raise ValueError(f"duplicate id {sid!r}")
        seen_ids.add(sid)
        index[sid] = i
        if s["phase"] not in quota:
            raise ValueError(f"{sid}: unknown phase {s['phase']!r}")
        if s["path"] not in paths:
            raise ValueError(f"{sid}: unknown path {s['path']!r}")
        if s["criterion"] not in criteria:
            raise ValueError(f"{sid}: unknown criterion {s['criterion']!r}")
        combo = (s["phase"], s["path"], s["criterion"], s["kind"], s["stage"])
        if combo in seen_combo:
            raise ValueError(f"{sid}: duplicate work item {combo}")
        seen_combo.add(combo)
        for field in ("title", "action", "acceptance", "evidence"):
            if not isinstance(s[field], str) or not s[field].strip():
                raise ValueError(f"{sid}: {field} must be a non-empty string")
        if "{" in s["acceptance"] or "}" in s["acceptance"]:
            raise ValueError(f"{sid}: unresolved placeholder in acceptance")
        if not isinstance(s["effort_h"], (int, float)) or not 0.5 <= s["effort_h"] <= 4.0:
            raise ValueError(f"{sid}: effort_h {s['effort_h']!r} outside [0.5, 4]")
        if not isinstance(s["depends_on"], list):
            raise ValueError(f"{sid}: depends_on must be a list")
        for d in s["depends_on"]:
            if d not in index or index[d] >= i:
                raise ValueError(f"{sid}: dependency {d!r} is not an earlier step")
        counts[s["phase"]] += 1
    for pid, n in counts.items():
        if n != quota[pid]:
            raise ValueError(f"phase {pid}: {n} steps, quota is {quota[pid]}")
    if len(steps) != cfg["total"] or len(steps) < 10000:
        raise ValueError(f"total {len(steps)} != configured {cfg['total']} (need >= 10000)")
    for pid in quota:
        block = [s for s in steps if s["phase"] == pid]
        got_paths = {s["path"] for s in block}
        got_criteria = {s["criterion"] for s in block}
        if got_paths != paths:
            raise ValueError(f"phase {pid} misses paths {sorted(paths - got_paths)}")
        if got_criteria != criteria:
            raise ValueError(f"phase {pid} misses criteria {sorted(criteria - got_criteria)}")


def load_steps(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def read_done(ledger: Path) -> set[str]:
    if not ledger.exists():
        return set()
    done = set()
    for line in ledger.read_text(encoding="utf-8").splitlines():
        if line.strip():
            entry = json.loads(line)
            if entry.get("status") == "done":
                done.add(entry["id"])
    return done


def next_steps(steps: list[dict], done: set[str], n: int) -> list[dict]:
    ready = [s for s in steps
             if s["id"] not in done and all(d in done for d in s["depends_on"])]
    ready.sort(key=lambda s: (-s["priority"], s["id"]))
    return ready[:n]


def render_md(cfg: dict, steps: list[dict]) -> str:
    lines = ["# AGI 探索路线图", "",
             f"共 {len(steps)} 步，由 `python3 tools/roadmap.py build` 确定性生成；"
             "执行进度记入 `roadmap/ledger.jsonl`。", ""]
    for phase in cfg["phases"]:
        block = [s for s in steps if s["phase"] == phase["id"]]
        effort = sum(s["effort_h"] for s in block)
        lines += [f"## {phase['id']} {phase['name']}（{len(block)} 步，约 {effort:.0f} 人时）", ""]
        top = sorted(block, key=lambda s: (-s["priority"], s["id"]))[:3]
        for s in top:
            lines.append(f"- `{s['id']}` {s['title']}（优先级 {s['priority']}）")
        lines.append("")
    return "\n".join(lines)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def cmd_selftest() -> int:
    cfg = load_config()
    checks = 0

    def check(name: str, ok: bool) -> None:
        nonlocal checks
        if not ok:
            raise AssertionError(name)
        checks += 1
        print(f"PASS {name}")

    def expect_raise(name: str, steps: list[dict]) -> None:
        try:
            validate(cfg, steps)
        except ValueError:
            check(name, True)
            return
        check(name, False)

    steps = build(cfg)
    check("total equals configured quota", len(steps) == cfg["total"] == 10000)
    validate(cfg, steps)
    check("generated roadmap validates", True)
    check("ids are unique", len({s["id"] for s in steps}) == len(steps))
    check("deterministic build", build(cfg) == steps)
    check("effort within bounds", all(0.5 <= s["effort_h"] <= 4.0 for s in steps))
    check("every dependency points earlier",
          all(d in {x["id"] for x in steps[:i]}
              for i, s in enumerate(steps) for d in s["depends_on"]))
    check("every phase covers 5x5",
          all({s["path"] for s in steps if s["phase"] == p["id"]} == set(cfg["paths"])
              and {s["criterion"] for s in steps if s["phase"] == p["id"]} == set(cfg["criteria"])
              for p in cfg["phases"]))
    check("work items are unique",
          len({(s["phase"], s["path"], s["criterion"], s["kind"], s["stage"]) for s in steps})
          == len(steps))

    dup = json.loads(json.dumps(steps))
    dup[1]["id"] = dup[0]["id"]
    expect_raise("red: duplicate id rejected", dup)
    cyc = json.loads(json.dumps(steps))
    cyc[0]["depends_on"] = [cyc[1]["id"]]
    expect_raise("red: cycle rejected", cyc)
    noacc = json.loads(json.dumps(steps))
    noacc[0]["acceptance"] = " "
    expect_raise("red: missing acceptance rejected", noacc)
    badf = json.loads(json.dumps(steps))
    badf[0]["effort_h"] = 9
    expect_raise("red: effort out of range rejected", badf)
    ph = json.loads(json.dumps(steps))
    ph[0]["acceptance"] += " {left}"
    expect_raise("red: unresolved placeholder rejected", ph)
    short = steps[:-1]
    expect_raise("red: quota mismatch rejected", short)
    badp = json.loads(json.dumps(steps))
    badp[0]["path"] = "agi"
    expect_raise("red: unknown path rejected", badp)
    dupw = json.loads(json.dumps(steps))
    for field in ("path", "criterion", "kind", "stage"):
        dupw[1][field] = dupw[0][field]
    expect_raise("red: duplicate work item rejected", dupw)

    done: set[str] = set()
    ready = next_steps(steps, done, 20)
    check("next respects dependencies", ready and all(not s["depends_on"] for s in ready))
    first = steps[0]
    child = next(s for s in steps if first["id"] in s["depends_on"])
    check("blocked child is not ready", child["id"] not in {s["id"] for s in ready})
    done.add(first["id"])
    check("child becomes ready after parent", child["id"] in {s["id"] for s in next_steps(steps, done, 200)})
    check("finished roadmap has nothing ready",
          next_steps(steps, {s["id"] for s in steps}, 5) == [])

    with tempfile.TemporaryDirectory() as td:
        ledger = Path(td) / "ledger.jsonl"
        ledger.write_text('{"id": "%s", "status": "done"}\n' % first["id"], encoding="utf-8")
        check("ledger roundtrip", read_done(ledger) == {first["id"]})
        md = render_md(cfg, steps)
        check("markdown view names every phase", all(p["name"] in md for p in cfg["phases"]))

    print(f"selftest OK ({checks}/{checks})")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--selftest", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    b = sub.add_parser("build")
    b.add_argument("--out", type=Path, default=STEPS)
    v = sub.add_parser("validate")
    v.add_argument("--file", type=Path, default=STEPS)
    n = sub.add_parser("next")
    n.add_argument("--file", type=Path, default=STEPS)
    n.add_argument("--ledger", type=Path, default=LEDGER)
    n.add_argument("--n", type=int, default=20)
    w = sub.add_parser("view")
    w.add_argument("--file", type=Path, default=STEPS)
    w.add_argument("--out", type=Path, default=ROADMAP_MD)
    args = ap.parse_args(argv)

    try:
        if args.selftest:
            return cmd_selftest()
        cfg = load_config()
        if args.cmd == "build":
            steps = build(cfg)
            validate(cfg, steps)
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text("".join(json.dumps(s, ensure_ascii=False) + "\n"
                                        for s in steps), encoding="utf-8")
            print(f"built {len(steps)} steps -> {args.out} sha256={_sha(args.out)[:16]}")
        elif args.cmd == "validate":
            steps = load_steps(args.file)
            validate(cfg, steps)
            print(f"valid: {len(steps)} steps, "
                  f"{len({s['path'] for s in steps})} paths, "
                  f"{len({s['criterion'] for s in steps})} criteria")
        elif args.cmd == "next":
            steps = load_steps(args.file)
            for s in next_steps(steps, read_done(args.ledger), args.n):
                print(f"{s['priority']:.4f}  {s['id']}  {s['title']}")
        elif args.cmd == "view":
            steps = load_steps(args.file)
            validate(cfg, steps)
            args.out.write_text(render_md(cfg, steps), encoding="utf-8")
            print(f"wrote {args.out}")
        else:
            ap.print_help()
            return 2
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
