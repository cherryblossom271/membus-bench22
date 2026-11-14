# 交接 · 中文陪伴记忆 Benchmark 2.2 参赛仓 `membus-bench22`

> ## ⚠️ 2026-11-11 23:30：阶段 1 已实测，本文件的推算全部作废
>
> 先用官方 scoring + 官方 judge prompt 跑了 120 题：**A = 27.50**（D 34.62 / L 20.39，区间 17.02–38.41）。
> 对照 bm25 45.0、qwen-base 51.2 → **现在明显低于基线**。
> 本文件 §3、§7 里所有"A/S 推算"以及"预算该压到成本地板附近"的结论请**不要再用**。
> **最新、完整、可接手的交接在这里：**
> `D:\harness deepseek\_bench22_contest\交接-阶段1实测-20261111.md`
> （含缺陷清单 D1–D6、逐题型真值表、复跑命令、坑、决策树）。本文件只保留"现场与工具"部分仍然有效。

> 写给**下一个接手的人**（新会话，没有任何上文）。读完这一份就能判断局面、复验、继续。
> 最后更新：**v0.10.0 工作区（未提交，见 §5）**。
> 三行版：① 东西在 `D:\harness deepseek\_bench22_contest\`；② 离线推算综合 **S ≈ 53~59**
> （两个校准模型并排，qwen-base 封存 48.7）；③ **A 仍然没有真测过** —— 这台机器没有密钥，
> 官方 dev 跑发不出一次答题/判分调用。**下一步第一件事就是申请那一次 dev 试跑。**

---

## 1. 目录与环境（照抄，别重新摸）

```
D:\harness deepseek\_bench22_contest\
├─ chat-memory-benchmark\            官方评测仓（干净 clone，唯一改动是 restore_eol.py 还原了 3 个文件的 CRLF）
│  └─ benchmark-2.2\
│     ├─ dataset\                    809 道 dev 题 + 两本历史 + 自然榜 95 探针
│     ├─ harness\bench22\            官方评测程序（未改一行）
│     └─ harness\runs\bench22\       官方 runner 的输出（contexts/answers/judgments/summary）
├─ membus-bench22\                   我们的参赛仓（MIT，git 仓）
│  ├─ membus\                        引擎（system/fuse/render/policy/temporal/entities/lexical/zh/calendar_cn/config/vector）
│  ├─ tools\                         评测与拟合工具（见 §6）
│  ├─ tests\test_membus.py           20 条离线单测
│  └─ docs\{DESIGN,RESULTS,AUDIT,HANDOVER}.md
└─ _bench22_out*\ _proxy*\ _scratch\ 实测输出与调试脚本（不进仓，可删）
```

**Python**：本机默认 `python`（3.12.10）**没有 numpy**。用这个：

```
C:\Users\31009\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe    # 3.12.14 + numpy 2.3.5
```

**密钥**：没有。`DASHSCOPE_API_KEY` / DeepSeek key 文件都不存在，所以 `bench22.gateway` 起不来、
官方 runner 的答题/判分调用会失败。**协议验证用我们的本地桩网关**（见 §6 ⑤）。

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

| 榜 | reach | ureach（成对全中） | A_px | 字符/题 | C（元/整榜） | 成本项 | S（推算） |
|---|---|---|---|---|---|---|---|
| 短对话 M01 | **59.1%** | 74.7% | 18.0 | 3261 | 0.875 | +1.07 | 55.3（F）/ 63.7（R） |
| 长对话 M02 | 48.8% | 61.9% | 19.5 | 6751 | 1.811 | +4.18 | 37.9（F）/ 39.3（R） |
| 自然用记忆（95 探针） | X **62.5%** · X4 **84.6%** | — | — | 2533 | 2.42 | +6.00（满） | 61（55~66） |
| **加权 0.25/0.25/0.5** | | | | | 系统侧 ≈¥5.1 | | **≈53 ~ 59** |

对照（同一次离线跑）：bm25-recent6 M01 reach 42.4 / A_px 14.5 / 1504 字符；M02 48.3 / 20.2 / 6791；
自然榜 X 22.9% / X4 0.0%。公开成绩：qwen-base dev 41.8 / 封存 **48.7**；bm25 dev 44.5 / 封存 46.9。

### 3.2 这个数里哪些是硬的

* **C 与成本项：精确**（官方价目表 + 字符数）。
* **reach / ureach / A_px / X 类：实测**（口径见 `docs/RESULTS.md` 顶部）。
* **A：全是推算**，两个校准模型并排（模型 R 用 reach，模型 F 用 A_px）。
* **`A_px` 在 `due_day / date_key / aggregate / condition_*` 四个家族上恒为 0**（bm25 也一样，
  而 bm25 的官方 A 是 45.0）—— 它是**同榜 A/B 的尺**，不是分数。

---

## 4. 已经做完的事（决策 + 被否掉的实验，省你重试）

引擎结构见 `docs/DESIGN.md`。这一版（v0.10）的关键结论都是**实测**出来的：

1. **"压到成本地板附近"是错的取舍。** v0.9.2 用 `A ≈ 42.7 + 0.055·reach` 推出"少给记忆更划算"，
   那条线来自 full-context（退化样本）。改用三个健康基线（无历史/recent6/bm25）标定，`A ≈ 1.06·reach`
   —— 加料在成本项上是净赚。所以预算从 1150/4052 提到 **3400/6751**。
2. **重排器不该手调。** `tools/fit_rerank.py` 在 dev 上按 `case_id` 分组 5 折拟合线性权重，
   前 30 名命中率 M01 37.4 → **48.9%**、M02 23.5 → **32.1%**（out-of-fold）。权重落在
   `membus/weights-v1.json`（纯特征权重，无任何人物数据），`Config.rerank_weights` 指过去。
3. **渲染要按"历史是短消息还是长信"分级**（`render_mode="auto"`）：短消息留"带数值的句子"，
   长信留整封。同一份预算下 A_px 从 10.5/12.8 涨到 **18.0/19.5**。
4. **候选池要按轮去重**（`chunk_per_turn=2`）：一封长信原来贡献 6 个子块，把 120 的池子挤成 20 个真实轮次。
5. **到期锚点渲染要省字符**：锚点轮 380 字 + 同段邻轮各 110 字（原来每轮 430 字 × 3）。
   自然榜 X4 76.9 → **84.6%**，同字符下还能多放 picks。

被否掉、**不要重试**的实验：见 `docs/RESULTS.md §1.2`（整信渲染配小预算、压缩记录配大预算、
长信切 300 字、自然榜 picks 14、到期门槛放宽、本地 hashed 向量）。

---

## 5. 版本与回滚

```
v0.9.2  4bdd28d  记录密度轮（压缩记录 + 预算压到成本地板）  ← 上一个 tag
        80baff2  之后只有一个 docs 提交（自然榜地板口径修正），代码未变
