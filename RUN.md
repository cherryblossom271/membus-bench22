# 运行说明（复现 / 提交用）

冻结版本 `bench22-final-r1`。两条路都可以：**CLI 包装器**（推荐，不需要改官方仓）或 **entry 模块**。

---

## 0. 前置

```bash
git clone https://github.com/Ornn8/chat-memory-benchmark.git     # 官方仓（公开）
git clone <本仓地址> membus-bench22                                # 本仓，冻结在 tag bench22-final-r1
python --version          # 需要 3.10+
python -m pip install numpy
```

目录关系（官方 runner 要能找到 `bench22` 与本仓的 `membus`）：

```
work/
  chat-memory-benchmark/benchmark-2.2/{dataset,harness}
  membus-bench22/{membus,entry.py,tests}
```

## 1. 两条挂载方式

### 1a. CLI 包装器（推荐）

```bash
cd chat-memory-benchmark/benchmark-2.2
export PYTHONPATH=../..:/abs/path/to/membus-bench22
export MEMBUS_TEMPORAL_STATE_V2=1
export MEMBUS_BUDGET_MIN=3100
export MEMBUS_EMBED_MODE=local

# 问答榜（M01 / M02）
python -m membus.runner --release dataset --system membus-bench22 --split dev --run mine

# 自然用记忆榜
python -m membus.natural_cli run --release dataset --natural dataset/natural \
    --system membus-bench22 --split dev --run mineN
python -m membus.natural_cli judge --release dataset --natural dataset/natural \
    --system membus-bench22 --split dev --run mineN
python -m membus.natural_cli summarize --release dataset --natural dataset/natural \
    --system membus-bench22 --split dev --run mineN
```

`membus.runner` / `membus.natural_cli` 只做两件事：`membus.install()` 把 `membus-bench22`
（以及别名 `membus` / `membus-lite` / `membus-v22`）注册进官方 `REGISTRY`，然后把参数原样交给官方 CLI。
**不改官方仓任何一行代码。**

### 1b. entry 模块（如果评测方按 entry 约定加载）

```python
from entry import create_system
memory = create_system(gateway)      # 返回 MembusSystem；ingest / retrieve / mark / rewind 齐备
```

## 2. 环境变量（最终配置）

```bash
MEMBUS_TEMPORAL_STATE_V2=1     # 唯一开启的算法开关
MEMBUS_BUDGET_MIN=3100         # 记忆字符预算下限（成本参数）
MEMBUS_EMBED_MODE=local        # 关闭向量通道 → 系统侧零模型调用
MEMBUS_EMBED_QUIZ=0
MEMBUS_USE_VECTOR=0
# 以下全部为 0（默认即 0，写出来是为了审计）
MEMBUS_EVIDENCE_PACKING_ENABLED=0  MEMBUS_FACT_MEMORY_V2=0  MEMBUS_EVENT_NARRATIVE_V2=0
MEMBUS_LONG_RENDER_V2=0            MEMBUS_SEMANTIC_RECALL=0 MEMBUS_SEMANTIC_NATURAL=0
MEMBUS_ENTITY_LINK=0  MEMBUS_ATTR_TRIPLE=0  MEMBUS_RECALL2=0
MEMBUS_DENSE_RENDER2=0  MEMBUS_EVENT_FOCUS=0  MEMBUS_IMPLICIT_EVENT=0
```

> 只有前两行**必须**设；其余都是代码默认值。冻结版本的行为不依赖任何密钥、任何本机路径。

## 3. 离线自检（不需要密钥，30 秒）

```bash
cd membus-bench22
python -m unittest discover -s tests -q          # 期望：Ran 20 tests ... OK
python -c "import membus; membus.install(); from bench22.systems import REGISTRY; \
           print('membus-bench22' in REGISTRY)"  # 期望：True（需要 PYTHONPATH 指向官方 harness）
```

## 4. 官方离线校验（不需要密钥）

```bash
cd chat-memory-benchmark/benchmark-2.2
python dataset/read_exam_v22.py --verify-all
python -m unittest discover -s ../tests -p "test_bench22*.py"
```

## 5. 干净目录实跑（我们做过，可复现）

```bash
# 全新目录，只用 tag 的快照 + 官方仓，不复用任何缓存
mkdir -p clean && cd clean
git clone https://github.com/Ornn8/chat-memory-benchmark.git
git clone <本仓地址> membus-bench22 && git -C membus-bench22 checkout bench22-final-r1
# 按 §1a 设好 PYTHONPATH 与环境变量后跑三榜
```

预期（本地全量开发集，deepseek-flash 判分，**非官方成绩**）：

| 榜 | A | C（元） | S |
|---|---|---|---|
| M01（417 题） | 41.88 | 1.167 | 42.89 |
| M02（392 题） | 42.94 | 2.421 | 46.80 |
| 自然（150 回合） | 57.95（R 41.79 / P 94.50） | 0.351 | 63.95 |
| 综合 | | | **54.40** |

单轮波动：同配置跨轮 A 漂移可达 ±3（我们实测过 M01 37–43、M02 38–44 的区间），
所以**单次复现落在 §5 表格 ±3 内属正常**；比较两个版本必须同轮相邻配对。

## 6. 提交（按 RULES.md）

1. 开 issue（模板 `challenge-entry.yml`），`kind` 选 **提交冻结版本（2026-12-03 00:00 之前）**；
2. 填：系统名称 / 开源仓库地址 / 许可证（MIT）/ **commit 或 tag：`bench22-final-r1`** / 模型清单（见 `MODEL_DECLARATION.md`）/ 联系方式；
3. 勾选四项确认（其中第 4 项"无 M01/M02 专用数据"已由 `COMPLIANCE.md` 验证）；
4. 押金 ¥50 与试跑申请按 issue 里的私下约定流程（**仓库里没有收款方式，不要在任何公开处填个人信息**）。

## 7. 常见问题

| 现象 | 原因 | 处置 |
|---|---|---|
| `ModuleNotFoundError: bench22` | `PYTHONPATH` 未指向官方 `harness/` | 见 §0 目录关系 |
| `--system membus-bench22` 报 unknown choice | 没走 `python -m membus.runner`（绕过注册） | 改用包装器，或先 `import membus; membus.install()` |
| 分数比 §5 低很多 | 判分模型/网关不同，或跨轮漂移 | 同轮配对比较；不要跨会话比绝对分 |
| 官方仓文件行尾 sha 校验失败 | 上游 3 个文件是 CRLF | 归档包里有 `restore_eol.py`（**不在参赛包里**，属开发工具） |
