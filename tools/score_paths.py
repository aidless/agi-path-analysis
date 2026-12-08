#!/usr/bin/env python3
"""AGI 路径评分器：透明加权 + 敏感性分析。

用法：
  python3 tools/score_paths.py --report
  python3 tools/score_paths.py --report --equal-weights
  python3 tools/score_paths.py --selftest
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

DEFAULT = Path(__file__).resolve().parent.parent / "evidence" / "path_scores.json"


def validate(data: dict) -> dict:
    if not data.get("criteria") or not data.get("paths"):
        raise ValueError("criteria and paths are required")
    criteria = set(data["criteria"])
    for p in data["paths"]:
        if not p.get("id") or not isinstance(p.get("scores"), dict):
            raise ValueError(f"path {p.get('id')!r} needs an id and scores")
        missing = criteria - set(p["scores"])
        if missing:
            raise ValueError(f"path {p['id']} missing criteria {sorted(missing)}")
        for k, v in p["scores"].items():
            if not isinstance(v, (int, float)) or not 0.0 <= v <= 1.0:
                raise ValueError(f"path {p['id']} score {k}={v!r} outside [0, 1]")
    return data


def load(path: Path) -> dict:
    return validate(json.loads(path.read_text(encoding="utf-8")))


def score(path: dict, weights: dict[str, float]) -> float:
    total = sum(weights.values())
    if total <= 0:
        raise ValueError("weights must sum to a positive value")
    return sum(path["scores"][k] * w for k, w in weights.items()) / total


def ranking(data: dict, weights: dict[str, float] | None = None) -> list[tuple[float, dict]]:
    if weights is None:
        weights = {k: v["weight"] for k, v in data["criteria"].items()}
    return sorted(((score(p, weights), p) for p in data["paths"]),
                  key=lambda item: item[0], reverse=True)


def sensitivity(data: dict, delta: float = 0.05) -> tuple[int, int]:
    """每个权重单独 ±delta，看 top-1 是否改变；返回 (稳定次数, 总次数)。"""
    base_weights = {k: v["weight"] for k, v in data["criteria"].items()}
    base_top = ranking(data, base_weights)[0][1]["id"]
    stable = total = 0
    for key in base_weights:
        for sign in (-1, 1):
            w = dict(base_weights)
            w[key] = max(0.0, w[key] + sign * delta)
            total += 1
            stable += ranking(data, w)[0][1]["id"] == base_top
    return stable, total


def report(data: dict, equal: bool = False) -> int:
    weights = ({k: 1.0 for k in data["criteria"]} if equal
               else {k: v["weight"] for k, v in data["criteria"].items()})
    names = list(data["criteria"])
    print(f"weights: {'equal' if equal else 'declared'} "
          + " ".join(f"{k}={weights[k]:.2f}" for k in names))
    print(f"{'rank':>4s} {'path':40s} {'score':>6s}  " + " ".join(f"{n[:7]:>7s}" for n in names))
    for i, (s, p) in enumerate(ranking(data, weights), 1):
        cols = " ".join(f"{p['scores'][n]:7.2f}" for n in names)
        print(f"{i:>4d} {p['name']:40s} {s:6.3f}  {cols}")
    stable, total = sensitivity(data)
    print(f"sensitivity (±0.05 per weight): top-1 stable in {stable}/{total} perturbations")
    return 0


def selftest() -> int:
    checks = []

    def check(name, ok):
        checks.append(bool(ok))
        print(f"  {'PASS' if ok else 'FAIL'} {name}")

    data = load(DEFAULT)
    weights = {k: v["weight"] for k, v in data["criteria"].items()}
    check("weights sum to 1", abs(sum(weights.values()) - 1.0) < 1e-9)
    check("all scores in [0, 1]",
          all(0.0 <= v <= 1.0 for p in data["paths"] for v in p["scores"].values()))
    check("every path has every criterion",
          all(set(p["scores"]) == set(weights) for p in data["paths"]))
    top = ranking(data, weights)[0][1]["id"]
    check("loop path ranks first under declared weights", top == "loop")
    equal_top = ranking(data, {k: 1.0 for k in weights})[0][1]["id"]
    check("loop path ranks first under equal weights", equal_top == "loop")
    scaling = next(s for s, p in ranking(data, weights) if p["id"] == "scaling")
    world = next(s for s, p in ranking(data, weights) if p["id"] == "world_models")
    check("scaling outranks world models", scaling > world)
    # 反证：把 loop 的泛化分砍到 0，它不能仍然是第一
    mutant = json.loads(json.dumps(data))
    for p in mutant["paths"]:
        if p["id"] == "loop":
            p["scores"]["generalization"] = 0.0
    check("ranking is sensitive to scores", ranking(mutant, weights)[0][1]["id"] != "loop")
    try:
        score(data["paths"][0], {k: 0.0 for k in weights})
        check("zero weights rejected", False)
    except ValueError:
        check("zero weights rejected", True)
    bad = json.loads(json.dumps(data))
    del bad["paths"][0]["scores"][next(iter(weights))]
    try:
        validate(bad)
        check("missing criterion rejected", False)
    except ValueError:
        check("missing criterion rejected", True)
    failed = checks.count(False)
    print(f"selftest OK ({len(checks) - failed}/{len(checks)})")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--evidence", type=Path, default=DEFAULT)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--equal-weights", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    try:
        data = load(args.evidence)
    except (OSError, ValueError) as exc:
        print(f"READ_FAIL {exc}", file=sys.stderr)
        return 2
    return report(data, args.equal_weights)


if __name__ == "__main__":
    sys.exit(main())
