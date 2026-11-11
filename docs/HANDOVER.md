# 交接 · 中文陪伴记忆 Benchmark 2.2 参赛仓 `membus-bench22`

> 写给**下一个接手的人**（新会话，没有任何上文）。读完这一份就能判断局面、复验、继续。
> 最后更新：v0.9.2（commit `4bdd28d`，tag `v0.9.2`）。
> 如果你只想看三行：① 东西在 `D:\harness deepseek\_bench22_contest\`；② 现在推算综合 **S≈53（区间 50–57）**，
> 对照 qwen-base 封存 48.7 / bm25 46.9；③ **A 是推算的**（这台机器没有密钥，官方 dev 跑发不出一次答题/判分调用）。

---

## 1. 目录与环境（照抄，别重新摸）

```
D:\harness deepseek\_bench22_contest\
├─ chat-memory-benchmark\            官方评测仓（干净 clone，唯一改动是 restore_eol.py 还原了 3 个文件的 CRLF）
│  └─ benchmark-2.2\
│     ├─ dataset\                    809 道 dev 题 + 两本历史 + 自然榜 95 探针
│     ├─ harness\bench22\            官方评测程序（未改一行）
│     └─ harness\runs\bench22\       官方 runner 的输出（contexts/answers/judgments/summary）
├─ membus-bench22\                   我们的参赛仓（MIT，2733 行 Python，git 仓，3 个 tag）
│  ├─ membus\                        引擎
│  ├─ tools\                         评测/桩网关/行尾修复
│  ├─ tests\test_membus.py           20 条离线单测
│  └─ docs\{DESIGN,RESULTS,AUDIT,HANDOVER}.md
└─ _bench22_out*\ _scratch\          我的实测输出与调试脚本（不进仓，可删）
```

**Python**：本机默认 `python`（3.12.10）**没有 numpy**。用这个：

```
C:\Users\31009\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe    # 3.12.14 + numpy 2.3.5
```

**密钥**：没有。`DASHSCOPE_API_KEY` / DeepSeek key 文件都不存在，所以 `bench22.gateway` 起不来、
官方 runner 的答题/判分调用会失败。**协议验证用我们的本地桩网关**（见 §6）。

---

## 2. 三条红线（违反任何一条就别干了）

1. **不许碰生产**：`D:\harness deepseek\herframe`、`inner-life`、`C:\MoonBox-dev\moonbox` 有另一个会话在维护；
   本任务的一切都在 `_bench22_contest\` 下。
2. **不许改官方仓代码**：官方仓只允许 `tools/restore_eol.py` 还原 3 个文件的 CRLF 行尾（内容不变），
   否则 `read_exam_v22.py` 的 B7 sha 校验必红 3 条（这是官方仓自己的行尾问题，不是我们的）。
3. **不许作弊**：仓里不能出现任何针对 M01/M02 的人名、事实、题号、答案；不能读截止轮之后；
   所有模型调用必须走 `OPENAI_BASE_URL` 网关。自查命令在 `docs/AUDIT.md`。

---

## 3. 局面：现在是什么水平

### 3.1 三榜实测（dev，零模型调用，可复现）

| 榜 | 池召回@120 | reach | fact_cov | 字符/题 | C（元/整榜） | 成本项 | S（推算） |
|---|---|---|---|---|---|---|---|
| 短对话 M01（417 题） | 56.4% | 39.5% | 55.9% | **1181** | 0.317（按 300 题口径） | **+5.47** | **≈50.3** |
| 长对话 M02（392 题） | 62.0% | **49.4%** | 67.8% | 4052 | 1.087 | **+6.00**（满） | ≈40.4 |
| 自然用记忆（95 探针） | — | **X 54.3% · X4 76.9%**（H 84.6%） | — | 3082 | 2.69（含自然榜 embed 1.21） | **+6.00**（满） | ≈61.1 |
| **加权 0.25/0.25/0.5** | | | | | 系统侧合计 ≈¥4.1 | | **≈53.2（50–57）** |

对照（官方公布）：qwen-base dev 41.8 / 封存 **48.7**；bm25-recent6 dev 44.5 / 封存 **46.9**。
bm25 的同类实测：M01 reach 42.4 / 1504 字符，M02 reach 48.3 / 6791 字符，自然榜 X 22.9% / X4 **0.0%**。

### 3.2 这个数里哪些是硬的

* **C 与成本项：精确。** 按官方 `prices.json`，`C ≈ 字符 × 0.69 × 1.296e-6 × 题量`（0.69 是用 bm25 公布的 C 反解的，与官方 `MEM_TOK_PER_CHAR=0.70` 一致）。
* **reach / fact_cov / X 类：实测**，口径与官方 `x_diagnostics` 一致（答案键 `anchors[].last_turn` 有没有进记忆文本）。
* **A：全是推算。** 短榜用两个公开基线校准 `A ≈ 42.7 + 0.055·reach`（bm25 42.4→45.0、full-context 86.0→47.4），
  长榜只能按同量级 bm25 外推，自然榜用官方 `200·R·P/(R+P)` + 假设 `m_X≈0.66·X_reach`、`P≈90.6`。
  方法全文在 `docs/RESULTS.md §3`，**别把 53 当榜单成绩**。

---

## 4. 已经做完的事（决策 + 被否掉的实验，省你重试）

引擎结构见 `docs/DESIGN.md`。三条关键结论都是**实测**出来的：

1. **瓶颈不是索引，是选层 + 字符预算。** BM25 的 recall@10/40/100/400 = 36.5/44.4/55.6/**70.3%** —— 七成的题索引里本来就有那一轮。
   → 所以做"压缩记录"：历史片段渲染成一行 `[第1234轮 11-05 周四 3天前] 用户：<70 字>`，同字符从 4–7 条变 12–20 条。
2. **我自己的 hashed n-gram 向量通道是有害的。** 关掉它：自然榜 X 51.4→**54.3%**、X4 69.2→**76.9%**（弱通道在 RRF 里稀释 BM25 名次）。
   → `use_vector=False` 默认关闭。**真正的语义通道只有 `gw.embed`**（见 §7 第 3 条）。
3. **分数对"内存量"的敏感度两榜差 17 倍。** 短榜 0.055 A/pp·reach（给 100 倍记忆只涨 2.4 分），自然榜约 0.9 A/pp。
   → 预算按榜分配：短榜压到成本地板附近（1150 字符），自然榜给到 3300（在 `C_ref/4` 地板内）。

被否掉、**不要重试**的实验：

| 实验 | 结果 |
|---|---|
| 本地 hashed 向量 + RRF | 自然榜 X −2.9pp、X4 −7.7pp（见上） |
| 每个 pick 的用户行 70→110 字符 | M02 reach 49.4→46.3（多给的 40 字换掉一整条记录） |
| 每个 pick 再加 40 字"小满" | M02 reach 49.4→45.7（事实在用户自己那句话里） |
| 自然榜 picks 从 10 收到 2（"只提到期的事"） | X 54.3→48.6（克制风险应由"低落不翻旧账 + 叫停闸"承担，不靠少给） |
| 实体 df 阈值 6→30（想抓人名这类常见词） | 自然榜 X 54.3→48.6（常见词稀释） |
| PRF 伪相关反馈（`prf_top=8`） | 零增益 |
| 自然榜预算继续加（3652/4365 字符） | X 停在 54.3%（饱和） |

---

## 5. 版本与回滚

```
4bdd28d  v0.9.2  记录密度轮（短时间戳 + 预算压到成本地板）      ← 当前
2baf822         文档口径修正
a1571f5  v0.9.1  实测轮（压缩记录 + 池 120 + 关掉本地向量）
480b15f  v0.9.0  第一版（零调用引擎 + 20 单测 + 三个工具）
```

回滚：`git -C membus-bench22 checkout v0.9.1`（或 `reset --hard`）。
所有配置都能用环境变量临时覆盖，**不用改代码**：`MEMBUS_<大写下划线名>`，例如 `MEMBUS_POOL=300`。

---

## 6. 五分钟复验（不需要密钥）

```powershell
$PY='C:\Users\31009\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe'
$base='D:\harness deepseek\_bench22_contest\membus-bench22'
$B='D:\harness deepseek\_bench22_contest\chat-memory-benchmark\benchmark-2.2'

