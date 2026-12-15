# 预注册 0001：ADMET 三数据集的零模型与朴素基线

- 编号：`0001-admet-baseline`
- 状态：**预注册**（本文件在生成任何快照与指标之前提交，见 git 历史）
- 范围：仅做「可复算的基线」，不声称任何药物发现结论
- 变更规则：结果与本文件不一致时，不得修改本文件去迁就结果；必须新开预注册编号

## 0. 目的

给药品线建立第一块可执行骨架：**在固定数据快照 + 固定划分 + 固定种子下，先把零模型（均值/中位数）与一个朴素模型（Morgan 指纹 + 随机森林）的数字钉死**，后续任何更复杂的模型都必须先超过这里的基线。

本预注册只回答一个问题：

> 在 TDC 标准 scaffold split 下，Morgan 指纹 + 随机森林相对「训练集均值」零模型，在三个 ADMET 回归数据集的测试集上能改善多少？

## 1. 假设

| 编号 | 假设 | 判据 |
| --- | --- | --- |
| H0 | 零模型：只用训练集标签的均值（或中位数）预测测试集，即可得到一个非平凡的误差水平 | 记录 MAE/RMSE/R²/Spearman，不设先验数值 |
| H1 | 朴素模型（Morgan FP + RF）在**测试集**上的 MAE 低于均值零模型 | 相对改善 ≥ 10%：`MAE_rf ≤ 0.90 × MAE_mean` |
| H2 | 中位数零模型与均值零模型的 MAE 差异 | 仅记录，不作为通过/失败判据 |

- H1 是本预注册唯一的**通过/失败判据**，且按数据集分别判定。
- 不做统计显著性检验：单次固定种子、固定划分的点估计，**不得**表述为「显著优于」。

## 2. 数据集与版本

### 2.1 数据来源

全部通过 PyTDC 抓取（见 §2.3），上游托管在 Harvard Dataverse 仓库 `doi:10.7910/DVN/21LKWG`。

| TDC 数据集名 | 任务 | 目标值 | TDC 页面统计 | Dataverse file id |
| --- | --- | --- | --- | --- |
| `Caco2_Wang` | 回归 | Caco-2 细胞有效渗透系数（log） | 906 | 4259569 |
| `Lipophilicity_AstraZeneca` | 回归 | logD（pH 7.4） | 4,200 | 4259595 |
| `Solubility_AqSolDB` | 回归 | 水溶解度 logS | 9,982 | 4259610 |

- **以快照实际行数为准**；与 TDC 页面统计不一致时，在报告中原样标出差异，不做裁剪。
- 若任一数据集抓取失败：**不得**用同类数据集悄悄替换。必须在本文件追加「偏离记录」，或新开预注册。

### 2.2 许可（抓取时记录，写入每份快照的 meta JSON）

| 数据集 | TDC 页面声明的许可 | Dataverse 仓库声明的许可 |
| --- | --- | --- |
| `Caco2_Wang` | Not Specified. CC BY 4.0 | CC0 1.0 |
| `Lipophilicity_AstraZeneca` | Not Specified. CC BY 4.0 | CC0 1.0 |
| `Solubility_AqSolDB` | CC BY 4.0 | CC0 1.0 |

- 「Not Specified」表示**原始数据集作者未声明许可**，TDC 以 CC BY 4.0 分发；这是许可上的不确定点，必须在对外报告中保留该措辞，不得简化成「CC BY 4.0」。
- 引用：Caco2_Wang → Wang NN et al., *J. Chem. Inf. Model.* 2016, 56(4), 763-773；Lipophilicity_AstraZeneca → AstraZeneca ChEMBL 沉积 `doi:10.6019/chembl3301361` 与 MoleculeNet（Wu et al., *Chem. Sci.* 2018）；Solubility_AqSolDB → Sorkun et al., *Sci. Data* 6, 143 (2019)。

### 2.3 工具与版本钉死

- PyTDC `==0.4.17`（TDC 抓取与 scaffold split 的实现版本）
- RDKit `==2023.9.6`、numpy `==1.26.4`、pandas `==2.2.3`、scikit-learn `==1.5.2`、Python 3.11（理由见 `env/requirements.txt`）

### 2.4 快照规则

