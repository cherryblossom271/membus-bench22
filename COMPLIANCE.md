# 赛制合规审计（逐条，附实测证据）

冻结版本：`bench22-final-r1`　｜　审计时间：2026-11-14　｜　审计方式：源码扫描 + 干净目录实跑（见 RUN.md §5）

| # | 检查项 | 结论 | 证据 |
|---|---|---|---|
| 1 | 所有模型调用是否走官方入口 | **系统侧 0 次调用** | `membus/*.py` 里唯一的网络代码是 `system.py` 的 `_embed_http()`（两处 `urllib.request`），只被 `semantic_recall` / `embed_mode` 触发；最终配置 `MEMBUS_EMBED_MODE=local` + `semantic_recall=0` → 该函数永不执行。没有其它 `http/https/urlopen/requests` 调用点 |
| 2 | 是否使用未申报模型 | **无** | `MODEL_DECLARATION.md`：chat/embedding/rerank/本地模型全为空；`deepseek-v4.1-flash` 只由评测程序调用 |
| 3 | 是否包含不允许的本地服务 | **无** | 不启动任何 HTTP 服务；无 `socketserver`/`http.server`/`flask`/`uvicorn` |
| 4 | 是否包含未申报 embedding / rerank | **无** | 无 `/embeddings`、`/rerank` 请求；`fuse.py` 的重排是纯 Python 特征打分 |
| 5 | 是否存在绕过网关的调用 | **无** | 除 `_embed_http` 外无任何 URL；该函数的目标地址来自 `semantic_url`，默认是**本机 ollama**（`127.0.0.1:11434`，且默认不启用）。**没有任何供应商直连地址** |
| 6 | 是否包含缓存作弊 | **无** | 代码里没有任何磁盘写入（`open(...,'w')` / `json.dump` 到文件 0 处；命中的 `json.dumps` 是 HTTP 请求体）。无持久化、无跨题状态 |
| 7 | 是否读取官方答案 / 评分 / 隐藏数据 | **无** | 扫描 `answer-key` / `review-only` / `items-dev` / `judgments` / `sealed` / `natural-probes` → **0 命中**。曾读取开发集答案的拟合工具 `tools/fit_rerank.py` **已移出本仓**（在归档包里） |
| 8 | 是否把开发集数据硬编码进程序 | **无** | 仓内唯一的数据表是 `calendar_cn.py` 的 2024–2031 农历月长表（公历/农历换算的通用数据，与人物无关）。没有题面、答案、事实台账 |
| 9 | 是否有固定题目特判 | **无** | 无题号分支；原注释里的示例事实组编号已改为中性文字（`sanitize_persona_text.py`，40 处替换，**仅注释**） |
| 10 | 是否有题目 ID 特判 | **无** | `retrieve(..., item_id=None)` 的 `item_id` 只用于日志/统计，不参与任何分支；扫描 `G\d{3}` / `NAT22` / `item_id ==` → 0 命中 |
| 11 | 是否有隐藏关键词特判 | **有中文通用词表，已申报** | `zh.py`（停用词、问句类型词、否定词）、`policy.py`（"该不该翻旧账"的动词/名词线索）、`lexical.py`（二元切分）。这些都是**通用语言处理**，不含人物名、不含题目词表；任何题目都走同一条代码路径 |
| 12 | 是否有训练数据泄漏 | **需申报，已申报** | `membus/weights-v1.json`（978 B，15 维全局权重）由**公开开发集**的 anchors 拟合，文件内自述 `trained_on` / `labels`。**不含逐题参数、不含人名**；拟合脚本不在本仓 |
| 13 | 是否超过时间 / 成本 / 上下文预算 | **未超** | 本地全量实测 C：M01 1.167、M02 2.421、自然 0.351 CNY（预算上限 ¥50）。记忆文本预算 `budget_min=3100`（题目侧自适应，M02 实测 6754 字符/题）。整轮全量耗时：M01 ≈ 9 min、M02 ≈ 9 min、自然 ≈ 6 min（4 workers） |
| 14 | 是否符合随机性 / 重复运行 / 结果记录要求 | **符合** | 代码无 RNG（`random` / `shuffle` / `seed` 只在注释里作为"随机对照"出现）；同一输入恒定输出；`mark()`/`rewind()` 全量快照与回退，单测覆盖"回退后零残留"；评测程序负责温度 0 与记录 |
| 15 | 是否符合官方压缩包结构要求 | **待官方确认** | 官方资料只规定"开源仓库 + 固定 commit/tag + 在 issue 里报 commit/tag/许可证/模型清单"，**没有规定压缩包结构、入口符号名或目录布局**。本仓因此同时提供两种挂载方式（CLI 包装器 + `entry.create_system`），见 RUN.md §1 |

## 额外三条自查（超出清单，但我们在意）

1. **人物专用数据**：按人名与榜单名逐个扫描 `membus/*.py`（模式见 `checksums/SHARE_SCAN.txt`）→ **0 命中**（本轮做过 40 处注释替换）。
   报名表单第 4 项因此可以如实勾选。
2. **泄漏哨兵**：历史实测 0/24（`runs/.../sentinel-enforced.json`），尾巴污染 0；`retrieve` 里显式断言 `len(self.turns) == cutoff_turn`。
3. **只读约束**：`retrieve()` 不写任何状态（评测程序可能对同一截止点重复调用）。

## 已知风险（不隐瞒）

| 风险 | 说明 | 处置 |
|---|---|---|
| 注释里仍有开发集测量数字（如 `11.08%`、`9.58x`） | 是"为什么这么设"的依据，不含题面/答案 | 保留，可读性优先 |
| `weights-v1.json` 来自开发集标签 | 属"用公开开发集调参"，规则未禁止，但需在 issue 里申报 | 已在 `MODEL_DECLARATION.md` / 本文件 §12 写明 |
| `budget_min=3100` 是按开发集最优选的 | 同属开发集调参 | 同上 |
