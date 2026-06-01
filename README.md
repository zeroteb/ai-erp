# ai-erp

> 把 AI 编程从 **「token maxing」** 转成 **「ROI maxing」**。
>
> 不要只问「烧了多少 token」，要问「每一块钱 token 到底产出了多少价值」。

`ai-erp` 把 **Claude Code 的会话日志（成本侧）** 和 **Git 提交（产出侧）** 关联起来，
算出每个任务的投入产出比（ROI），自动标出**完全没价值的任务**，给出**成本优化建议**、
**模型降配建议**和**日常任务的 A/B 测试**结论。纯标准库实现，开箱即用。

---

## 30 秒上手

```bash
# 用内置示例数据，一次性看全部报表（无需任何真实数据）
python -m ai_erp.cli all --demo

# 或装成命令
pip install -e .
aierp all --demo
```

接真实数据：

```bash
# Claude 日志(默认 ~/.claude/projects) + 你的若干 git 仓库
aierp summary --repo /path/to/repoA --repo /path/to/repoB --since "30 days ago"

# 先采集成快照(便于 CI / 复用)，再分析
aierp ingest -o snapshot.json --repo /path/to/repo
aierp all --dataset snapshot.json
```

---

## 功能 ↔ 命令对照

| 需求 | 命令 | 说明 |
|------|------|------|
| **1a** 统计成本与产出的关系 | `aierp summary` | 总成本 / 总价值 / 组合 ROI / 浪费占比 / 可省金额 |
| **1b** 用 Claude header / Git commit 生成摘要 | （自动）| 解析会话 `usage` + commit `--numstat`，按 `Session-Id:` trailer 强关联 |
| **1c** 不同层级 Zoom In / Zoom Out | `aierp zoom` | `--level portfolio/project/task/session`；`--into <项目>` 钻取 |
| **2** 分析高消耗任务并给优化建议 | `aierp optimize` | 缓存命中率低 / 输出过大 / 反复试探 / 零价值，每条都带可复制的改进 prompt |
| **3a** 任务难度分级 + 能否用更便宜模型 | `aierp tier` | 客观信号打分分 T1–T4，低难度用贵模型则建议降配并估算省钱额 |
| **3b** 日常/周期任务做 A/B 测试 | `aierp abtest` | 按任务类型归组，按模型档位拆 A/B，比较成本/价值/ROI 并给结论 |
| **标记完全没价值的任务** | `aierp flag` | ⚫ ZERO_VALUE（烧钱无产出）/ 🔴 NEGATIVE（产出被回滚） |

---

## 它是怎么判断「价值」的

价值是**代理指标**，口径完全透明、可调（见 `metrics.py` 的 `ValueWeights`）：

```
value_score = 2.0 × 改动文件数
            + 6.0 × log10(1 + 改动行数)     # 用 log 压缩，防止"刷行数"骗分
            + 3.0 × 存活提交数
            − 4.0 × 被回滚提交数
ROI = value_score / cost_usd                 # 每美元价值点
```

只统计 **存活的提交**（被 `revert` 的、纯抖动的不算）。

**任务判定**（`valuecheck.py`）：

- ⚫ **ZERO_VALUE** — 花了钱（≥ `cost_floor`）、有工具调用，却没有任何存活产出 → 重点要砍的对象
- 🔴 **NEGATIVE** — 产出被回滚 / 纯抖动，越做越糟
- 🟡 **LOW_VALUE** — 有产出但 ROI 落在后 25%
- 🟢 **OK / HIGH_VALUE** — 正常 / 前 25%

> 没烧 token 的任务（纯人工提交、独立 revert）不会被误判为浪费。

---

## 架构

```
ai_erp/
  pricing.py        模型定价表 + token→$ 换算（可注入企业自有价）
  models.py         Session / Commit / Task / Dataset 数据模型
  ingest/
    claude_logs.py  解析 ~/.claude/projects/**/*.jsonl
    git_commits.py  git log --numstat 解析 + revert/trailer 识别
  correlate.py      会话 ↔ 提交 关联成 Task（显式 trailer 优先，其次时间窗）
  metrics.py        价值评分 & ROI                      → 需求 1a
  zoom.py           portfolio/project/task/session 分层  → 需求 1c
  optimize.py       高消耗任务优化探针 + 改进 prompt      → 需求 2
  tiering.py        难度分级 + 降配建议                  → 需求 3a
  abtest.py         日常任务 A/B 测试                    → 需求 3b
  valuecheck.py     零价值 / 负价值标记
  analyze.py        流水线编排
  report.py         终端 / Markdown 报表
  cli.py            命令行入口
```

数据流：`ingest → correlate → metrics → tiering → valuecheck → (zoom / optimize / abtest) → report`

---

## 接入真实数据的两点说明

1. **成本口径**：`pricing.py` 里是公开参考价的近似值，仅用于横向比较。需要精确账单
   请用 `pricing.set_pricing()` 注入你的协议价。
2. **关联准确度**：在 commit message 里加一行 `Session-Id: <会话id>`（或 `Task-Id:`）即可
   做到提交与会话的**强关联**；没有 trailer 时退化为「同项目 + 时间窗」的弱关联。

---

## 开发

```bash
pip install -e ".[dev]"
pytest -q
python examples/generate_sample.py   # 重新生成示例数据
```

许可证见 [LICENSE](./LICENSE)。