v0.10.0 (未提交) 渲染分级 + 拟合重排 + 池去重 + 预算上移 + 承诺锚点   ← 当前工作区
```

**这一版还没提交**（本项目规矩：没有 YG 明确要求就不 commit）。要提交：

```
git -C "D:\harness deepseek\_bench22_contest\membus-bench22" add -A
git -C "D:\harness deepseek\_bench22_contest\membus-bench22" commit -m "v0.10.0: graded rendering, fitted reranker, pool diversity, promise anchors"
git -C "D:\harness deepseek\_bench22_contest\membus-bench22" tag v0.10.0
```

回滚：`git checkout v0.9.2`（或把 `MEMBUS_RERANK_WEIGHTS=` 置空回到手调权重）。
所有配置都能用环境变量临时覆盖，**不用改代码**：`MEMBUS_<大写下划线名>`，例如 `MEMBUS_BUDGET_MIN=2000`。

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

# ③ 两榜 A/B 代理（零调用，M01 约 20s、M02 约 70s）
cd $base
& $PY tools\ab_proxy.py --release "$B\dataset" --systems membus-bench22,bm25-recent6 --persona both --out ..\_proxy
#    期望：M01 reach 59.1 A_px 18.0 chars 3261 / M02 48.8 19.5 6751 / bm25 14.5 与 20.2

# ④ 自然榜代理（零调用，约 100s）
& $PY tools\ab_natural.py --release "$B\dataset" --systems membus-bench22 --out ..\_nat
#    期望：X 62.5 X4 84.6 Y 100（零泄漏）chars 2533

# ⑤ 协议 / 泄漏 / 尾巴污染（起本地桩网关；它没有模型质量，只验协议与成本口径）
& $PY tools\stub_gateway.py --port 18877 --ledger "$B\harness\runs\bench22\spend-ledger.jsonl"   # 另一个窗口
$env:PYTHONPATH = $base + ';' + $B + '\harness'; $env:MEMBUS_EMBED_MODE='local'
& $PY -m membus.runner --release "$B\dataset" --system membus-bench22 --split dev --run chk --sentinel --sentinel-n 12 --gateway "http://127.0.0.1:18877/v1"
& $PY -m membus.natural_cli run     --release "$B\dataset" --natural "$B\dataset\natural" --system membus-bench22 --split dev --run chkN --sample 12 --gateway "http://127.0.0.1:18877/v1"
& $PY -m membus.natural_cli judge   --release "$B\dataset" --natural "$B\dataset\natural" --system membus-bench22 --split dev --run chkN --sample 12 --gateway "http://127.0.0.1:18877/v1"
Copy-Item "$B\harness\runs\bench22\spend-ledger.jsonl" "$B\harness\runs\bench22\natural\spend-ledger.jsonl" -Force
& $PY -m membus.natural_cli summarize --release "$B\dataset" --natural "$B\dataset\natural" --system membus-bench22 --split dev --run chkN --sample 12
#    期望：sentinel 0/24；summarize 的 leaks 0 contam 0
```

