# GxP 数据完整性投影（conformance-kit `gxp-data-integrity`）

把 `drug-line` 的快照、评测卡与审计记录投影成 **conformance-kit 数据完整性卡片**，再用它的
`gxp-data-integrity` kit 跑 30 项机器检查 + 16 条人工核查条款。

> **边界**：只判「卡片声明与条款可机器检查子集的一致性」，**不构成认证**，不判断质量体系是否实际有效，
> 不提供法规咨询。缺字段一律 `NOT_VERIFIED(input_missing)`；只有声明了却与条款不符才记 `FAIL`。

- 卡片 schema：`conformance-kit/data-integrity-card/1`
- 生成入口：[`src/gxp_card.py`](../src/gxp_card.py)（`build` / `verify` / `restore-check` / `receipt`）
- 哈希链：[`src/audit_chain.py`](../src/audit_chain.py) → `compliance/chain.jsonl`
- 策略声明：`compliance/policies/retention.json`、`compliance/policies/access_control.json`
- 产物：`compliance/cards/*.json`、`compliance/receipts/*.receipt.json`（脚本生成，禁止手改）

## 1. 追加式哈希链

`compliance/chain.jsonl` 每行一条记录，字段：

`seq / at / recorded_at / action / actor / authority / artifact / input_sha256 / output_sha256 / prev_hash / note / record_hash / signature`

- `record_hash = sha256(canonical_json(core))`，core 为除 `record_hash`、`signature` 外的全部字段；
  `prev_hash` 指向上一条的 `record_hash`（首条为 64 个 0）。任何改动都会断链。
- `at` 是事件时间，`recorded_at` 是链记录被追加的时间。
- 只追加（`mode="a"`），不改写、不删除历史行；`python src/audit_chain.py verify` 重算全部哈希与链。
- **签名**：只有环境变量 `DRUG_LINE_AUDIT_KEY` 提供真实密钥时才写 HMAC-SHA256；
  没有密钥时 `signature = {"status": "NOT_VERIFIED", ...}`。**不伪造签名**，
  因此卡片里 `audit_trail.secure` 记 `false`（哈希链只能发现改动，不能防止有写权限者整体重算）。

写入链的动作：

| 动作 | 写入方 | artifact |
| --- | --- | --- |
| 快照抓取 | `python src/tdc_snapshot.py fetch` | `data/snapshots/<slug>.csv` |
| 评测卡生成 | `python -m eval.card build` | `reports/benchmark_cards/<slug>.card.json` |
| GxP 卡片生成 | `python src/gxp_card.py build` | `compliance/cards/<slug>.json` |
| 链审核 | `python src/audit_chain.py review` | `compliance/chain.jsonl` |

## 2. 保留策略与访问控制声明

- **保留**（`compliance/policies/retention.json`）：记录与审计链声明保留至 `2076-12-16`（自声明日起 50 年），
  期间不执行删除；审计链保留期不短于记录保留期；每年评审。
- **访问控制**（`compliance/policies/access_control.json`）：机制为 GitHub 仓库权限（公开仓，
  写权限限于所有者与已授权自动化身份）+ CI 门禁；授权人员与角色权限来自
  `GET /repos/yimeng2026/drug-line/collaborators` 的实测结果（`source.checked_at`）。
- 策略里无法核实的项（例如分支保护：API 返回 403）在 `unverified` 中标注，**不写进声明**。

## 3. 卡片各块的证据来源

| 卡片块 | 证据来源 | 备注 |
| --- | --- | --- |
| `record` | `data/snapshots/<slug>.meta.json`（sha256、retrieved_utc） | `original=false` + `true_copy.method`（PyTDC 重序列化） |
| `audit_trail.entries` | `compliance/chain.jsonl` 中 artifact 为该快照的记录 | 保留链字段（prev_hash / record_hash / signature） |
| `audit_trail.review` | 链中最近一条 `review` 记录 | 自动化审核，**非人工 QA**（卡片 note 写明） |
| `retention` | `compliance/policies/retention.json` | 日期为声明值，不是法规判定 |
| `access_control` | `compliance/policies/access_control.json` | 授权人员来自 GitHub API 实测 |
| `backup` / `storage` / `availability` | `compliance/restore_check.json` | 真实执行过：从 GitHub 重新 clone 并核对快照 sha256 |
| `copies` / `io_verification` / `system_interfaces` | 仓库实际做法（CSV/Markdown 副本、sha256 核对、与 Dataverse 交换数据） | — |
| `manual_entries` | 手工维护的输入（策略文件、claims、prereg） | 关键项标注 verification.method |
| `validation` | **无 GxP 系统验证** → `report_ref/version` 为空、`lifecycle_steps_covered=false` | 因此相关检查项记 FAIL，如实反映 |
| `signatures` | **不声明**（无签名密钥） | 6 个签名相关检查项保持 NOT_VERIFIED |

## 4. 结果以回执为准

逐项状态与证据在 `compliance/receipts/<slug>.receipt.json`（conformance-kit 生成），
不在本文档手写。复算方式：

```bash
python -m pip install "conformance-kit @ git+https://github.com/yimeng2026/conformance-kit@<commit>"
python src/gxp_card.py receipt --check    # 重跑并与已提交回执比对 core_sha256 与汇总
```

回执的 `core` 不含时间戳与路径，同一输入重跑得到同一个 `core_sha256`。

## 5. 仍然 NOT_VERIFIED 的项与原因

| 项 | 原因 |
| --- | --- |
| 电子签名（6 项） | 没有签名密钥；按约定不伪造签名 |
| 保留期内持续可检索 | 只验证了当前可检索（restore-check），未验证保留期内 |
| 批号与有效期（211.180(a)） | 数据集快照没有批号/有效期概念 |
| 审计轨迹理由（Annex 11 §9） | 链中没有 modify / delete 动作，条款不适用 |
| 16 条人工核查条款 | 需人工核查，工具不代为判定 |

## 6. 不做的事

- 不把自报指标写成复现值；不伪造签名、验证报告或备份演练记录。
- 不判断 GxP 适用性、不提供法规咨询、不替代质量体系审计。
- 不改动 `prereg/` 与既有指标表。
