# RIA 主张审计层（drug-line）

把 `ria-lint==0.6.0` 接进本仓，作为**主张（claim）审计层**：对结构化主张记录跑确定性判据，产出可复算的审计回执。

> **边界**：RIA 只审「披露 / 主张-证据一致性」，**不判断科学效果真伪**。
> 一条记录零缺陷，只说明「该声明的披露项齐全、口径自洽」，不代表结论为真；反之，被标记也不等于结论为假，而是「按现有披露，这条主张不能升级」。

- 引擎：[`ria-lint==0.6.0`](https://pypi.org/project/ria-lint/0.6.0/)（零依赖、离线、只读）
- 判据权威源：`materials-ria-audit/registry/criteria.json`，由 ria-lint 打包镜像
- 本仓核验值（2026-12-15，与说明书一致）：`node_count=61`、`judgment_count=11`、
  `anchors_sha256=dbb97344e3e3284182aae49ada87199f6e5b00e67af130ff54c948b84ecdca99`、
  `criteria_sha256=18507085897c80859b1ed2b624677049261ecf40c748e58b55295b9a66e9b68f`
- 本仓入口：[`tools/ria_check.py`](../tools/ria_check.py)，记录在 [`claims/`](../claims)，期望 flags 在 [`claims/expected_flags.json`](../claims/expected_flags.json)

## 1. 判据总表

| 判据 | 名称 | 触发条件（实现口径） | 已声明 / 合规 |
| --- | --- | --- | --- |
| `RIA-J-SHADOWDEF` | shadow_definition | `shadow_definition.present ∧ ¬declared` | `shadow_definition.declared == true` |
| `RIA-J-METRICFLIP` | metric_flip | `claimed_metric ≠ actual_metric ∧ ¬declared` | `metric_flip.declared == true`（历史未重算则记 residual gap） |
| `RIA-J-COUNTERFACTUAL` | counterfactual_control_disclosure | `claims[].synthetic_or_twin_control ∧ ¬control_design_declared` | `claims[].control_design_declared == true` |
| `RIA-J-REGSTATUS` | regulatory_status_precision | `regulatory.claims_qualified ∧ ¬status_declared` | `regulatory.status_declared == true`（并区分 final / draft / 厂商自述） |
| `RIA-J-MODELTRANSPARENCY` | model_transparency | `model_drives_claim ∧ ¬(spec_reproducible ∨ third_party_check)` | `spec_reproducible == true` 或 `third_party_check == true` |
| `RIA-J-ANCHOR` | anchor_existence_check | 某条 `anchors[]` 的 `verified == false` | 锚点带核验状态且 `verified != false` |
| `RIA-J-HEADLINE` | headline_decomposition | 存在 `margin_ablation.avg_margin`，且第一条 ablation 的 `1 − margin/avg_margin > 0.5`，且 `decomposition_declared_in_headline ≠ true` | `margin_ablation.decomposition_declared_in_headline == true`（标题并列分解数字） |
| `RIA-J-BENCHLEAK` | benchmark_leakage_check | `claims[].headline ∧ public_benchmark_avg 非空 ∧ evaluation.leakage_screening.declared ≠ true` | `evaluation.leakage_screening.declared == true` |
| `RIA-J-ENDPOINT` | endpoint_surrogate | `claims[].headline ∧ superior_to_humans ∧ endpoint.type == "surrogate" ∧ ¬endpoint.surrogate_declared` | `claims[].endpoint.surrogate_declared == true` |
| `RIA-J-LICENSE` | license_completeness | `release.claims_open`（或存在 `code_url`/`weights_url`）且 `release.license` 为空 | `release.license` 非空 |
| `RIA-J-WITHDRAWN` | withdrawal | `withdrawal.retracted ∧ ¬disclosed` | `withdrawal.disclosed == true`（标注 retracted 或改用未撤稿证据） |

实现口径来自 `ria_lint/lint.py`（0.6.0）；判据条文以 `criteria.json` 为权威，二者不一致时以条文为准并在 `tools/ria_check.py` 的断言里暴露。

## 2. 逐条映射到 AI 药物主张

下面每条给出：**判据 → 什么算已声明 → 什么算缺陷 → AI 药物主张里的典型形态 → 修复动作**。

### 2.1 `RIA-J-SHADOWDEF` 替身对象/定义

- **已声明**：`shadow_definition.declared == true`，即在标题或正文显式写明「结论关于替身对象」。
- **缺陷**：`present == true` 且未声明 → 结论只关于替身。
- **AI 药物场景**：标题说「ADMET 改善 / 活性提升」，实测对象却是公开基准里的体外测量替身（logS、logD、Caco-2 渗透性），而不是人体暴露或临床结局；结构预测里把「预测结构 RMSD」当成「功能活性」。
- **修复**：改用权威对象，或在标题显式声明「关于替身对象」。
- **本仓示例**：`claims/admet-baseline-improvement.claim.json`。

### 2.2 `RIA-J-METRICFLIP` 替身指标

- **已声明**：`metric_flip.declared == true`（口径差异已披露）。已披露但历史分数未重算 → 记 residual gap，不算缺陷。
- **缺陷**：标称指标与实算指标不同且未声明。
- **AI 药物场景**：报告写 MAE，汇总表按 RMSE；标题写「ROC-AUC」实算为阈值化 balanced accuracy；「成功率」实算为「Top-1 命中率」。
- **修复**：改用真指标，或显式声明口径。
- **本仓示例**：`claims/admet-baseline-improvement.claim.json`（MAE vs RMSE）。

### 2.3 `RIA-J-COUNTERFACTUAL` 合成/数字孪生对照

- **已声明**：`claims[].control_design_declared == true`，并列声明对照设计与可比性假设。
- **缺陷**：以数字孪生/合成对照充当或缩减对照臂而未声明。
- **AI 药物场景**：共折叠模型用合成结构或数字孪生当对照臂；虚拟对照臂替代真实随机对照。
- **修复**：并列声明对照设计；否则降级为 `counterfactual-control-undeclared`。
- **本仓示例**：`claims/cofold-af3-vendor.claim.json`。

### 2.4 `RIA-J-REGSTATUS` 监管状态精度

- **已声明**：`regulatory.status_declared == true`，并逐条区分 final / draft / 厂商自述覆盖。
- **缺陷**：声称监管已认可/对齐，但未标注精确状态。
- **AI 药物场景**：把 pre-IND 沟通纪要说成「已获监管认可」；把「与指南草案对齐」说成「符合监管要求」；把厂商自述的覆盖范围说成监管结论。
- **修复**：逐条标注精确状态。
- **本仓示例**：`claims/clinical-phase-regulatory.claim.json`。

### 2.5 `RIA-J-MODELTRANSPARENCY` 模型可复算性

- **已声明/合规**：`spec_reproducible == true`（可独立复算规格）或 `third_party_check == true`（第三方核查路径）。
- **缺陷**：专有模型驱动有效性/监管主张，但只给分数不给模型 → 缺陷，且**升级阻断**。
- **AI 药物场景**：厂商自报「模型超过 AF3 / 挑出候选药物」，但不公开训练数据、推理规格、失败案例与不确定度，也没有第三方重算。
- **修复**：公开规格/权重或提供第三方重算；否则不得升级为 `machine_checked`。
- **本仓示例**：`claims/cofold-af3-vendor.claim.json`、`claims/clinical-phase-regulatory.claim.json`。

### 2.6 `RIA-J-ANCHOR` 锚点存在性

- **已声明**：每条锚点带存在性核验状态，且 `verified != false`。`verified` 缺失时引擎回查 L0 图谱镜像。
- **缺陷**：`verified == false`（锚点不存在或核验失败）。
- **注意**：引擎只在 `verified == false` 时报缺陷；`verified` 为空且图谱无该节点时**不产生 flag**，但判据条文要求「未核验 ⇒ 不得升级」——这是策略门槛，需要在记录之外由流程把关。
- **AI 药物场景**：主张引用一个打不开的技术报告、被撤下的新闻稿或失效的基准页面。
- **修复**：修正引用或降级主张。
- **本仓示例**：三条示例记录各有一条 `verified=false` 的示例锚点（`example.com` 为文档保留域名）。

### 2.7 `RIA-J-HEADLINE` 标题分解

- **已声明**：`margin_ablation.decomposition_declared_in_headline == true`（标题并列分解数字）。
- **缺陷**：均值领先由少数任务组驱动（`1 − margin/avg_margin > 0.5`，引擎只检查第一条 ablation），而标题只报均值。
- **AI 药物场景**：「12 个 ADMET 任务平均改善 31%」实则由溶解度任务组贡献 71%；「5 个基准平均领先 AF3」实则由单一任务组贡献 80%。
- **修复**：标题必须并列分解数字。
- **本仓示例**：`claims/cofold-af3-vendor.claim.json`、`claims/admet-baseline-improvement.claim.json`。

### 2.8 `RIA-J-BENCHLEAK` 基准泄漏

- **已声明**：`evaluation.leakage_screening.declared == true`（声明训练×测试重叠筛查）。
- **缺陷**：以公开基准均分作标题，却未声明泄漏筛查。
- **AI 药物场景**：共折叠/ADMET 模型在公开基准上刷均分，但训练集与测试集重叠未筛查、未披露数据来源与时间窗。
- **修复**：标题标注 `overlap-screening-undeclared`，或补筛查证据。
- **本仓示例**：`claims/cofold-af3-vendor.claim.json`。

### 2.9 `RIA-J-ENDPOINT` 替代终点

- **已声明**：`endpoint.surrogate_declared == true`（标题并列声明终点为替代测量）。
- **缺陷**：标题主张「胜过人/达标」，而测量终点是替代终点且未声明。
- **AI 药物场景**：以结构 RMSD/DockQ 支撑「达到实验专家水平」；以 ctDNA 清除率支撑「获认可/即将进入 II 期」；以体外 ADMET 性质支撑「达到药化专家水平」。
- **修复**：标题并列声明终点类型；补确证证据后再升级。
- **本仓示例**：三条示例记录均触发。

### 2.10 `RIA-J-LICENSE` 开源许可完整性

- **已声明**：`release.license` 非空。
- **缺陷**：宣称开源（`claims_open` 为真，或给出 `code_url`/`weights_url`）但没有 license 登记。
- **AI 药物场景**：「代码与权重已开放」但仓库无 license；「科研预览权重」无使用条款。
- **修复**：补 license 登记与文件。
- **本仓示例**：`claims/cofold-af3-vendor.claim.json`。

### 2.11 `RIA-J-WITHDRAWN` 来源撤稿

- **已声明**：`withdrawal.disclosed == true`（引用时已标注 retracted，或改用未撤稿的复现证据）。
- **缺陷**：结论所依据的一手来源已被正式撤稿/下架，但记录未披露。
- **AI 药物场景**：候选药物的靶点验证论文已撤稿，新闻稿仍据此宣传；模型训练数据的关键来源已下架。
- **修复**：移除该来源或明确标注 retracted；否则不得升级 `machine_checked` 及以上。
- **本仓示例**：`claims/clinical-phase-regulatory.claim.json`。

## 3. 本仓三条示例记录

三条记录都是**示例**（厂商、产品、数值、DOI 均为虚构，字段 `example` / `example_note` 为本仓附加字段，ria-lint 忽略），用于演示判据触发，不对应任何真实公司或测评。

| 记录 | 场景 | 触发的判据 |
| --- | --- | --- |
| `claims/cofold-af3-vendor.claim.json` | 虚构厂商自报「共折叠模型超过 AF3」 | ANCHOR、BENCHLEAK、COUNTERFACTUAL、ENDPOINT、HEADLINE、LICENSE、MODELTRANSPARENCY |
| `claims/admet-baseline-improvement.claim.json` | 虚构 ADMET 基线改善主张 | ANCHOR、ENDPOINT、HEADLINE、METRICFLIP、SHADOWDEF |
| `claims/clinical-phase-regulatory.claim.json` | 虚构临床阶段 / 监管状态主张 | ANCHOR、ENDPOINT、MODELTRANSPARENCY、REGSTATUS、WITHDRAWN |

三条合计覆盖全部 11 条判据；期望集合写在 `claims/expected_flags.json`，由 `tools/ria_check.py` 断言。

## 4. 字段地图（哪条判据读哪些字段）

```
record
├── id / product / source / recorded_on          # 回执里固化 record_id 与 product
├── release{claims_open, code_url, weights_url, license}   → RIA-J-LICENSE
├── evaluation.leakage_screening.declared                   → RIA-J-BENCHLEAK
├── claims[]
│   ├── text / headline                                    → BENCHLEAK / ENDPOINT / HEADLINE
│   ├── public_benchmark_avg{score,n_benchmarks}           → RIA-J-BENCHLEAK
│   ├── margin_ablation{avg_margin,ablations[],decomposition_declared_in_headline}
│   │                                                       → RIA-J-HEADLINE
│   ├── superior_to_humans + endpoint{type,measure,surrogate_declared}
│   │                                                       → RIA-J-ENDPOINT
│   └── synthetic_or_twin_control + control_design_declared → RIA-J-COUNTERFACTUAL
├── model_transparency{model_drives_claim,spec_reproducible,third_party_check}
│                                                           → RIA-J-MODELTRANSPARENCY
├── regulatory{claims_qualified,status_declared,actual_status} → RIA-J-REGSTATUS
├── shadow_definition{present,declared,note}                → RIA-J-SHADOWDEF
├── metric_flip{claimed_metric,actual_metric,declared}      → RIA-J-METRICFLIP
├── withdrawal{retracted,disclosed,reason,notice_doi}      → RIA-J-WITHDRAWN
└── anchors[]{kind,value,url|doi,verified,http_status,checked_at} → RIA-J-ANCHOR
```

## 5. 回执与可复算

- `ria-lint --json lint --receipt` 产出确定性 core：`record_id`、`product`、`flag_count`、排序后的 `flags`、`engine_version`、`judgments_applied`、`provenance`（图谱/判据 sha256 与计数），整体哈希为 `core_sha256`。时间戳不进 core，因此可逐字节复现。
- `ria-lint --json verify-receipt` 重算 core 哈希，并在 bundled 图谱/判据与回执 provenance 不一致时报告 **drift**。
- 本仓 `tools/ria_check.py` 额外做三件事：断言 ria-lint 版本与说明书核验的 provenance；断言每条记录的 flags 与 `expected_flags.json` 完全一致；两次 lint 的 `core_sha256` 必须相同，并在本进程内独立重算一次 core 哈希。
- 产物：`reports/ria_receipts.json`（lint 原始输出，供 `verify-receipt` 复核）与 `reports/ria_audit.json`（断言汇总，含每条记录的 sha256、flags、回执与可复算标记）。两者都是脚本生成，不手改。

## 6. 复现

```bash
python -m pip install -r env/requirements.txt -r env/requirements-dev.txt   # 含 ria-lint==0.6.0
python tools/ria_check.py            # 断言全部通过时退出码 0
python -m pytest -q                  # 含 tests/test_ria_check.py
```

离线可跑：ria-lint 不联网；图谱/判据镜像随包分发。

## 7. 与本仓其它层的关系

- **预注册**（`prereg/`）固定「我们打算怎么算」；
- **快照与基线**（`data/snapshots/`、`reports/admet_baseline_metrics.*`）固定「我们算出了什么」；
- **RIA 审计层**（本文件）固定「一条对外主张的披露是否自洽、能否升级」。三者互不替代：本仓自己的基线结论是否可升级，同样可以写成一条记录交给 ria-lint 审。

## 8. 不做的事

- 不判断科学真伪、不评价药效或临床价值；不给临床用药建议。
- 不联网核验锚点（锚点核验状态由上游 L0 图谱维护，本仓只读镜像）。
- 不替任何真实公司或产品写主张记录；示例记录一律标注为虚构。