---

## 7. 下一步（按"可测量性"排序）

1. **官方 dev 试跑**（每队一次、押金 ¥50、封顶 ¥50）。**这是唯一能把 A 定死的动作**，也是 §3 里
   所有"推算"变"实测"的唯一路径。跑之前先看 §8 的余量提醒：M01 成本 0.875（地板 0.280）、
   M02 1.811（地板 1.189）、自然榜 2.42（地板 2.87）。三榜系统侧 ¥5.1，加答题判分 ≈ ¥24 < ¥50。
2. **长对话榜还平在 bm25**（25% 权重）。两个可测方向：同会话合并渲染；或 `MEMBUS_EMBED_QUIZ=1`
   打开网关语义通道（M02 +¥1.35 ⇒ 成本项 −2.4，召回涨多少只能真跑测）。
3. **自然榜 X8（她自己答应过的事）33% → ？** 承诺锚点已入库（M01 26 条 / M02 112 条），
   但 6 个探针里 4 个"命中了同一话题的另一轮"：需要在锚点命中后按实体把同一段的其它轮拉进来。
4. **`used_when_reached`**（进了之后用上）—— A_nat 从 60 到 70 的唯一入口；只能真跑验。

---

## 8. 当前默认配置（`membus/config.py`，全部可用环境变量覆盖）

| 项 | 值 | 为什么 |
|---|---|---|
| `rerank_weights` | `weights-v1.json` | dev 拟合（分组 5 折 out-of-fold 涨 8–11pp） |
| `render_mode` / `auto_whole_chars` | `auto` / `220` | 平均轮长 ≥220 字 ⇒ 长信历史 ⇒ 渲染整封 |
| `budget_min` / `budget_factor` / `budget_max` | `3400` / `22.0` / `7000` | 实测 A_px 到 ~3000 字符仍在涨 |
| `natural_floor` / `natural_cap` | `3300` / `3400` | 自然榜 C_ref 大，但不能越过 `C_ref/4` |
| `pool` / `chunk_per_turn` | `120` / `2` | 答案轮常在 40–400 名；一封长信只许占 2 个候选 |
| `picks_quiz` / `picks_natural` | `26` / `10` | 真正生效的上限是字符预算；自然榜 14 实测变差 |
| `fact_user_chars` / `fact_assist_chars` | `200` / `50` | 短消息历史：留带数值的句子 |
| `recent_quiz` / `recent_natural` | `8` / `6` | 长信历史里最近窗口会被 0.46×预算自动裁到 3–4 条 |
| `due_back_days` / `due_fwd_days` | `0` / `1` | 到期日就是今天；`−1` 会把"昨天的事"当提醒 |
| `due_quiz_min_score` / `due_min_score` | `0.9` / `2.0` | 测验榜考"该不该提醒"，自然榜考"别乱提醒" |
| `due_natural_max` / `due_quiz_max` | `3` / `2` | 每个到期块 380 字 + 邻轮 110 字 |
| `gate_min_score` / `gate_entity_hit` | `4.5` / `0.34` | 召回侧权重是克制侧 ~5 倍，闸门偏松 |
| `embed_mode` / `embed_quiz` | `gateway` / `False` | 自然榜用网关向量（成本在地板内），问答榜只走本地 |
| `use_vector` | `False` | 本地哈希向量实测有害 |

