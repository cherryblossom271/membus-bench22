> **r1 历史交接材料（2026-11-14）。** 本次提交使用 `bench22-final-r2` 与 `VERSION.json` 的 `final_config_env`。主办方在 2026-12-02 取消了押金和官方开发集试跑，当前申报以官方 RULES.md 为准。

# 提交指南（SUBMIT-GUIDE）· benchmark 2.2 / `membus-bench22`

> 面向操作者。每一步都注明**官方依据**或标「待官方确认」。
> 官方资料：`benchmark-2.2/{README.md,RULES.md,SCORING.md}`、`harness/README.md`、
> `.github/ISSUE_TEMPLATE/challenge-entry.yml`。本文件不发明任何 URL / 字段 / 命令。

---

## 1. 参赛前要准备什么

| # | 准备项 | 依据 |
|---|---|---|
| 1 | **公开可访问的 Git 仓库**（把本仓推上去） | RULES §防作弊「开源参赛，固定 commit」 |
| 2 | 宽松许可证（MIT / Apache-2.0 / BSD） | RULES §奖品 4；issue `license` |
| 3 | 冻结的 **commit / tag** | RULES §冻结 |
| 4 | **模型清单**（写模型名即可） | issue `models` |
| 5 | GitHub 账号（联系方式） | issue `contact` |
| 6 | 每次运行费用上限 ¥50，主办方承担测试费用 | RULES §费用 |

## 2. 在哪注册 / 申报

**唯一入口**：官方 issue 模板 `challenge-entry.yml`
（链接写在官方 `README.md` 第 5 行：`.../issues/new?template=challenge-entry.yml`）。
**待官方确认**：是否还有其它登记渠道。

## 3. 要提交什么

官方**不要求压缩包**，要求的是「issue + 固定 commit/tag」：

| 字段 | 填什么 |
|---|---|
| `kind` | `提交冻结版本（2026-12-03 00:00 之前）`；调试期可先选「申请一次开发集试跑」 |
| `name` | `membus-bench22` |
| `repo` | 你的公开仓库 URL |
| `license` | `MIT` |
| `commit` | `bench22-final-r1`（r1 历史记录） |
| `models` | 见 §4 |
| `contact` | 你的 GitHub 账号 |
| `confirm` ×4 | 全勾（第 4 项由 `COMPLIANCE.md` 验证） |

## 4. 怎么声明模型

```
系统侧：无模型调用（零调用架构）
评测方提供：deepseek-v4.1-flash（答题 + 判分，由 harness 调用，非本系统调用）
向量模型：无
重排模型：无
本地模型：无
```

## 5. 怎么设环境变量

评测方运行时会注入 `OPENAI_BASE_URL`（指向计量网关）与 `BENCH22_EVAL_TOKEN`（只给评测程序）。
**你不需要、也不能提供任何供应商密钥**（RULES §1）。

系统侧只需两个开关（其余保持代码默认 0）：

```bash
export MEMBUS_TEMPORAL_STATE_V2=1
export MEMBUS_BUDGET_MIN=3100
export MEMBUS_EMBED_MODE=local      # 关掉向量通道 → 系统侧零调用
```
> `MEMBUS_*` 是本系统自己的前缀，官方不认识、也不需要认识；不设也能跑（默认值即最终配置的其余部分）。

## 6. 本地预检（开 issue 之前）

```bash
git clone https://github.com/Ornn8/chat-memory-benchmark.git
git clone <你的仓库> membus-bench22 && git -C membus-bench22 checkout bench22-final-r1

cd membus-bench22 && python -m unittest discover -s tests -q     # 期望 Ran 20 tests OK

cd ../chat-memory-benchmark/benchmark-2.2
python dataset/read_exam_v22.py --verify-all                     # 官方离线校验
export PYTHONPATH=../..:/abs/path/to/membus-bench22
python -m membus.runner --help | grep membus-bench22              # 期望能看到该选项

# 三榜（需要网关；本地可用转发 shim，见归档包 cleanroom-evidence/shim_gateway.py）
python -m membus.runner --release dataset --system membus-bench22 --split dev --run t1 --persona M01 --workers 4
python -m membus.runner --release dataset --system membus-bench22 --split dev --run t2 --persona M02 --workers 4
python -m membus.natural_cli run       --release dataset --natural dataset/natural --system membus-bench22 --split dev --run t3 --workers 3
python -m membus.natural_cli judge     --release dataset --natural dataset/natural --system membus-bench22 --split dev --run t3 --workers 3
python -m membus.natural_cli summarize --release dataset --natural dataset/natural --system membus-bench22 --split dev --run t3
```