- 每个数据集保存为 `data/snapshots/<slug>.csv`（TDC `get_data()` 的 DataFrame，行序不变，列 `Drug_ID, Drug, Y`）。
- 同目录 `<slug>.meta.json` 记录：sha256、行数、上游 URL/DOI/file id、上游文件 MD5、许可、PyTDC/RDKit 版本、抓取时间（UTC）。
- `data/snapshots/manifest.json` 汇总全部快照的 sha256。
- 快照一旦提交，**只允许**通过重新抓取 + 校验和比对来验证，不允许手工编辑表体。

## 3. 划分规则

- 方法：TDC 标准 scaffold split，调用 `tdc.utils.create_scaffold_split(df, seed, frac, entity="Drug")`（即 `ADME.get_split(method="scaffold")` 的内部实现）。
- `seed = 42`，`frac = [0.7, 0.1, 0.2]`（train/valid/test），**单一种子，不做多种子平均**。
- 骨架定义：RDKit `MurckoScaffold.MurckoScaffoldSmiles(mol, includeChirality=False)`。
- SMILES 解析失败的分子：由 TDC 划分函数自动剔除，**记录数量**，不手工修补、不替换。
- 划分结果必须满足：三个子集行索引互不相交；不同子集之间**骨架集合无交集**（测试中强制检查）。
- 基线阶段**不使用 valid 集**做任何选择或调参；valid 集指标仅作记录。

## 4. 特征与模型

- 特征：Morgan 指纹（ECFP4 等价），`radius = 2`，`fpSize = 2048`，由 RDKit `rdFingerprintGenerator.GetMorganGenerator` 生成；解析失败的分子不进入训练/评估。
- 零模型 A：训练集标签**均值**。
- 零模型 B：训练集标签**中位数**。
- 朴素模型：`sklearn.ensemble.RandomForestRegressor(n_estimators=100, random_state=42, n_jobs=1)`，仅用训练集拟合。
- 不做超参搜索、特征选择、数据增强、分子标准化、外部数据或额外描述符。

## 5. 指标

- 主指标：**MAE**（TDC 对这三个数据集的推荐指标）。
- 次要指标：RMSE、R²、Spearman 秩相关。
- 报告范围：每个数据集 × {valid, test} × {mean, median, rf}。
- 常数预测器（均值/中位数）的 Spearman 无定义，记 `NaN`，不记 0。
- 结果表由脚本生成：`reports/admet_baseline_metrics.csv` 与 `.md`；**禁止手写表体**。

## 6. 停止条件

1. 快照校验和与已提交快照不一致 → 停止，先查上游是否变更；不得直接改数。
2. 任一数据集未达 H1 判据 → 该数据集停止，不追加更复杂模型；记录为 `NOT_SUPPORTED`。
3. 三个数据集全部未达 H1 → 整个预注册停止，转入数据/特征问题排查，不升级模型。
4. PyTDC 或上游数据不可得 → 记 `NOT_VERIFIED`，**不**用替代数据集顶替。
5. 环境无法按 `env/requirements.txt` 钉版安装 → 记录实际安装的钉版并说明偏离，不得声称与预注册环境一致。

## 7. 排除项

- 排除本预注册以外的任何 TDC 数据集与任何外部数据。
- 排除任何形式的分子标准化（去盐、中和电荷、互变异构化、质子化状态调整）。canonical SMILES 只做 RDKit canonical 化，保留原始化学身份。
- 排除测试集调参、排除多模型挑选、排除集成。
- 排除「模型可用于药物筛选/临床决策」这类结论：本仓库不提供临床用药建议。

## 8. 证据分级（本仓暂用，后续与 evidence-schema 对齐）

| 级别 | 含义 | 本预注册是否覆盖 |
| --- | --- | --- |
| L0 预注册 | 假设、划分、指标、停止条件在结果产生前固定 | 是 |
| L1 可复算 | 钉版环境 + 校验和 + 固定种子，重跑结果一致 | 是（目标） |
| L2 零模型对照 | 朴素模型相对零模型达到预注册判据 | 检验中 |
| L3 外部验证 | 独立数据集/独立来源复现 | 否 |
| L4 实验事实 | 湿实验测定 | 否 |

- 本次交付的结论上限为 **L2**；L3/L4 不在本预注册范围内，报告中不得暗示。

## 9. 复现命令

```bash
python -m pip install -r env/requirements.txt -r env/requirements-dev.txt
python src/tdc_snapshot.py fetch      --out data/snapshots --cache .cache/tdc   # 需要联网
python src/tdc_snapshot.py verify     --out data/snapshots                       # 离线
python src/tdc_snapshot.py baseline   --out data/snapshots --reports reports     # 离线
python -m pytest -q
```
