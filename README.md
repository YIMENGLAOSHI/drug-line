# drug-line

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
env/requirements.txt            钉版依赖与逐条选版依据
env/requirements-dev.txt        测试依赖
env/requirements.lock.txt       验证环境的完整冻结版本（脚本生成）
data/snapshots/                 快照 CSV + meta JSON + manifest（脚本生成）
reports/                        指标表、运行记录、验证状态（脚本生成）
tests/                          pytest
.github/                        CI 与 Dependabot
```

### 生成物（禁止手写表体）

| 文件 | 生成方式 |
| --- | --- |
| `data/snapshots/*.csv`、`*.meta.json`、`manifest.json` | `python src/tdc_snapshot.py fetch` |
| `reports/admet_baseline_metrics.csv`、`.md` | `python src/tdc_snapshot.py baseline` |
| `reports/admet_baseline_run.json` | 同上 |
| `reports/verification_status.json` | 每次 `pytest` 会话结束自动写出 |
| `env/requirements.lock.txt` | `uv pip freeze` |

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

## 验证状态

见本节末尾与 `reports/verification_status.json`（pytest 自动生成，列出被跳过即未验证的测试）。

## 边界

- 不提供临床用药建议；不设计规避专利的合成路线。
- 不手工修补上游数据；抓不到就记 `NOT_VERIFIED`，不用替代数据顶替。
- 仓库内不得出现任何访问令牌，见 `SECURITY.md` 与 `tests/test_no_secrets.py`。