**预检通过判据**：单测 20 OK；`--help` 出现 `membus-bench22`；三榜都有 `summary.json`；`leak flags: []`；`cost_cny.system_calls == 0`。

## 7. 怎么上传 / 提交

```bash
git push -u origin main
git push origin bench22-final-r1
git ls-remote --tags origin | grep bench22-final-r1        # 远端 tag 必须指向 BUILD.json 的 commit
```
然后在 §2 的 issue 表单里按 §3 填写。**不要**贴密钥、邮箱、手机号（模板写明这是公开表单）。

## 8. 怎么看运行结果

封存跑 2026-12-03 至 12-09，目标 12-12 公布；成绩在官方 `results/` 与 issue 回复里；
账单分三项：**你的系统 / 答题 / 判分**；每个分数带 95% 区间（按事实组聚类的 bootstrap）。
**待官方确认**：issue 内是否逐条回复成绩与账单。

## 9. 怎么保存提交编号

issue 地址形如 `.../issues/<编号>`。把「编号 + commit + tag + 模型清单 + 时间」写进仓库 `SUBMISSION.md`。
（官方未要求，但这是唯一能把提交与冻结版本对上的凭据。）

## 10. 失败 / 超时怎么办

| 情况 | 官方规定 | 你该做什么 |
|---|---|---|
| 费用到 ¥50 | 网关强制停止，**无成绩**，押金不退不补 | 跑前用价目表估算（本系统三榜 C 合计约 3.94 CNY；账单另加答题+判分） |
| 系统自己报错 | **不重跑** | 冻结前把本地预检做干净 |
| 评测方机器/网关/上游出问题 | 只有这种情况才重跑 | 等官方通知 |
| 泄漏哨兵触发 | 作废并公开标注 | 本系统实测 0；改过 `retrieve` 必须重跑哨兵 |

## 11. 哪些操作不可重复

- **冻结时刻（2026-12-03 00:00）之后不接受任何改动**（含重打 tag、更新分支）；
- **封存跑只跑一次**，不可重跑刷分；
- 调试期**开发集试跑每队仅一次**；
- 押金**不能**事先加钱提高上限。

## 12. 哪些文件必须留档

`checksums/SHA256SUMS.txt`、`checksums/BUILD.json`（commit/tag/构建时间/入口/环境）、`VERSION.json`、
`COMPLIANCE.md`、`MODEL_DECLARATION.md`、本文件、issue 编号、远端 tag。

## 13. 提交后怎么确认版本没搞错

```bash
git ls-remote --tags origin | grep bench22-final-r1
git rev-parse bench22-final-r1^{}      # 与 checksums/BUILD.json 的 git_commit 对比

cd <解压目录> && python - <<'PY'
import hashlib, pathlib
bad = 0
for line in open('checksums/SHA256SUMS.txt', encoding='utf-8'):
    h, rel = line.strip().split('  ', 1)
    p = pathlib.Path(rel)
    if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != h:
        print('MISMATCH', rel); bad += 1
print('mismatches:', bad)
PY
```

---

## 附：待官方确认汇总

1. 除 GitHub issue 外的其它报名/登记渠道。
2. 是否需要额外提交 zip / 镜像 / 依赖锁文件。
3. 本地模型的申报细则（本系统不用本地模型）。
4. 评测方是否清理未申报的环境变量。
5. 成绩与账单是否在 issue 内逐条回复。
6. 冻结后 tag 能否移动（我们按不可变处理）。
