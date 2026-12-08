# agi-path-analysis

五条 AGI 路径 × 五个判据：打分落盘、权重显式、结论可反驳。

一句话结论：**最可能的路径是「LLM + 状态 + 环境 + 验证闭环」（0.750），不是更大的单一模型。**

## 快速开始

```bash
bash check.sh                                  # selftest 全绿
python3 tools/score_paths.py --report           # 排名 + 敏感性
python3 tools/score_paths.py --report --equal-weights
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
