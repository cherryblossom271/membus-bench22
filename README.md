# membus-bench22

给 **中文陪伴记忆 Benchmark 2.2**（`Ornn8/chat-memory-benchmark`）写的一个完全独立、MIT 许可的记忆引擎。
它只实现官方适配器（`ingest` / `retrieve` / `mark` / `rewind` / `begin_tail`），不改评测仓一行代码，
只用 **Python 标准库 + numpy**，干净检出即可跑。

```
membus/
  system.py     适配器本体：ingest 零 LLM 调用、retrieve 五段流水线、mark/rewind 全量回退
  lexical.py    双粒度 BM25（轮级 + 长轮子块级），增量、可截断
  vector.py     零调用的 hashed n-gram 向量通道（可选切到 gw.embed）
  temporal.py   TemporalAnchorIndex：到期/截止/周年/固定安排/挂念/叫停 六类时间锚点
  entities.py   EntityStateChain：低频实体的版本链（改口、推迟、取消、翻篇）
  fuse.py       RRF + 本地特征重排（日期命中/实体命中/版本新旧/时间衰减）
  render.py     记忆文本：预算内渲染、预计算星期与距今天数、长轮句子聚焦
  policy.py     两榜不同的契约头与"该不该翻旧账"的闸
  calendar_cn.py 星期/农历换算（2024-2031 生日、腊月、春节这类日期必须算得出来）
  runner.py / natural_cli.py  官方 runner / natural 的薄包装（先注册再交给官方 CLI）
tools/
  offline_eval.py   零模型调用的检索级评测（reach / fact_coverage / due 孪生 / 成本）
  stub_gateway.py   本地桩网关，只为无密钥环境下跑通官方协议与泄漏哨兵
  restore_eol.py    修复官方仓 3 个文件的 CRLF 行尾（否则 B7 sha 校验必红）
tests/
  test_membus.py    20 条离线单测：农历、日期解析、分词、rewind 零残留、只读、截断断言
docs/
  HANDOVER.md    交接：现状/数据/配置/坑/下一步（下一个人先读这个）
  DESIGN.md         为什么这么设计（每个武器的动机与取舍）
  RESULTS.md        离线实测数据与成本推算（含"哪些是实测、哪些是推算"）
```

## 一分钟跑起来

```bash
# 0) 官方仓 + 本仓放在同一层
git clone https://github.com/Ornn8/chat-memory-benchmark.git
git clone <this repo> membus-bench22

# 1) 修掉官方仓的行尾坑（B7 的三个 sha 只有在 CRLF 下才对）
python membus-bench22/tools/restore_eol.py --release chat-memory-benchmark/benchmark-2.2/dataset

# 2) 官方离线校验 + 官方单测（不需要密钥）
cd chat-memory-benchmark/benchmark-2.2
python dataset/read_exam_v22.py --verify-all
python -m unittest discover -s ../tests -p "test_bench22*.py"

# 3) 本仓单测（不需要密钥）
cd ../../membus-bench22
python -m unittest discover -s tests -v

# 4) 零成本检索级评测（不需要网关、不需要密钥）
python tools/offline_eval.py --release ../chat-memory-benchmark/benchmark-2.2/dataset \
    --systems membus-bench22,bm25-recent6 --out ../_bench22_out
```

正式跑（评测方环境，`OPENAI_BASE_URL` 指向计量网关）：

```bash
cd chat-memory-benchmark/benchmark-2.2
PYTHONPATH=../membus-bench22 python -m membus.runner \
    --release dataset --system membus-bench22 --split dev --run R1
PYTHONPATH=../membus-bench22 python -m membus.natural_cli run \
    --release dataset --natural dataset/natural --system membus-bench22 --split dev --run R1
```

也可以不用包装器，自己 `import membus; membus.install()`，官方 runner 里就多了
`--system membus-bench22`（以及别名 `membus` / `membus-lite` / `membus-v22`）。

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
| `MEMBUS_COMPACT_PICKS` | `1` | 历史片段按"一行一条"渲染（同字符装 3 倍记录，收益最大的一处） |
| `MEMBUS_BUDGET_MIN` / `_FACTOR` / `_MAX` | `1600` / `12.0` / `5000` | 记忆字符预算 = clamp(factor × 平均轮长) |
| `MEMBUS_NATURAL_FLOOR` | `4500` | 自然榜预算地板（那一榜 `C_ref` 大，字符便宜） |
| `MEMBUS_PICKS_QUIZ` / `_NATURAL` | `26` / `10` | 片段条数上限（真正生效的上限是字符预算） |
| `MEMBUS_RERANK_MODE` | `full` | `bm25` / `fused` 是消融开关 |

留余量的建议：自然榜成本已经贴地板（2.83 vs 2.87），想稳一点就
`MEMBUS_NATURAL_FLOOR=3300` —— 实测 3349 字符时 X 类召回同样是 54.3%（再往上不涨）。

## 许可

MIT，见 [LICENSE](LICENSE)。