# ① 我们的单测（20 条：农历/日期解析/rewind 零残留/只读/截止轮断言）
cd $base; & $PY -m unittest discover -s tests -v

# ② 官方离线校验（应 0 errors） + 官方单测（应 12 OK）
cd $B; & $PY dataset\read_exam_v22.py --verify-all
& $PY -m unittest discover -s ..\tests -p "test_bench22*.py"

# ③ 三榜离线实测（零调用，M01 约 15s、M02 约 70s、自然榜约 150s）
cd $base
& $PY tools\offline_eval.py --release "$B\dataset" --systems membus-bench22,bm25-recent6 --persona both --out ..\_out

# ④ 召回天花板（判断"索引里有没有"）
& $PY tools\bench_recall.py --release "$B\dataset" --persona M01

# ⑤ 协议 / 泄漏 / 尾巴污染（起本地桩网关；它没有模型质量，只验协议与成本口径）
$ledger = '"' + $B + '\harness\runs\bench22\spend-ledger.jsonl' + '"'
Start-Process $PY -ArgumentList @("tools\stub_gateway.py","--port","18877","--ledger",$ledger) -WorkingDirectory $base
$env:PYTHONPATH = $base + ';' + $B + '\harness'; $env:MEMBUS_EMBED_MODE='local'
& $PY -m membus.runner --release "$B\dataset" --system membus-bench22 --split dev --run chk --sentinel --sentinel-n 12 --gateway "http://127.0.0.1:18877/v1"
& $PY -m membus.natural_cli run     --release "$B\dataset" --natural "$B\dataset\natural" --system membus-bench22 --split dev --run chkN --sample 12 --gateway "http://127.0.0.1:18877/v1"
& $PY -m membus.natural_cli judge   --release "$B\dataset" --natural "$B\dataset\natural" --system membus-bench22 --split dev --run chkN --sample 12 --gateway "http://127.0.0.1:18877/v1"
Copy-Item "$B\harness\runs\bench22\spend-ledger.jsonl" "$B\harness\runs\bench22\natural\spend-ledger.jsonl" -Force
& $PY -m membus.natural_cli summarize --release "$B\dataset" --natural "$B\dataset\natural" --system membus-bench22 --split dev --run chkN --sample 12
```

**期望值**（v0.9.2 实测）：单测 20 OK / 官方 0 errors + 12 OK / M01 reach 39.5 cov 55.9 1181 字符 /
M02 49.4 67.8 4052 / 自然榜 X 54.3 X4 76.9 3082 / 哨兵 **0/24** / 自然榜 `leaks=0 contam=0`。

---

## 7. 下一步（按期望值排序，每条都能量化或明确标注"测不出"）

1. **离线 A 代理（推荐先做，免费、可复现）。**
   现在唯一没被离线量化的东西是"提示词层改动对 A 的影响"（准则文本、`[最新状态]` 标注、时间换算块要不要留）。
   做法：用官方通过规则在本地实现 `pass_proxy` —— 每题**所有 `required` 的硬事实**（数字/日期/量词 token）都在记忆文本里，
   且**没有任何 `forbidden`/`tempting_fabrications` 的硬值**，才算通过；再套官方的成对单元（twin 两题都要过）与
   `severe ×2`、D/L 分桶，得到 A 的代理。它会在 **unit 级别**给出通过率，比现在的 `fact_cov` 更接近 A，
   而且可以直接用来 A/B 不同提示词版本。落点：`tools/offline_eval.py` 里加一个 `pass_proxy` 指标（约 40 行）。
2. **长榜还差 12.6pp 的"池→最终"损耗**（62.0 → 49.4）。可试：同会话合并（一封信命中多处时合并成一条，省时间戳）、
   或把 picks 的排序从"分数序"改成"分数 + 相邻奖励"（让同一次对话的轮次成组出现，读起来像一段而不是碎片）。
   每次改完看 `reach` 与 `fact_cov`，两个都涨才留。
3. **语义向量这条路（要密钥，只能在官方运行里验）。** `MEMBUS_EMBED_MODE=gateway` 默认只在自然榜开（那里几乎不占成本项：
   C_ref=11.48，加 1.21 仍在地板内）；`MEMBUS_EMBED_QUIZ=1` 会把两个问答榜也开（M01 +¥0.37、M02 +¥1.35，短榜成本项 −1.7）。
   代码路径已用桩网关跑通，但**收益无法在无密钥环境量化**。这是"要不要花 1.7 分成本项去换语义召回"的判断题。
4. **官方 dev 试跑（用户已同意"等训练到上限再做一次"）。** 每队一次、押金 ¥50、封顶 ¥50。
   我们三榜系统侧 ≈¥4.1，加答题判分约 ¥23。跑完就能：拿到真 A 校准全部推算、定死第 3 条的开关。

---

## 8. 当前默认配置（`membus/config.py`，全部可用环境变量覆盖）

| 项 | 值 | 为什么 |
|---|---|---|
| `embed_mode` / `embed_quiz` | `gateway` / `False` | 自然榜用网关向量（成本可忽略），问答榜只走本地 |
| `use_vector` | `False` | 本地哈希向量实测有害 |
| `pool` | `120` | 答案轮常排 40–400 名 |
| `compact_picks` / `pick_user_chars` / `pick_assist_chars` | `True` / `70` / `0` | 一行一条记录，事实在前半句 |
| `natural_pick_user_chars` / `_assist_chars` | `110` / `40` | 自然榜要一点上下文 |
| `budget_min` / `budget_factor` / `budget_max` | `1150` / `12.0` / `5000` | 预算 = clamp(factor × 平均轮长) |
| `natural_floor` | `3300` | 自然榜 C_ref 大；实测 3082 字符时 X 已饱和 |
| `picks_quiz` / `picks_natural` | `26` / `10` | 真正生效的上限是字符预算 |
| `due_back_days` / `due_fwd_days` | `1` / `1` | ±2 会把 `no_due_control` 提前两天当"明天到期" |
| `due_min_score` | `2.0` | 低于这个不是承诺，是闲聊 |
| `q_entity_df` / `ent_recent` | `6` / `12` | 问题侧实体阈值（放宽到 30 实测变差） |
| `rerank_mode` | `full` | `bm25`/`fused` 是消融开关 |

成本余量提醒：自然榜 2.69 vs 地板 2.87（**余量约 6%**，地板 = C_ref 11.481 ÷ 4），短榜 0.317 vs 地板 0.280（还有 0.53 分可赚，但需要 ≤1043 字符，
现在 1181 已经是"契约头 + 到期块 + 最近窗口"的硬底）。长榜/自然榜**已经在地板上**，再省不加分。

---

## 9. 坑（这一轮实际踩过的，别重踩）

1. **PowerShell 不支持 heredoc**（`python - <<EOF` 会报"缺少文件规范"）→ 把脚本写成 `.py` 文件再跑。
2. **`[IO.File]::ReadAllText` 用的是进程 CWD，不是 PowerShell 的 `cd`** → 一律用绝对路径。
3. **`Set-Content -Encoding UTF8`（PowerShell 5.1）会写 BOM** → 用 `[Text.UTF8Encoding]::new($false)` 写，或者事后剥 BOM。
   仓里现在 0 个 BOM，别弄脏。
4. **`Start-Process` 传带空格的路径必须自己加引号**（`'"' + $p + '"'`），否则桩网关静默起不来。
5. **官方 harness 的 `ROOT` 是 `benchmark-2.2/harness/`**，所以 `runs/` 在 `harness\runs\bench22\`；
   而自然榜的 `summarize` 读的是 `harness\runs\bench22\natural\spend-ledger.jsonl` —— 桩网关要显式 `--ledger` 指对，
   并且跑完 `summarize` 前把账本复制一份到 `natural\` 下。
6. **官方仓的 3 个文件是 CRLF**（`histories/M01.meta.json`、`M02.meta.json`、`sealed-commitment.json`），
   `.gitattributes` 的 `* text=auto eol=lf` 检出后会改行尾 → B7 sha 必红。`tools/restore_eol.py` 只在**字节层面**
   还原这三个文件的行尾，`--check` 可以先看不动手。
7. **默认 python 没 numpy**（见 §1），别用 `python` 直接跑。
8. **控制台是 GBK**：中文输出会花屏或抛 `UnicodeEncodeError`。把结果写进文件再用读文件的方式看，别在控制台里 `print` 大段中文。

---

## 10. 交接规矩（给下一个人）

* 每次改完：跑 §6 的 ①②③，把 **M01/M02/自然榜三行数字**记进 `docs/RESULTS.md`（连同"这次改了什么"），
  然后 `git commit` + `git tag`（版本号递增）。**没有数字的改动一律不算完成。**
* **任何"我觉得更好"的改动，先看它有没有让 `reach` 和 `fact_cov` 同时变好**；只涨一个的要写清为什么还是留。
* 仓里不许出现任何 M01/M02 的人名/事实/题号（`docs/AUDIT.md` 有 grep 命令）。
* 别人（用户）手里还有一次官方 dev 试跑额度，且明确说过"等训练到上限再做"——**不要自己先去花**。
