# 运行说明（复现 / 提交用）

本次提交 `bench22-final-r2` 基于 `bench22-final-r1`。使用本目录的代码和 `VERSION.json` 中的 `final_config_env`。支持 CLI 和 `entry.create_system(gateway)`。

在本工作区用 PowerShell 重放本地 dev 对照时，先执行下列命令。需要官方答题模型时，把第二条路径指向评测方提供的 harness。

```powershell
$candidate = 'D:\blencher\work\membus-competition'
$env:PYTHONPATH = "$candidate;D:\blencher\runs\harness"
$config = Get-Content -Raw -LiteralPath "$candidate\VERSION.json" | ConvertFrom-Json
$config.final_config_env.PSObject.Properties | ForEach-Object {
    [Environment]::SetEnvironmentVariable($_.Name, [string]$_.Value, 'Process')
}
python -B -m unittest discover -s "$candidate\tests" -q
```

---

## 0. 前置

```bash
git clone https://github.com/Ornn8/chat-memory-benchmark.git     # 官方仓（公开）
# 将当前候选目录放在工作区的 membus-bench22 位置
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
export PYTHONPATH=/abs/path/to/membus-bench22:$PWD/harness
export MEMBUS_TEMPORAL_STATE_V2=1
export MEMBUS_BUDGET_MIN=3100
export MEMBUS_EMBED_MODE=local
export MEMBUS_USE_VECTOR=0
export MEMBUS_LENDING_SUMMARY=1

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
MEMBUS_TEMPORAL_STATE_V2=1
MEMBUS_LENDING_SUMMARY=1       # 出借本金汇总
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

完整复现配置以当前目录的 `VERSION.json` 为准。

## 3. 离线自检（不需要密钥，30 秒）

```bash
cd membus-bench22
python -m unittest discover -s tests -q          # 期望：Ran 32 tests ... OK
python -c "import membus; membus.install(); from bench22.systems import REGISTRY; \
           print('membus-bench22' in REGISTRY)"  # 期望：True（需要 PYTHONPATH 指向官方 harness）
```

## 4. 官方离线校验（不需要密钥）

```bash
cd chat-memory-benchmark/benchmark-2.2
python dataset/read_exam_v22.py --verify-all
python -m unittest discover -s ../tests -p "test_bench22*.py"
```

## 5. 本地验证和报名

提交版本以公开仓库里的 commit 或 tag 为准，冻结期限见官方 `benchmark-2.2/RULES.md`。
