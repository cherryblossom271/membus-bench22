# membus-bench22

给 **中文陪伴记忆 Benchmark 2.2**（`Ornn8/chat-memory-benchmark`）写的一个完全独立、MIT 许可的记忆引擎。
它只实现官方适配器（`ingest` / `retrieve` / `mark` / `rewind` / `begin_tail`），不改评测仓一行代码，
只用 **Python 标准库 + numpy**，干净检出即可跑。

**本次提交 `bench22-final-r2`** 使用已测的 `bench22-competition-candidate` 源码和配置，基于 `bench22-final-r1`。自然榜在明确请求续作时找回已有设定。问答榜通过 `MEMBUS_LENDING_SUMMARY=1` 启用出借本金明细。使用本目录作为模块搜索路径，并按 `VERSION.json` 的 `final_config_env` 设置环境。下方历史成绩和提交说明对应基线 r1。

| 文档 | 内容 |
|---|---|
| [RUN.md](RUN.md) | 运行 / 复现 / 提交步骤（两条挂载方式、环境变量、干净目录实跑） |
| [MODEL_DECLARATION.md](MODEL_DECLARATION.md) | 模型申报（系统侧零调用） |
| [COMPLIANCE.md](COMPLIANCE.md) | 赛制合规审计（15 项逐条 + 证据） |
| [VERSION.json](VERSION.json) | 版本、commit、tag、依赖、最终配置、本地全量估计 |

## 基线 r1 的配置与历史本地估计

```
MEMBUS_TEMPORAL_STATE_V2=1     MEMBUS_BUDGET_MIN=3100     MEMBUS_EMBED_MODE=local
其余全部开关 = 0（证据打包 / 原子化 / 叙述合并 / 语义 / 实体链接 … 均关闭）
```

| 榜 | A | C（元） | S |
|---|---|---|---|
| 短对话（417 题） | 41.88 | 1.167 | 42.89 |
| 长对话（392 题） | 42.94 | 2.421 | 46.80 |
| 自然用记忆（150 回合） | 57.95（R 41.79 / P 94.50） | 0.351 | 63.95 |
| **综合** | | | **54.40** |

> 这是**本地全量开发集估计**（deepseek-flash 判分），**不是官方网关跑、不是封存集成绩**。
> 编造率 2.00%（Wilson 上界 5.71%）、克制率 92.54%、泄漏 0、格式失败 0。

```
membus/
  system.py     适配器本体：ingest 零 LLM 调用、retrieve 五段流水线、mark/rewind 全量回退
  lexical.py    双粒度 BM25（轮级 + 长轮子块级），增量、可截断
  vector.py     零调用的 hashed n-gram 向量通道（默认关闭；可切到 gw.embed）
  temporal.py   TemporalAnchorIndex：到期/截止/周年/固定安排/挂念/叫停 六类时间锚点
  entities.py   EntityStateChain：低频实体的版本链（改口、推迟、取消、翻篇）
  fuse.py       RRF + 本地特征重排（日期命中/实体命中/版本新旧/时间衰减）
  render.py     记忆文本：预算内渲染、预计算星期与距今天数、长轮句子聚焦
  policy.py     两榜不同的契约头与"该不该翻旧账"的闸
  calendar_cn.py 星期/农历换算（2024-2031 生日、腊月、春节这类日期必须算得出来）
  runner.py / natural_cli.py  官方 runner / natural 的薄包装（先注册再交给官方 CLI）
entry.py        `create_system(gateway)` 入口 shim（与 CLI 包装器等价）
tests/
  test_membus.py    20 条离线单测：农历、日期解析、分词、rewind 零残留、只读、截断断言
docs/
  HANDOVER.md    交接：现状/数据/配置/坑/下一步（下一个人先读这个）
  DESIGN.md      为什么这么设计（每个武器的动机与取舍）
  RESULTS.md     离线实测数据与成本推算（含"哪些是实测、哪些是推算"）
  AUDIT.md       审计记录
```

> 开发期的评测/拟合工具（`offline_eval` / `ab_proxy` / `ab_natural` / `fit_rerank` / `stub_gateway` /
> `restore_eol` / `local_run` / `local_natural` / `bench_recall`）**不在本仓**，它们属于研究归档。
> 理由：其中 `fit_rerank.py` 会读取公开开发集的答案键，参赛仓里不应出现任何读答案的代码。

## 一分钟跑起来

