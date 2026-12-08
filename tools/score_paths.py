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
INTERVALS = Path(__file__).resolve().parent.parent / "evidence" / "score_intervals.json"


def validate(data: dict) -> dict:
    if not data.get("criteria") or not data.get("paths"):
        raise ValueError("criteria and paths are required")
    criteria = set(data["criteria"])
    seen_ids = set()
    for p in data["paths"]:
        if not p.get("id") or not isinstance(p.get("scores"), dict):
            raise ValueError(f"path {p.get('id')!r} needs an id and scores")
        if p["id"] in seen_ids:
            raise ValueError(f"duplicate path id {p['id']!r}")
        seen_ids.add(p["id"])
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


def score_sensitivity(data: dict, delta: float = 0.1) -> tuple[int, int]:
    """每个分数单独 ±delta（裁剪到 [0,1]），看 top-1 是否改变；返回 (稳定次数, 总次数)。"""
    weights = {k: v["weight"] for k, v in data["criteria"].items()}
    base_top = ranking(data, weights)[0][1]["id"]
    stable = total = 0
    for p in data["paths"]:
        for c in weights:
            for sign in (-1, 1):
                mutant = json.loads(json.dumps(data))
                for q in mutant["paths"]:
                    if q["id"] == p["id"]:
                        q["scores"][c] = min(1.0, max(0.0, q["scores"][c] + sign * delta))
                total += 1
                stable += ranking(mutant, weights)[0][1]["id"] == base_top
    return stable, total


def rank_ranges(data: dict, delta: float = 0.1) -> dict[str, tuple[int, int, int]]:
    """每个路径在「单分数 ±delta」扰动下见过的 (最好名次, 基准名次, 最差名次)。"""
    weights = {k: v["weight"] for k, v in data["criteria"].items()}
    base = {p["id"]: i for i, (_, p) in enumerate(ranking(data, weights), 1)}
    seen = {pid: [r, r] for pid, r in base.items()}
    for p in data["paths"]:
        for c in weights:
            for sign in (-1, 1):
                mutant = json.loads(json.dumps(data))
                for q in mutant["paths"]:
                    if q["id"] == p["id"]:
                        q["scores"][c] = min(1.0, max(0.0, q["scores"][c] + sign * delta))
                for i, (_, q) in enumerate(ranking(mutant, weights), 1):
                    seen[q["id"]][0] = min(seen[q["id"]][0], i)
                    seen[q["id"]][1] = max(seen[q["id"]][1], i)
    return {pid: (lo, base[pid], hi) for pid, (lo, hi) in seen.items()}


def min_flip_delta(data: dict) -> tuple[float, str]:
    """单个分数改动的最小幅度（解析）使 top-1 易主；返回 (delta, 说明)。"""
    weights = {k: v["weight"] for k, v in data["criteria"].items()}
    total = sum(weights.values())
    ranked = ranking(data, weights)
    top_score, top = ranked[0]
    second_score = ranked[1][0]
    best: tuple[float, str] = (float("inf"), "")
    for s, p in ranked[1:]:  # 抬高追赶者
        for c, w in weights.items():
            if w <= 0:
                continue
            need = (top_score - s) * total / w
            if p["scores"][c] + need <= 1.0 + 1e-12 and need < best[0]:
                best = (need, f"raise {p['id']}.{c}")
    for c, w in weights.items():  # 压低第一名
        if w <= 0:
            continue
        need = (top_score - second_score) * total / w
        if top["scores"][c] - need >= -1e-12 and need < best[0]:
            best = (need, f"lower {top['id']}.{c}")
    return best


def tied_groups(ranked: list[tuple[float, dict]], eps: float = 1e-9) -> list[list[str]]:
    """返回分数完全相同的路径组（只收 ≥2 条的组）。"""
    groups, cur, cur_score = [], [], None
    for s, p in ranked:
        if cur and abs(s - cur_score) > eps:
            if len(cur) > 1:
                groups.append(cur)
            cur = []
        cur.append(p["id"])
        cur_score = s
    if len(cur) > 1:
        groups.append(cur)
    return groups


