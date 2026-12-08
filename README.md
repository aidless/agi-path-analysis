# agi-path-analysis

五条 AGI 路径 × 五个判据：打分落盘、权重显式、结论可反驳。

一句话结论：**加权和下最可能的路径是「LLM + 状态 + 环境 + 验证闭环」（0.750）**；
但换聚合规则会换赢家——逐判据多数决的赢家是「纯符号」——见下。两条规则都认为「更大的单一模型」不是答案。

## 快速开始

```bash
bash check.sh                                  # selftest 全绿
python3 tools/score_paths.py --report           # 排名 + 敏感性
python3 tools/score_paths.py --report --deep    # + 并列/两两多数决/删判据
python3 tools/score_paths.py --report --equal-weights
python3 tools/score_paths.py --intervals        # 区间盒上的名次（联合扰动）
python3 tools/score_paths.py --compare rater-b.json   # 两份评分的逐格差异
```

## 排名（默认权重，2026-12-07）

| 排名 | 路径 | 分数 |
|---|---|---|
| 1 | LLM + 状态 + 环境 + 验证闭环 | 0.750 |
| 2 | 纯符号 / 经典规划 | 0.635 |
| 3 | 具身 + RL | 0.635 |
| 4 | 纯 scaling（更大 LLM） | 0.425 |
| 5 | 纯扩散 / 视频世界模型 | 0.295 |

等权下排名不变（loop 0.740 第 1）。稳健性三测：

- 权重 ±0.05：top-1 稳定 10/10
- 分数 ±0.1：top-1 稳定 50/50
- 名次区间（单分数 ±0.1）：loop 1–1，symbolic/embodied 2–3，scaling 4–4，world_models 5–5
- 到 top-1 翻转的最小单分数改动：0.460（把 symbolic.generalization 从 0.3 抬到 0.76）

**稳健性成立不等于判断正确**：分数是 C 级判断，硬的是判据与证据。

聚合规则分歧（`--deep`）：

- **逐判据多数决（Condorcet）的赢家是「纯符号」**：它 3–2 胜 loop、3–2 胜 embodied。
  loop 靠两个高权重判据领先，纯符号则在 3 个判据上更强。
- **删除单判据**：只有删掉 generalization 会让 symbolic 登顶（0.747 vs 0.733，gap 0.013）；
  删其余四个判据 loop 仍第一（gap 0.069–0.153）。也就是说 loop 的第一名有相当一部分押在
  「开放任务泛化」这个判据上。
- **精确并列**：symbolic = embodied = 0.635，第 2/3 名由输入顺序决定，不是真差异。

### 区间与评分者（`--intervals`）

每个分数带 ±0.1 的区间（[score_intervals.json](evidence/score_intervals.json)，锚点见 [docs/rubric.md](docs/rubric.md)）。
在区间盒上做**联合**扰动（多格同时动，不是一次只动一格）：

- loop、symbolic、embodied 都可能排到第 1；**没有任何路径被保证第 1**
- loop 的最差名次是第 3；scaling / world_models 最好也只能到第 4
- 单格 ±0.1 时 top-1 稳定 50/50，但多格同时 ±0.1 就不保证——**局部稳健 ≠ 联合稳健**

多人评分：把 `path_scores.json` 复制成 `rater-<name>.json` 各自填写，用 `--compare` 看逐格差异（协议见 rubric）。

## 方法

五个判据：开放任务泛化、长时程状态、持续学习、单位成本、可验证性。
权重 0.25 / 0.25 / 0.20 / 0.15 / 0.15，全部写在 [path_scores.json](evidence/path_scores.json) 里，改一行即可重算。

证据等级：
- A = 本会话读过一手来源（[sources.json](evidence/sources.json) 带 URL）
- B = 二手（项目页、搜索摘要）
- C = 我的判断，无外部验证

## 文档

- [框架与判据](docs/day1-slice.md)
- [01 纯 scaling](docs/01-scaling.md)
- [02 扩散 / 世界模型](docs/02-world-models.md)
- [03 符号 / 规划](docs/03-symbolic.md)
- [04 具身 + RL](docs/04-embodied.md)
- [05 LLM + 状态 + 环境 + 验证闭环](docs/05-loop.md)

## 不做

- 不是五领域完整文献综述：每篇只固化「最强证据 + 已知失败 + 会改变判断的判据」。
- 不训练、不推理任何大模型。
- 不把 C 级判断写成 A 级证据。