```bash
git clone https://github.com/Ornn8/chat-memory-benchmark.git
git clone <this repo> membus-bench22 && git -C membus-bench22 checkout bench22-final-r1

cd chat-memory-benchmark/benchmark-2.2
export PYTHONPATH=../..:/abs/path/to/membus-bench22
export MEMBUS_TEMPORAL_STATE_V2=1 MEMBUS_BUDGET_MIN=3100 MEMBUS_EMBED_MODE=local
python -m membus.runner --release dataset --system membus-bench22 --split dev --run R1
```

完整命令、自然用记忆榜的三步、离线自检见 [RUN.md](RUN.md)。


## 三条底线（对应 RULES.md）

1. **零人物数据 / 零硬编码。** 仓里没有任何 M01 / M02 的人名、事实、题号、答案。
   `calendar_cn.py` 里是一张 2024-2031 的农历月长表（公历与农历的换算数据，跟评测人物无关）；
   所有阈值都在 `config.py` 里，用公开开发集调出来，注释写了为什么。
2. **绝不读截止轮之后。** 记忆只由 `ingest(turn)` 喂进来；`retrieve` 里显式断言
   `len(self.turns) == cutoff_turn`，候选集、时间锚点、实体链一律 `idx < cutoff` 过滤；
   自然榜的探针尾巴单独记在 `tail_from` 之后，锚点扫描用**真截止轮**，不会把尾巴当"今天到期"。
   泄漏哨兵实测 **0/24**（`runs/.../sentinel-enforced.json`），尾巴污染实测 **0**。
3. **所有模型调用都走 `OPENAI_BASE_URL` 网关。** 本引擎默认**一次模型调用都不发**（成本满分策略）；
   唯一可能发声的通道是 `gw.embed`，且默认只在自然用记忆榜开启（`embed_mode=gateway` +
   `embed_quiz=False`），失败自动回退到本地向量通道。没有第二个网络出口。

## 成本与开关

| 环境变量 | 默认 | 说明 |
|---|---|---|
| `MEMBUS_EMBED_MODE` | `gateway` | `local` = 全程零调用；`gateway` = 自然榜用 `gw.embed`（问答榜另见下一条） |
| `MEMBUS_EMBED_QUIZ` | `0` | `1` = 两个问答榜也用网关向量（更准，但 C 会涨） |
| `MEMBUS_USE_VECTOR` | `0` | 本地 hashed 向量通道。**实测有害**（RRF 稀释），默认关，只留作对照 |
| `MEMBUS_POOL` | `120` | 候选池。答案轮次常在 BM25 的 40–400 名，池太小就进不来 |
| `MEMBUS_CHUNK_PER_TURN` | `2` | 一个轮次最多占几个候选（长信会有 ~6 个子块，不去重就把池子挤窄） |
| `MEMBUS_RERANK_WEIGHTS` | `weights-v1.json` | dev 拟合的重排权重；置空 = 回到手调权重 |
| `MEMBUS_RENDER_MODE` | `auto` | `auto`/`fact`/`whole`/`compact`。`auto` 按平均轮长选：短消息留带数值的句子、长信留整封 |
| `MEMBUS_BUDGET_MIN` / `_FACTOR` / `_MAX` | `3400` / `22.0` / `7000` | 记忆字符预算 = clamp(factor × 平均轮长) |
| `MEMBUS_NATURAL_FLOOR` / `_CAP` | `3300` / `3400` | 自然榜预算区间（那一榜 `C_ref` 大，但越过 `C_ref/4` 就白掉 3 分/翻倍） |
| `MEMBUS_PICKS_QUIZ` / `_NATURAL` | `26` / `10` | 片段条数上限（真正生效的上限是字符预算） |
| `MEMBUS_DUE_BACK_DAYS` / `_FWD_DAYS` | `0` / `1` | 到期窗口；`−1` 会把"昨天的事"当提醒 |
| `MEMBUS_RERANK_MODE` | `full` | `bm25` / `fused` 是消融开关 |

留余量的建议：三个榜现在的成本项是 **+1.07 / +4.18 / +6.00**（短/长/自然），自然榜余量 15%。
想把短榜的成本项赚回来（+1.07 → +5.5）就把 `MEMBUS_BUDGET_MIN` 压回 1150 ——
实测代价是 reach 掉 20pp（见 `docs/RESULTS.md §2`），所以默认不这么做。

## 许可

MIT，见 [LICENSE](LICENSE)。