def pairwise(data: dict) -> tuple[dict, dict]:
    """逐判据两两比较：wins[a][b] = a 在多少个判据上高于 b，ties 为打平数。"""
    ids = [p["id"] for p in data["paths"]]
    sc = {p["id"]: p["scores"] for p in data["paths"]}
    wins = {a: {b: 0 for b in ids} for a in ids}
    ties = {a: {b: 0 for b in ids} for a in ids}
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            wa = wb = t = 0
            for c in data["criteria"]:
                if sc[a][c] > sc[b][c]:
                    wa += 1
                elif sc[a][c] < sc[b][c]:
                    wb += 1
                else:
                    t += 1
            wins[a][b], wins[b][a] = wa, wb
            ties[a][b] = ties[b][a] = t
    return wins, ties


def condorcet(data: dict) -> list[str]:
    """逐判据多数决下的赢家；没有则返回空列表（循环）。"""
    wins, _ = pairwise(data)
    ids = [p["id"] for p in data["paths"]]
    return [a for a in ids
            if all(wins[a][b] > wins[b][a] for b in ids if b != a)]


def leave_one_out(data: dict) -> dict[str, tuple[str, float]]:
    """每次删掉一个判据，返回 (新的第一名, 与第二名的分差)。"""
    base = {k: v["weight"] for k, v in data["criteria"].items()}
    out = {}
    for drop in base:
        ranked = ranking(data, {k: v for k, v in base.items() if k != drop})
        out[drop] = (ranked[0][1]["id"], ranked[0][0] - ranked[1][0])
    return out


def load_intervals(path: Path, data: dict) -> dict:
    raw = json.loads(path.read_text(encoding="utf-8"))
    out = {}
    for p in data["paths"]:
        pid = p["id"]
        if pid not in raw:
            raise ValueError(f"intervals missing path {pid}")
        out[pid] = {}
        for c in data["criteria"]:
            if c not in raw[pid]:
                raise ValueError(f"intervals missing {pid}.{c}")
            lo, hi = raw[pid][c]
            if not 0.0 <= lo <= hi <= 1.0:
                raise ValueError(f"bad interval {pid}.{c}={lo, hi}")
            if not lo <= p["scores"][c] <= hi:
                raise ValueError(f"score {pid}.{c}={p['scores'][c]} outside {lo, hi}")
            out[pid][c] = (lo, hi)
    return out


def interval_ranks(data: dict, intervals: dict) -> dict:
    """区间盒上的名次：{id: (最差名次, 最好名次, 能否第一, 是否保证第一)}。

    并列按「不把对方挤下去」的乐观口径计数。
    """
    weights = {k: v["weight"] for k, v in data["criteria"].items()}
    lo = {pid: sum(intervals[pid][c][0] * w for c, w in weights.items()) for pid in intervals}
    hi = {pid: sum(intervals[pid][c][1] * w for c, w in weights.items()) for pid in intervals}
    out = {}
    for pid in lo:
        others = [q for q in lo if q != pid]
        best = 1 + sum(1 for q in others if lo[q] > hi[pid])
        worst = 1 + sum(1 for q in others if hi[q] > lo[pid])
        can_first = hi[pid] >= max((lo[q] for q in others), default=-1)
        guaranteed = lo[pid] >= max((hi[q] for q in others), default=-1)
        out[pid] = (worst, best, can_first, guaranteed)
    return out


def diff_scores(data: dict, other: dict) -> list[tuple[float, str, str, float, float]]:
    """逐格比较两份评分文件，返回 (|Δ|, path, criterion, a, b)，按 |Δ| 降序。"""
    other_scores = {p["id"]: p["scores"] for p in other["paths"]}
    diffs = []
    for p in data["paths"]:
        if p["id"] not in other_scores:
            raise ValueError(f"other file missing path {p['id']}")
        for c in data["criteria"]:
            a, b = p["scores"][c], other_scores[p["id"]][c]
            if abs(a - b) > 1e-9:
                diffs.append((abs(a - b), p["id"], c, a, b))
    return sorted(diffs, reverse=True)


