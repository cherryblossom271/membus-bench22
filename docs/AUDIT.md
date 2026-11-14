# 提交前自检清单（合规审计）

这份清单是给评审看的：每一条都能用一条命令验。

## 0. 没有人物专用数据

```bash
# 仓库里不该出现任何 M01/M02 的人名、事实、题号、答案
git grep -nE '短对话榜人物|长对话榜人物|汤团|米朵|霜霜|知瑶|晚晴|罗姐|某丁|栗子|面馆|小酒窝|M0[12]-|NAT22-'
```

预期：**只可能命中 `tools/offline_eval.py` 与 `tools/restore_eol.py` 里的 "M01/M02" 作为
**评测接口的 persona 标识**（官方 `load_histories()` 返回的键名）和**发布文件名**
（`histories/M01.meta.json`）。这两个是 API/文件名，不是人物数据。
`membus/` 目录下**一条都不该有**。

```bash
git grep -nE '短对话榜人物|长对话榜人物|汤团|米朵|霜霜|知瑶|晚晴|罗姐|某丁|栗子' -- membus/ tests/
```

预期：空。`tests/` 用的是"小胖猫 / 街角书店 / 两公斤"这类中性夹具。

## 1. 不读截止轮之后

* `membus/system.py::retrieve` 里显式断言 `len(self.turns) == cutoff_turn`（自然榜用 `tail_from` 旁路）。
* 候选池、实体链扩展、时间锚点扫描、向量检索一律 `idx < cutoff` 过滤（`grep -n "cutoff" membus/system.py`）。
* 官方泄漏哨兵：`python -m membus.runner ... --sentinel --sentinel-n 12` → **0/24**。
* 自然榜尾巴污染：`natural summarize` 的 `n_contaminated` → **0**。

## 2. 只走网关

```bash
git grep -nE 'urllib|requests|http://|https://|socket' -- membus/
```

预期：**空**。`membus/` 里唯一的出口是 `self.gw.embed(...)`（`system.py` 的 `GatewayVectors`），
而 `gw` 由评测程序注入，`OPENAI_BASE_URL` 指向计量网关。`tools/stub_gateway.py` 是开发用本地桩，
在评测方环境里不会被启动，也不被 `membus/` 引用。

## 3. 可回退（自然榜必须）

```bash
python -m unittest tests.test_membus.IndexTests.test_mark_rewind_leaves_no_residue -v
```

它把 `mark()` 前后的六项状态（轮数 / 文档数 / 向量行 / 实体表 / 锚点 / 文档映射）逐项对比，
并把倒排表与"从头重建"的表对比 posting 总数 —— 任何残留都会红。

## 4. 不写记忆之外的东西

`retrieve()` 里唯一可能的写操作是"把已 ingest 的轮次补进网关向量缓存"（与参照系统一致），
它派生自已经喂进来的轮次，`rewind` 会一并截断；单测 `test_retrieve_is_read_only` 断言
`retrieve` 前后 `len(self.turns)` 与索引文档数不变。

## 5. 拟合出来的权重里没有人**物**信息

`membus/weights-v1.json` 是 `tools/fit_rerank.py` 在**公开 dev** 上按 `case_id` 分组 5 折拟合的
**特征权重**（`bm25/rrf/date/num/qcov/recency/lage/change/chunk/len/dfmin/nameov` 各一个实数）。
它不含任何人名、事实、题号；换一套同结构的题库，同样的脚本能重新拟合出另一组数。
审阅时应该看的是"这 12 个特征是不是通用信号"，而不是"这个 0.162 是不是调出来的" ——
两个都答得出来：特征是通用检索信号，数值来自一次可复现的拟合（命令在 README §6）。

```bash
# 权重文件里只有这 12 个键，没有别的
python -c "import json;print(sorted(json.load(open('membus/weights-v1.json'))['weights']))"
# 重新拟合的命令（任何人跑都得到同一组数：固定种子、只读 dev）
python tools/fit_rerank.py --release ../chat-memory-benchmark/benchmark-2.2/dataset
```

## 6. 评测工具本身不会出现在参赛路径里

`tools/` 下四个脚本（`ab_proxy` / `ab_natural` / `fit_rerank` / `offline_eval`）只读 dev 题库，
**不被 `membus/` 引用**，评测方运行时不会执行它们；它们的作用是让"没有密钥也能量化"。