**成本余量提醒**：自然榜 2.42 vs 地板 2.87（余量 15%）；短榜 0.875 vs 地板 0.280（**还有 3.4 分可赚，
但需要 ≤1043 字符 —— 那就是"回到 v0.9.2"，代价是 reach 掉 20pp**）；长榜 1.811 vs 1.189。

---

## 9. 坑（这一轮实际踩过的，别重踩）

1. **PowerShell 不支持 heredoc**（`python - <<EOF` 报"缺少文件规范"）→ 把脚本写成 `.py` 文件再跑。
2. **`Start-Process` 在这台机器上会炸**：`已添加项。字典中的关键字:"NO_PROXY"` → 用
   `run_in_background` 或另开窗口起桩网关，别用 `Start-Process`。
3. **手写 JSON 变体文件极易写错**（一个多余 `"` 就整份作废）→ 用 py 脚本 `json.dump` 生成
   （`_scratch/mkvariants.py` 就是这么来的）。
4. **`[IO.File]::ReadAllText` 用进程 CWD，不是 PS 的 `cd`** → 一律用绝对路径。
5. **PS 5.1 没有 `utf8NoBOM`**（`Out-File -Encoding utf8NoBOM` 报参数校验失败）→ 用
   `[Text.UTF8Encoding]::new($false)`，或者用编辑器/工具直接写 UTF-8。仓里现在 0 个 BOM。
6. **控制台是 GBK**：中文 `print` 会花屏或抛 `UnicodeEncodeError`。**写进文件再用读文件的方式看**。
7. **`bench22.release.load_histories()` 返回的是英文字段**（`turn/time/user/assistant/day/session`），
   不是历史文件里的中文键。写诊断脚本时用 `t["time"]`，`t["逻辑时间"]` 会 KeyError。
8. **官方 harness 的 `ROOT` 是 `benchmark-2.2/harness/`**，所以 `runs/` 在 `harness\runs\bench22\`；
   自然榜 `summarize` 读 `harness\runs\bench22\natural\spend-ledger.jsonl`，桩网关要 `--ledger` 指对，
   跑完 `summarize` 前把账本复制一份到 `natural\` 下。
9. **官方仓 3 个文件是 CRLF**（`histories/M01.meta.json`、`M02.meta.json`、`sealed-commitment.json`），
   `.gitattributes` 的 `* text=auto eol=lf` 检出后会改行尾 → B7 sha 必红。`tools/restore_eol.py` 只改
   **字节层面**的行尾，`--check` 可以先看不动手。
10. **默认 python 没 numpy**（见 §1），别用 `python` 直接跑。
11. **`A_px` 的旧版本（v0.9 的 `fact_cov`）是坏的**：它拿 `#nu-八斤半-斤` 这种规范记号去原文里做子串匹配，
    永远不命中。现在的 `ab_proxy.py` 是两边都 tokenize 后比集合。**新旧数字不能横比。**

---

## 10. 交接规矩（给下一个人）

* 每次改完：跑 §6 的 ①②③④，把 **M01/M02/自然榜三行数字**记进 `docs/RESULTS.md`（连同"这次改了什么"）。
* **任何"我觉得更好"的改动，先看 `A_px` 与 `reach` 有没有同时变好**；只涨一个的要写清为什么还是留。
* 仓里不许出现任何 M01/M02 的人名/事实/题号（`docs/AUDIT.md` 有 grep 命令）。
* 别人（用户）手里还有一次官方 dev 试跑额度 —— **不要自己先去花**。
* 本项目规矩：**没有 YG 明确要求就不要 commit / tag**。改完把待提交状态写在这里（见 §5）。