def compare(data: dict, other: dict) -> int:
    diffs = diff_scores(data, other)
    if not diffs:
        print("compare: identical")
        return 0
    print(f"compare: {len(diffs)} differing cells, max |delta| = {diffs[0][0]:.2f}")
    for d, pid, c, a, b in diffs[:8]:
        print(f"  {pid}.{c}: {a:.2f} → {b:.2f} (|Δ|={d:.2f})")
    return 0


def cell_spread(data: dict, raters: list[dict]) -> dict:
    """{（path, criterion): [每个评分者的分数]}。"""
    return {(p["id"], c): [next(q["scores"][c] for q in r["paths"] if q["id"] == p["id"])
                           for r in raters]
            for p in data["paths"] for c in data["criteria"]}


def rater_report(data: dict, files: list[Path]) -> int:
    """多评分者汇总：逐格极差、聚合后名次是否一致、分歧最大的格。"""
    raters = [load(f) for f in files]
    weights = {k: v["weight"] for k, v in data["criteria"].items()}
    vals_by_cell = cell_spread(data, raters)
    spread = {k: (max(v) - min(v), v) for k, v in vals_by_cell.items()}
    disagree = sum(1 for d, _ in spread.values() if d >= 0.2)
    print(f"raters: {len(raters)}  cells: {len(spread)}  "
          f"cells with |Δ|≥0.2: {disagree}")
    for (pid, c), (d, vals) in sorted(spread.items(), key=lambda kv: -kv[1][0])[:8]:
        print(f"  {pid}.{c}: " + " ".join(f"{v:.2f}" for v in vals) + f"  (Δ={d:.2f})")
    tops = [ranking(r, weights)[0][1]["id"] for r in raters]
    print(f"top-1 per rater: {' '.join(tops)}  agree={len(set(tops)) == 1}")
    merged = json.loads(json.dumps(data))
    for p in merged["paths"]:
        for c in weights:
            vals = [next(q["scores"][c] for q in r["paths"] if q["id"] == p["id"]) for r in raters]
            p["scores"][c] = round(sum(vals) / len(vals), 4)
    mt = ranking(merged, weights)[0][1]["id"]
    print(f"top-1 after averaging: {mt}")
    return 0


