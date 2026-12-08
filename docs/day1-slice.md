# Day 1 可运行切片：agi-path-analysis

## 目标

把「哪条路最可能实现 AGI」拆成可评分、可反驳的结构：
五条路径 × 五个判据，权重与打分全部落盘，附敏感性分析；
每条路径有独立的证据文档，结论标证据等级。

## 切片四要素

- 最小输入：`evidence/path_scores.json`（5 条路径 × 5 个判据的打分与理由）+ `evidence/sources.json`（带 URL 与等级的来源）。
- 最小输出：`python3 tools/score_paths.py --report` 的排名表与敏感性分析；`docs/01-*.md … 05-*.md` 五份路径笔记。
- 验收命令：`bash check.sh`（`score_paths.py --selftest` 全绿，exit 0）。
- 回滚点：本地 `rm -rf agi-path-analysis`；若已建远端仓库，`gh repo delete aidless/agi-path-analysis --yes`（需本人确认）。

## 判据（为什么是这五个）

AGI 的工作定义取三条最低要求：开放任务泛化、长时程状态保持、从经验中持续学习；
再补两条工程判据：单位成本、可验证性。权重是显式参数，不是隐藏假设。

## 不做（Day 1 之外）

- 不做完整的五领域文献综述：每个领域只固化「最强证据 + 已知失败 + 会改变判断的判据」。
- 不跑任何大模型训练或推理。
- 不把 C 级（我的判断、无外部验证）写成 A 级。
