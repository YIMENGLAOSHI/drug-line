# drug-line

> [!NOTE]
> **📌 仓库状态** · 🟢 活跃 · `Python` · 最近推送 2026-12-24 · 提交历史见 [commits](https://github.com/YIMENGLAOSHI/drug-line/commits/main) · **药品线**
> 🏠 [账户主页](https://github.com/YIMENGLAOSHI) ｜ 🗂 [全目录 garden-index](https://github.com/YIMENGLAOSHI/garden-index) ｜ 📜 [运营登记 garden-registry](https://github.com/YIMENGLAOSHI/garden-registry)

[![CI](https://github.com/YIMENGLAOSHI/drug-line/actions/workflows/ci.yml/badge.svg)](https://github.com/YIMENGLAOSHI/drug-line/actions/workflows/ci.yml)

药品线的第一块可执行骨架：**预注册 → 数据快照 → 零模型/朴素基线 → 证据分级**。

本仓库只做「可复算的基线」，不产出药物发现结论，不提供临床用药建议。

## 方法论

1. **预注册**：假设、数据集与版本、划分规则、指标、停止条件、排除项，全部在产生任何结果之前写进 `prereg/`，并先提交。结果与预注册不一致时，不许改预注册去迁就结果，只能新开编号。
2. **数据快照**：数据集通过钉版的 PyTDC 抓取，落成 CSV + SHA256 + 上游来源/许可/校验和，写进 `data/snapshots/`。快照一经提交只允许「重抓 + 比对校验和」，不允许手改表体。
3. **零模型 / 朴素基线**：先算零模型（训练集均值、中位数），再算一个朴素模型（Morgan 指纹 + 随机森林）。后续任何更复杂的模型都必须先超过这里的数字。划分用 TDC 标准 scaffold split，种子固定。
4. **证据分级**：本仓暂用下表（后续与 `evidence-schema` 对齐）：

   | 级别 | 含义 | 本仓现状 |
   | --- | --- | --- |
   | L0 预注册 | 假设/规则在结果前固定 | 已具备（`prereg/0001-admet-baseline.md`） |
   | L1 可复算 | 钉版环境 + 校验和 + 固定种子，重跑一致 | 由 CI 与测试保证 |
   | L2 零模型对照 | 朴素模型相对零模型达到预注册判据 | 由 `reports/admet_baseline_metrics.md` 给出 |
   | L3 外部验证 | 独立数据集/独立来源复现 | 未做 |
   | L4 实验事实 | 湿实验测定 | 未做 |

   **计算预测 ≠ 实验事实**：本仓库的一切数字都是计算结果。

## 目录

```
prereg/0001-admet-baseline.md   预注册（结果前提交）
src/canonicalize.py             SMILES/CSV -> canonical SMILES + InChIKey + 分子式 + 分子量
src/tdc_snapshot.py             快照抓取 / 校验 / scaffold split + 零模型与朴素基线
eval/                           评测层：benchmark card 构建 / 校验 / 泄漏与校准审计
eval/schemas/                   卡片 schema（零依赖 JSON Schema 子集）
compliance/                     GxP 投影：哈希链、策略声明、卡片、回执、恢复核对
src/audit_chain.py              追加式哈希链（JSONL，只追加；无密钥不签名）
src/gxp_card.py                 GxP 数据完整性卡片投影与回执比对
claims/                         主张记录示例（*.claim.json）与预期 flags
tools/ria_check.py              RIA 主张审计：lint --receipt → verify-receipt → 断言
docs/RIA-CLAIM-AUDIT.md         11 条判据到 AI 药物主张的映射与边界
docs/GXP-DATA-INTEGRITY.md      哈希链、保留/访问控制声明与 30 项检查的证据来源
docs/BENCHMARK-CARDS.md         三张评测卡的汇总与逐卡明细（脚本生成）
docs/REPRODUCE.md              外部复算：零依赖重算 core_sha256 + 用钉住的 kit 重跑
env/requirements.txt            钉版依赖与逐条选版依据
env/requirements-dev.txt        测试与审计依赖（含 ria-lint==0.6.0）
env/requirements.lock.txt       验证环境的完整冻结版本（脚本生成）
data/snapshots/                 快照 CSV + meta JSON + manifest（脚本生成）
reports/                        指标表、运行记录、RIA 回执、评测卡、验证状态（脚本生成）
tests/                          pytest
.github/                        CI 与 Dependabot
```

### 生成物（禁止手写表体）

| 文件 | 生成方式 |
| --- | --- |
| `data/snapshots/*.csv`、`*.meta.json`、`manifest.json` | `python src/tdc_snapshot.py fetch` |
| `reports/admet_baseline_metrics.csv`、`.md` | `python src/tdc_snapshot.py baseline` |
| `reports/admet_baseline_run.json` | 同上 |
| `reports/benchmark_cards/*.card.json`、`manifest.json` | `python -m eval.card build` |
| `docs/BENCHMARK-CARDS.md` | 同上 |
| `compliance/chain.jsonl`（追加式，不重写） | `tdc_snapshot.py fetch` / `eval.card build` / `gxp_card.py build` / `audit_chain.py review` |
| `compliance/cards/*.json`、`manifest.json` | `python src/gxp_card.py build` |
| `compliance/restore_check.json` | `python src/gxp_card.py restore-check` |
| `compliance/receipts/*.receipt.json` | `python src/gxp_card.py receipt`（conformance-kit） |
| `conformance.lock.json` | `python tools/init_lock.py --entry gxp-data-integrity=compliance/cards/<slug>.json --receipt-pattern "{stem}.receipt.json"`（在 conformance-kit 检出下跑，哈希不由人手抄） |
| `reports/ria_receipts.json`、`reports/ria_audit.json` | `python tools/ria_check.py` |
| `reports/verification_status.json` | 每次 `pytest` 会话结束自动写出 |
| `env/requirements.lock.txt` | `uv pip freeze` |

手写文件：`claims/*.claim.json`（示例主张记录）、`claims/expected_flags.json`（期望判据）、`prereg/`、`docs/RIA-CLAIM-AUDIT.md`、`eval/` 下的代码与 schema。

## 快速开始

```bash
python -m pip install -r env/requirements.txt -r env/requirements-dev.txt   # Python 3.11

# 分子规范化（离线）
python src/canonicalize.py --smiles "CC(=O)Oc1ccccc1C(=O)O" --out out.csv
python src/canonicalize.py --csv in.csv --smiles-col smiles --out out.csv --passthrough

# 数据快照（fetch 需要联网；verify / baseline 离线）
python src/tdc_snapshot.py fetch    --out data/snapshots --cache .cache/tdc
python src/tdc_snapshot.py verify   --out data/snapshots
python src/tdc_snapshot.py baseline --out data/snapshots --reports reports

# 评测卡（离线）：build 生成卡片与文档，verify 校验 schema 并重算关键数字
python -m eval.card build
python -m eval.card verify

# RIA 主张审计（离线；ria-lint==0.6.0）
python tools/ria_check.py --claims claims --reports reports

# 哈希链与 GxP 投影（build/verify 离线；restore-check 与 receipt 需要网络/kit）
python src/audit_chain.py verify --chain compliance/chain.jsonl
python src/gxp_card.py build
python src/gxp_card.py verify
python src/gxp_card.py restore-check          # 从 GitHub 重新 clone 并核对快照 sha256
PYTHONPATH=<conformance-kit clone> python src/gxp_card.py receipt --check

# 测试（联网测试在无网络时自动 skip，并记 NOT_VERIFIED）
python -m pytest -q
python -m pytest -m "not network" -q          # 只跑离线部分
DRUG_LINE_OFFLINE=1 python -m pytest -q      # 强制离线
```

## 数据与许可

上游为 Harvard Dataverse 仓库 `doi:10.7910/DVN/21LKWG`，通过 PyTDC `0.4.17` 抓取。

| 数据集 | 任务 | TDC 页面声明许可 | Dataverse 仓库许可 |
| --- | --- | --- | --- |
| `Caco2_Wang` | 回归（Caco-2 渗透性） | Not Specified. CC BY 4.0 | CC0 1.0 |
| `Lipophilicity_AstraZeneca` | 回归（logD） | Not Specified. CC BY 4.0 | CC0 1.0 |
| `Solubility_AqSolDB` | 回归（logS） | CC BY 4.0 | CC0 1.0 |

- 「Not Specified」= 原始数据集作者未声明许可，TDC 以 CC BY 4.0 分发；这是许可上的不确定点，再分发前请自行确认。
- 每份快照的 `*.meta.json` 记录上游 URL、file id、MD5、许可、引用与抓取时间。
- 引用见各 `*.meta.json` 的 `references` 字段。

## RIA 主张审计层

用 [`ria-lint==0.6.0`](https://pypi.org/project/ria-lint/0.6.0/) 对结构化主张记录跑 11 条确定性判据，产出可复算回执。

- **只审声明一致性，不判科学真伪**：零缺陷只说明披露项齐全、口径自洽；被标记只说明「按现有披露不能升级」。
- 判据映射、什么算已声明 / 什么算缺陷、AI 药物场景与修复动作，见 [docs/RIA-CLAIM-AUDIT.md](docs/RIA-CLAIM-AUDIT.md)。
- `claims/` 下 3 条**示例记录**（厂商、产品、数值、DOI 均为虚构，字段 `example` / `example_note` 标注）：共折叠模型超过 AF3 的厂商自报、ADMET 基线改善、临床阶段/监管状态；三者合计覆盖全部 11 条判据。
- `tools/ria_check.py` 依次：断言 ria-lint 版本与镜像 sha256（`anchors_sha256=dbb97344…`、`criteria_sha256=18507085897c…`，61 节点 / 11 判据）→ `lint --receipt` → 再跑一次断言 `core_sha256` 确定性 → `verify-receipt` → 本进程内独立重算 core 哈希 → 断言每条记录的 flags 与 `claims/expected_flags.json` 一致。全部通过退出码 0。
- 产物：`reports/ria_receipts.json`、`reports/ria_audit.json`（脚本生成）。
- CI 在测试之后跑同一条命令。

## 评测层（benchmark card）

`eval/` 把「数据集 → 划分 → 基线 → 泄漏 → 校准 → OOD → 结论等级」固化成机器可读的卡片，字段尽量对齐 RIA 的 11 条判据。

- **卡片格式**：`eval/schemas/benchmark_card.schema.json`（零依赖 JSON Schema 子集，校验器在 `eval/card_schema.py`）。
  必含：任务、数据集与版本/哈希/许可、split 规则与种子、指标、零模型/朴素基线、被评模型与版本、
  结果来源（`reproduced` / `self_reported`）、泄漏筛查、校准、OOD 设置、结论等级、未验证项。
- **卡片同时是一份合法的 RIA 主张记录**：顶层 `id/product/source/recorded_on/release/evaluation/claims/
  model_transparency/regulatory/shadow_definition/metric_flip/withdrawal/anchors` 直接供 `ria-lint` 读取，
  `ria.expected_flags` 由 `python -m eval.card verify` 复核（当前为 `[]`）。
- **CLI**：`python -m eval.card build`（生成 3 张卡 + `docs/BENCHMARK-CARDS.md`）、`python -m eval.card verify`
  （schema 校验 + 重算关键数字 + 与已提交指标表交叉核对 + RIA 判据复核 + 不变量检查）。
- **本轮做了什么**：scaffold 重叠/泄漏审计（train↔test 骨架、精确 SMILES、canonical SMILES 重叠率）、
  随机 split 与 scaffold split 对照（同一模型、同一 seed）、残差与分箱校准、树间离散度与误差的相关性、
  Tanimoto 新颖子集（OOD 代理）。
- **算不出来的写 NOT_VERIFIED**：前瞻性 OOD、锚点联网核验、上游文献撤稿状态、第三方核查、不确定度区间校准。
- 边界：**不训练基础模型**（被评模型只是朴素基线）、**不把自报指标写成复现值**、不给临床建议。

三张卡的核心数字见 [docs/BENCHMARK-CARDS.md](docs/BENCHMARK-CARDS.md)。

## GxP 数据完整性投影（conformance-kit）

把快照、评测卡与审计记录投影成 `conformance-kit/data-integrity-card/1` 卡片，再用 `gxp-data-integrity` kit 跑 30 项机器检查 + 16 条人工条款。**当前三张卡一致：PASS=20 FAIL=1 NOT_VERIFIED=25**（16 人工 + 9 机器）。

- **追加式哈希链**：`compliance/chain.jsonl`，字段含时间、动作、输入/输出 sha256、`prev_hash`、`record_hash`；
  只追加不改写；`python src/audit_chain.py verify` 重算全部哈希与链。
- **系统验证声明**：`compliance/validation/VAL-2026-01.md`（v2 新增），覆盖 8 项验证动作（SHA-256 可复算、审计链完整性、CI 门禁、评测卡一致性、conformance-kit 可复算性、RIA 审计、访问控制实查、保留策略合规性）；SDLC 覆盖开发/测试 ✅、设计/部署/运维/退役 ⚠️。
- **签名**：只有环境变量 `DRUG_LINE_AUDIT_KEY` 提供真实密钥时才写 HMAC-SHA256；没有密钥就写
  `signature.status = NOT_VERIFIED`，卡片 `audit_trail.secure` 记 `false`，7 个签名相关检查项保持 NOT_VERIFIED。**不伪造签名**。这也是当前唯一 FAIL（`gxp.p11_audit_trail`）的原因。
  - 密钥配置：仓库 Settings → Secrets → Actions → `DRUG_LINE_AUDIT_KEY`（≥32 字节）。CI 有密钥时自动执行 `sign-all` 并 strict 复核；无密钥时保持 unsigned 状态。
  - 签名命令：`python src/audit_chain.py sign-all --chain compliance/chain.jsonl [--key-file /path/to/key]`（优先级：`--key-file` > 环境变量；临时文件用完即删）。
- **保留策略 / 访问控制**：`compliance/policies/retention.json`（声明保留至 2076-12-16，不删除）与
  `compliance/policies/access_control.json`（授权人员取自 GitHub API 实测；分支保护未能核实 → 标 NOT_VERIFIED）。
- **真实执行过的核对**：`compliance/restore_check.json`（从 GitHub 重新 clone 并重算快照 sha256）。
- 逐项状态以 `compliance/receipts/*.receipt.json` 为准；证据来源与仍缺证据的原因见
  [docs/GXP-DATA-INTEGRITY.md](docs/GXP-DATA-INTEGRITY.md)。
- **别人怎么自己验**：见 [docs/REPRODUCE.md](docs/REPRODUCE.md) —— 不装任何东西时，
  用 8 行标准库即可从已提交回执重算 `core_sha256`（三份的值列在表里）；
  要重跑检查，则把 conformance-kit 钉到 sha `c64241e`（= `v0.1.0`）再执行
  `python src/gxp_card.py receipt --check`，CI 用的就是这个 pin。
- 边界：只判「卡片声明与条款可机器检查子集的一致性」，不构成认证，不判断质量体系是否有效。

## 验证状态

| 项目 | 状态 | 证据 |
| --- | --- | --- |
| 依赖钉版安装（uv，Python 3.11.16） | 已验证 | `env/requirements.txt` 全部安装并跑通全部测试 |
| 依赖钉版解析（pip） | 已验证 | 独立 venv 中 `pip install --dry-run -r env/requirements.txt -r env/requirements-dev.txt` 解析成功，120 个包与 `env/requirements.lock.txt` 逐版本一致（ria-lint 需用官方源 `--index-url https://pypi.org/simple`，部分镜像源未同步） |
| canonicalize 已知值 / 确定性 | 已验证 | `tests/test_canonicalize.py`（阿司匹林、咖啡因、乙醇、对乙酰氨基酚、布洛芬；重复运行逐字节一致） |
| 三个数据集快照 | 已验证 | `data/snapshots/*.meta.json`：sha256、上游 md5、许可、引用、抓取时间 |
| 划分与 TDC 原生 `get_split(method="scaffold")` 一致 | 已验证 | `tests/test_tdc_snapshot.py::test_tdc_native_split_matches_snapshot_split`（联网） |
| 骨架无跨划分泄漏 | 已验证 | `test_scaffold_split_has_no_scaffold_leakage` |
| 基线指标表 | 已验证 | `reports/admet_baseline_metrics.md`（脚本生成） |
| 基线可重算 | 已验证 | 同种子两次运行指标表逐字节一致；CI 另做一次重算比对（仅提示，不阻断） |
| 令牌扫描 | 已验证 | `tests/test_no_secrets.py`（文件 + 提交信息） |
| RIA 判据覆盖 | 已验证 | 3 条示例记录覆盖全部 11 条判据（`tests/test_ria_check.py::test_examples_cover_all_judgments`） |
| RIA 回执可复算与确定性 | 已验证 | `verify-receipt` 通过；两次 lint 的 `core_sha256` 一致；进程内独立重算一致；篡改回执会被判失败（负控） |
| 已声明记录不误报 | 已验证 | `tests/test_ria_check.py::test_fully_declared_record_has_no_flags`（正控） |
| 评测卡 schema | 已验证 | 3 张卡通过 schema；缺字段 / 类型错 / 额外字段 / 非法枚举 / 非法状态均被拒（`tests/test_eval_card.py`） |
| 泄漏审计 | 已验证 | scaffold split 下 train↔test 骨架与 SMILES 重叠均为 0；随机 split 下存在重叠且测试集更乐观 |
| 评测卡可重算 | 已验证 | 重建卡片与已提交卡片逐字节一致；与 `reports/admet_baseline_metrics.csv` 交叉核对一致 |
| 评测卡 RIA 复核 | 已验证 | 3 张卡 `ria-lint` flags 均为 `[]`（已声明项齐全） |
| 哈希链完整性与防篡改 | 已验证 | `compliance/chain.jsonl` 重算通过；改动历史会被检出（`tests/test_audit_chain.py`） |
| 保留策略 / 访问控制声明 | 已验证 | 策略文件与卡片一致；授权人员来自 GitHub API 实测 |
| 恢复/检索核对 | 已验证 | `compliance/restore_check.json`：重新 clone 后 3 个快照 sha256 全部一致 |
| GxP 卡片回执 | 已验证 | conformance-kit `gxp-data-integrity` 回执已提交；CI 重跑并比对 `core_sha256` |
| 电子签名 / 审计轨迹防篡改 | **NOT_VERIFIED** | 没有签名密钥，按约定不伪造；7 个签名检查项保持 NOT_VERIFIED；`gxp.p11_audit_trail` 为唯一 FAIL（`secure=false`） |
| 系统验证声明 | 已验证 | `compliance/validation/VAL-2026-01.md`（8 项验证动作 + 诚实标注 9 项 NOT_VERIFIED）；conformance-kit `p11_validation` 与 `a11_validation_doc` 均 PASS |
| 保留期内持续可检索 / 批号有效期 | **NOT_VERIFIED** | 保留期 50 年的外部托管稳定性不可预测；数据集快照无批号/有效期概念 |
| 前瞻性 OOD / 第三方核查 / 区间校准 | **NOT_VERIFIED** | 卡片 `unverified` 中逐项标注 |
| L3 外部验证 / L4 实验事实 | **未做** | 不在本预注册范围 |

`reports/verification_status.json` 由 pytest 自动生成，列出因缺网络/缺快照而被跳过（即未验证）的测试；当前提交对应的那次运行是 0 条。

### 已知偏差与注意事项

- `Caco2_Wang` 快照为 **910 行**，TDC 页面写的是 906 行；差异原样记录在 meta 的 `size_matches_tdc_page: false`，未做任何裁剪。
- Dataverse 元数据里声明的 md5 对应 **original 格式**文件，与 TDC 实际下载到的 ingested `.tab` 的 md5 不同；两个值都记录在 `*.meta.json` 里。
- 基线只跑**单一种子**（`seed=42`），不做多种子平均，也不做显著性检验；结论上限为 L2。

## 边界

- 不提供临床用药建议；不设计规避专利的合成路线。
- 不手工修补上游数据；抓不到就记 `NOT_VERIFIED`，不用替代数据顶替。
- RIA 审计层只判「披露 / 主张-证据一致性」，**不判断科学效果真伪**；`claims/` 中的记录均为虚构示例。
- 仓库内不得出现任何访问令牌，见 `SECURITY.md` 与 `tests/test_no_secrets.py`。