def report(data: dict, equal: bool = False, deep: bool = False) -> int:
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
    ss, st = score_sensitivity(data)
    print(f"score sensitivity (±0.1 per score): top-1 stable in {ss}/{st} perturbations")
    ranges = rank_ranges(data)
    print("rank ranges (single-score ±0.1): "
          + " ".join(f"{pid}:{lo}-{hi}" for pid, (lo, _, hi) in ranges.items()))
    d, why = min_flip_delta(data)
    print(f"distance to top-1 flip: delta={d:.3f} ({why})")
    if deep:
        groups = tied_groups(ranking(data, weights))
        print("ties: " + ("; ".join("=".join(g) for g in groups) if groups else "none"))
        wins, pt = pairwise(data)
        ids = [p["id"] for p in data["paths"]]
        for i, a in enumerate(ids):
            for b in ids[i + 1:]:
                print(f"pairwise {a} vs {b}: {wins[a][b]}-{wins[b][a]} (ties {pt[a][b]})")
        cw = condorcet(data)
        print(f"condorcet winner: {cw[0] if cw else 'none (cycle)'}")
        for drop, (top, gap) in leave_one_out(data).items():
            print(f"drop {drop}: leader {top} (gap {gap:.3f})")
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
    dup = json.loads(json.dumps(data))
    dup["paths"][1]["id"] = dup["paths"][0]["id"]
    try:
        validate(dup)
        check("duplicate path id rejected", False)
    except ValueError:
        check("duplicate path id rejected", True)
    check("rank ranges contain the baseline rank",
          all(lo <= base <= hi for lo, base, hi in rank_ranges(data).values()))
    base_top = ranking(data, weights)[0][1]["id"]
    flip, why = min_flip_delta(data)
    check("top-1 flip distance is finite and positive", 0 < flip < 1)
    mutant = json.loads(json.dumps(data))
    pid, crit = why.split()[1].split(".")
    sign = 1 if why.startswith("raise") else -1
    for p in mutant["paths"]:
        if p["id"] == pid:
            p["scores"][crit] = min(1.0, max(0.0, p["scores"][crit] + sign * (flip + 1e-6)))
    check("applying the flip distance really flips top-1",
          ranking(mutant, weights)[0][1]["id"] != base_top)
    ss, st = score_sensitivity(data, delta=0.5)
    check("score sensitivity can fail (counter-proof)", ss < st)
    groups = tied_groups(ranking(data, weights))
    check("exact ties are detected", any({"symbolic", "embodied"} <= set(g) for g in groups))
    wins, pt = pairwise(data)
    ids = [p["id"] for p in data["paths"]]
    check("pairwise counts are consistent",
          all(wins[a][b] + wins[b][a] + pt[a][b] == len(weights)
              for i, a in enumerate(ids) for b in ids[i + 1:]))
    cw = condorcet(data)
    check("condorcet winner beats everyone",
          not cw or all(wins[cw[0]][b] > wins[b][cw[0]] for b in ids if b != cw[0]))
    cyc = {"criteria": {k: {"weight": 1} for k in "abc"},
           "paths": [
               {"id": "A", "name": "A", "scores": {"a": 1.0, "b": 0.0, "c": 0.5}},
               {"id": "B", "name": "B", "scores": {"a": 0.5, "b": 1.0, "c": 0.0}},
               {"id": "C", "name": "C", "scores": {"a": 0.0, "b": 0.5, "c": 1.0}}]}
    check("condorcet cycle yields no winner", condorcet(cyc) == [])
    iv = load_intervals(INTERVALS, data)
    ranks = interval_ranks(data, iv)
    check("joint intervals do not guarantee top-1 (counter-proof)",
          not any(g for _, _, _, g in ranks.values()))
    check("joint intervals let several paths be first",
          sum(1 for _, _, can, _ in ranks.values() if can) >= 2)
    check("compare: identical files have no diffs", diff_scores(data, data) == [])
    mutant2 = json.loads(json.dumps(data))
    mutant2["paths"][0]["scores"]["generalization"] = min(
        1.0, mutant2["paths"][0]["scores"]["generalization"] + 0.1)
    dd = diff_scores(data, mutant2)
    check("compare: one edited cell shows up", len(dd) == 1 and abs(dd[0][0] - 0.1) < 1e-9)
    check("cell spread: identical raters have zero spread",
          all(max(v) - min(v) == 0 for v in cell_spread(data, [data, data]).values()))
    check("cell spread: one edited cell is detected",
          sorted((max(v) - min(v), k) for k, v in
                 cell_spread(data, [data, mutant2]).items())[-1][0] > 0)
    check("leader is not invariant to dropping a criterion",
          any(top != base_top for top, _ in leave_one_out(data).values()))
    failed = checks.count(False)
    print(f"selftest OK ({len(checks) - failed}/{len(checks)})")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--evidence", type=Path, default=DEFAULT)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--equal-weights", action="store_true")
    ap.add_argument("--deep", action="store_true")
    ap.add_argument("--intervals", type=Path, nargs="?", const=INTERVALS, default=None)
    ap.add_argument("--compare", type=Path, default=None)
    ap.add_argument("--raters", type=Path, nargs="+", default=None)
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    try:
        data = load(args.evidence)
        if args.compare:
            return compare(data, load(args.compare))
        if args.raters:
            return rater_report(data, args.raters)
        if args.intervals:
            ranks = interval_ranks(data, load_intervals(args.intervals, data))
            for pid, (worst, best, can, guaranteed) in ranks.items():
                print(f"intervals {pid}: rank {worst}-{best} "
                      f"can_first={can} guaranteed={guaranteed}")
            return 0
    except (OSError, ValueError) as exc:
        print(f"READ_FAIL {exc}", file=sys.stderr)
        return 2
    return report(data, args.equal_weights, args.deep)


if __name__ == "__main__":
    sys.exit(main())
