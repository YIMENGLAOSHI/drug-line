# GxP 数据完整性投影（conformance-kit `gxp-data-integrity`）

把 `drug-line` 的快照、评测卡与审计记录投影成 **conformance-kit 数据完整性卡片**，再用它的
`gxp-data-integrity` kit 跑 30 项机器检查 + 16 条人工核查条款。

> **边界**：只判「卡片声明与条款可机器检查子集的一致性」，**不构成认证**，不判断质量体系是否实际有效，
> 不提供法规咨询。缺字段一律 `NOT_VERIFIED(input_missing)`；只有声明了却与条款不符才记 `FAIL`。

- 卡片 schema：`conformance-kit/data-integrity-card/1`
- 生成入口：[`src/gxp_card.py`](../src/gxp_card.py)（`build` / `verify` / `restore-check` / `receipt`）
- 哈希链：[`src/audit_chain.py`](../src/audit_chain.py) → `compliance/chain.jsonl`
- 策略声明：`compliance/policies/retention.json`、`compliance/policies/access_control.json`
- 系统验证声明：[`compliance/validation/VAL-2026-01.md`](../compliance/validation/VAL-2026-01.md)
- 产物：`compliance/cards/*.json`、`compliance/receipts/*.receipt.json`（脚本生成，禁止手改）

## 汇总（三张卡一致）

| 指标 | 值 |
| --- | --- |
| PASS | 20 |
| FAIL | 1 |
| NOT_VERIFIED | 25（16 人工 + 9 机器） |
| 总检查项 | 46 |

### 历史对比

| 版本 | PASS | FAIL | NOT_VERIFIED | 备注 |
| --- | --- | --- | --- | --- |
| v0（原始团队投影） | 0 | 0 | 46 | 30 机器项全 NOT_VERIFIED(input_missing) |
| v1（填充后） | 18 | 3 | 25 | 首版合规层：validation 空、audit_trail.secure=false |
| **v2（当前）** | **20** | **1** | **25** | 加入 VAL-2026-01 验证声明，消除 2 个 FAIL |

### 当前唯一 FAIL

| check_id | clause | 原因 | 能否消除 |
| --- | --- | --- | --- |
| `gxp.p11_audit_trail` | P11-11.10(e) | `audit_trail.secure=false` — 哈希链未做 HMAC 签名（无密钥） | ❌ 需真实签名密钥 |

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

## 2. 系统验证声明

`compliance/validation/VAL-2026-01.md` 是本仓 GxP 合规层的**验证声明**（非正式 GxP 审计报告）。

- 执行了 8 项验证动作：SHA-256 可复算（restore_check）、审计链完整性、CI 门禁、评测卡与指标表一致性、conformance-kit 可复算性、RIA 审计、访问控制实查、保留策略合规性。
- SDLC 覆盖情况：开发/测试阶段 ✅ 覆盖；设计/部署/运维/退役 ⚠️ 部分覆盖或声明级别。
- 诚实标注了 9 项 NOT_VERIFIED：电子签名、防篡改、完整 GxP 验证、分支保护、保留期内检索、批号/有效期、变更控制编号、偏差登记、培训记录。
- **不是认证**：使用者应对 GxP 适用性做出独立判断。

## 3. 保留策略与访问控制声明

- **保留**（`compliance/policies/retention.json`）：记录与审计链声明保留至 `2076-12-16`（自声明日起 50 年），
  期间不执行删除；审计链保留期不短于记录保留期；每年评审。
- **访问控制**（`compliance/policies/access_control.json`）：机制为 GitHub 仓库权限（公开仓，
  写权限限于所有者与已授权自动化身份）+ CI 门禁；授权人员与角色权限来自
  `GET /repos/yimeng2026/drug-line/collaborators` 的实测结果（`source.checked_at`）。
- 策略里无法核实的项（例如分支保护：API 返回 403）在 `unverified` 中标注，**不写进声明**。

## 4. 卡片各块的证据来源

| 卡片块 | 证据来源 | 备注 |
| --- | --- | --- |
| `record` | `data/snapshots/<slug>.meta.json`（sha256、retrieved_utc） | `original=false` + `true_copy.method`（PyTDC 重序列化） |
| `audit_trail.entries` | `compliance/chain.jsonl` 中 artifact 为该快照的记录 | 保留链字段（prev_hash / record_hash / signature） |
| `audit_trail.review` | 链中最近一条 `review` 记录 | 自动化审核，**非人工 QA**（卡片 note 写明） |
| `audit_trail.secure` | 签名状态（由 audit_chain 签名密钥存在与否自动计算） | 当前 `false` — 诚实声明 |
| `retention` | `compliance/policies/retention.json` | 日期为声明值，不是法规判定 |
| `access_control` | `compliance/policies/access_control.json` | 授权人员来自 GitHub API 实测 |
| `backup` / `storage` / `availability` | `compliance/restore_check.json` | 真实执行过：从 GitHub 重新 clone 并核对快照 sha256 |
| `copies` / `io_verification` / `system_interfaces` | 仓库实际做法（CSV/Markdown 副本、sha256 核对、与 Dataverse 交换数据） | — |
| `manual_entries` | 手工维护的输入（策略文件、claims、prereg） | 关键项标注 verification.method |
| `validation` | `compliance/validation/VAL-2026-01.md` | 验证声明（非正式报告）；`change_control_refs` 来自 git+CI；`deviations=[]` 当前无 |
| `signatures` | **不声明**（无签名密钥） | 7 个签名相关检查项保持 NOT_VERIFIED |

