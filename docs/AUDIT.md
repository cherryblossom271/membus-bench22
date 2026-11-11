# 提交前自检清单（合规审计）

这份清单是给评审看的：每一条都能用一条命令验。

## 0. 没有人物专用数据

```bash
# 仓库里不该出现任何 M01/M02 的人名、事实、题号、答案
git grep -nE '宋雨橙|孟远舟|汤团|米朵|霜霜|知瑶|晚晴|罗姐|薇薇|栗子|面馆|小酒窝|M0[12]-|NAT22-'
```

预期：**只可能命中 `tools/offline_eval.py` 与 `tools/restore_eol.py` 里的 "M01/M02" 作为
**评测接口的 persona 标识**（官方 `load_histories()` 返回的键名）和**发布文件名**
（`histories/M01.meta.json`）。这两个是 API/文件名，不是人物数据。
`membus/` 目录下**一条都不该有**。

```bash
git grep -nE '宋雨橙|孟远舟|汤团|米朵|霜霜|知瑶|晚晴|罗姐|薇薇|栗子' -- membus/ tests/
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