## 5. 结果以回执为准

逐项状态与证据在 `compliance/receipts/<slug>.receipt.json`（conformance-kit 生成），
不在本文档手写。复算方式：

```bash
git clone https://github.com/YIMENGLAOSHI/conformance-kit.git /tmp/conformance-kit
git -C /tmp/conformance-kit checkout c64241e808f46b69632b0ffff2cd571fb69cdda5   # v0.1.0
PYTHONPATH=/tmp/conformance-kit python src/gxp_card.py receipt --check    # 重跑并与已提交回执比对
```

钉 sha 而不钉 tag：tag 是可以移动的，sha 不能。回执的 `core` 不含时间戳与路径，
同一输入重跑得到同一个 `core_sha256`。

同一个钉版还写在仓根的 `conformance.lock.json` 里（机器可读，不用从本文档抄）：

```json
{"pin": {"repo": "YIMENGLAOSHI/conformance-kit", "commit": "c64241e…", "version": "0.1.0"},
 "entries": [{"kit": "gxp-data-integrity", "input": "compliance/cards/<slug>.json",
              "receipt": "compliance/receipts/<slug>.receipt.json", "core_sha256": "…"}]}
```

三个要点：**它由 `conformance-kit` 的 `tools/init_lock.py` 生成**（哈希不是手抄的）；
**本仓 CI 没有改**，仍是上面那条 `receipt --check`（本仓 CI 只 checkout 自己，拿不到核验器）；
**核这份锁的是 `conformance-kit` 仓的 `cross-repo.yml`**——它每周一把本仓拉下来，按锁里钉的提交
检出 kit，用那份代码重跑三个输入，并核对"跑的确实就是钉的提交"（`--rerun --strict --check-pin`）。
所以锁不是"我说我钉了"，而是"每周有人替我验一遍我确实钉了"。

当前三张卡的字节哈希与回执哈希（两个东西，别混）：

| 卡片 | 卡片文件字节 sha256 | 回执 `core_sha256` |
| --- | --- | --- |
| caco2_wang | `cff67002ad183d89d8e725df87c19d86c53370cd70790ad2a398dbd0e5c311de` | `d48659d53553a72a1e8df8037730d7552d1a49357546a56b9cf9977977853546` |
| lipophilicity_astrazeneca | `c98b7023e8d6e7758cede544a1ca113dc3620a40bb1b49eedf1a9c84d6cf5c13` | `b746e6487ac869b4218055272136381751c2fa223a5575bd320f53d830801014` |
| solubility_aqsoldb | `6485dd470b34f802d9aacd8c3a712a37c46b58eb49343db37e60a018aa63da57` | `d59e1c60702b1f856b1b60f485baf3eda42d4cd76c03ff5bdea728041a66dd29` |

两列的定义要分清：左列是**卡片文件的字节**（`compliance/cards/<slug>.json`），
右列是**回执里 `core` 的规范化哈希**（`compliance/receipts/<slug>.receipt.json`）。
卡片改一个字节，左列变；卡片变了，右列跟着变（回执里记着卡片字节哈希）。
`compliance/chain.jsonl` 的 `seq=11..13` 记录了 2026-12-26 那次行尾归一的前后值。

2026-12-26 更正：本节此前列的三个值（`92f07516…` / `9c6e29f0…` / `72e77ca1…`）
与任何一次提交里的卡片文件字节都对不上，也不是任何回执的 `core_sha256`——
是早期手抄进来的孤儿值。已就地换成上面可复算的两列，并由
`conformance-kit/citations.json` 登记，写错会红。

## 6. 仍然 NOT_VERIFIED 的项与原因

| 项 | 原因 |
| --- | --- |
| 电子签名（7 项机器） | 没有签名密钥；按约定不伪造签名 |
| 保留期内持续可检索 | 只验证了当前可检索（restore-check），未验证保留期内 |
| 批号与有效期（211.180(a)） | 数据集快照没有批号/有效期概念 |
| 审计轨迹理由（Annex 11 §9） | 链中没有 modify / delete 动作，条款不适用 |
| 16 条人工核查条款 | 需人工核查，工具不代为判定 |

## 7. 不做的事

- 不把自报指标写成复现值；不伪造签名、验证报告或备份演练记录。
- 不判断 GxP 适用性、不提供法规咨询、不替代质量体系审计。
- 不改动 `prereg/` 与既有指标表。
