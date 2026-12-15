# Benchmark Cards（脚本生成，禁止手改）

- 生成命令：`python -m eval.card build`（工具版本 1.0.0）
- 卡片 schema：`eval/schemas/benchmark_card.schema.json`
- 工具版本记录到解释器 major.minor（本仓钉 Python 3.11，不钉补丁版本），以保证跨环境逐字节可复算
- 卡片同时是一份合法的 RIA 主张记录，顶层字段直接供 `ria-lint` 判据读取
- 数字全部来自已提交快照 + 钉版环境的本地复算；算不出来的写 `NOT_VERIFIED`

## 汇总

| 卡片 | 数据集 | 行数 | train/valid/test | 测试集 MAE（均值零模型） | 测试集 MAE（RF） | 相对改善 | H1 | 骨架重叠率（scaffold） | 骨架重叠率（随机） | 随机−scaffold MAE | 结论等级 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `drug-line-admet-caco2_wang` | Caco2_Wang | 910 | 637/91/182 | 0.5665 | 0.4321 | 23.73% | PASS | 0.0000 | 0.5714 | -0.0701 | L2 |
| `drug-line-admet-lipophilicity_astrazeneca` | Lipophilicity_AstraZeneca | 4200 | 2940/420/840 | 0.9920 | 0.7298 | 26.43% | PASS | 0.0000 | 0.4869 | -0.0991 | L2 |
| `drug-line-admet-solubility_aqsoldb` | Solubility_AqSolDB | 9982 | 6987/998/1997 | 1.8889 | 1.3906 | 26.38% | PASS | 0.0000 | 0.8447 | -0.4502 | L2 |

## drug-line-admet-caco2_wang

- 任务：Caco-2 细胞有效渗透系数（log） 回归（regression），终点类型 `surrogate`（已声明）
- 数据集：Caco2_Wang，快照 `data/snapshots/caco2_wang.csv`，sha256 `59b851ecd9b28013…`，910 行
- 许可：TDC 页面 `Not Specified. CC BY 4.0`；Dataverse `CC0 1.0`
- 划分：`tdc.utils.create_scaffold_split`，seed=42，frac=[0.7, 0.1, 0.2]
- 被评模型：`RandomForestRegressor`（scikit-learn 1.5.2），特征 Morgan FP radius=2 n_bits=2048
- 结果来源：`reproduced`（self_reported=False）

### 泄漏筛查

- train↔test 骨架重叠（分子级）：0.000000（0/182）
- train↔test 精确 SMILES 重叠率：0.000000；canonical SMILES 重叠率：0.000000
- 随机 split 对照：骨架重叠率 0.571429，测试集 RF MAE 0.3620（随机−scaffold = -0.0701）

### 残差与校准

- 残差：mean=-0.1623，std=0.4992，median=-0.1654，IQR=0.7459，|残差|>2×RMSE 占比=0.0220
- 分箱校准（10 箱）：max|gap|=0.6552，mean|gap|=0.2153
- 树间离散度 vs 绝对误差 Spearman=0.4677；±1.96×离散度 经验覆盖率=0.9835（不是校准区间）

### OOD（相似度新颖子集代理）

- 定义：测试集中与任一训练分子的最大 Morgan Tanimoto（radius=2, fpSize=2048）< 0.3 的分子
- 新颖子集 n=71（占比 0.3901），MAE=0.5317；其余 n=111，MAE=0.3683
- 前瞻性 OOD：NOT_VERIFIED（未做时间外推 / 新化学系列 / 新靶点的前瞻性 OOD 评估；本卡只提供相似度新颖子集代理）

### 结论与未验证项

- 结论等级：L2（零模型对照通过（可复算））
- 可声称上限：仅可声称：在这份公开基准快照、这个划分与这个朴素模型下的计算结果。
- 升级阻断：锚点存在性未在本次构建中联网核验；前瞻性 OOD 未做；第三方核查未做

| 未验证项 | 状态 | 原因 |
| --- | --- | --- |
| 锚点存在性 | NOT_VERIFIED | 离线构建未重新探活 URL/DOI；RIA L0 图谱中无对应节点；快照期仅记录了上游 md5 |
| 前瞻性 OOD | NOT_VERIFIED | 未做时间外推 / 新化学系列 / 新靶点评估 |
| 上游数据集原始文献的撤稿状态 | NOT_VERIFIED | 未联网核查 |
| 第三方核查 | NOT_VERIFIED | 仅有本仓本地复现，无独立第三方复算 |
| 不确定度区间校准 | NOT_VERIFIED | 只给出树间离散度与误差的相关性，未做共形预测等区间校准 |

## drug-line-admet-lipophilicity_astrazeneca

- 任务：logD（pH 7.4） 回归（regression），终点类型 `surrogate`（已声明）
- 数据集：Lipophilicity_AstraZeneca，快照 `data/snapshots/lipophilicity_astrazeneca.csv`，sha256 `a36f6ec8884e083f…`，4200 行
- 许可：TDC 页面 `Not Specified. CC BY 4.0`；Dataverse `CC0 1.0`
- 划分：`tdc.utils.create_scaffold_split`，seed=42，frac=[0.7, 0.1, 0.2]
- 被评模型：`RandomForestRegressor`（scikit-learn 1.5.2），特征 Morgan FP radius=2 n_bits=2048
- 结果来源：`reproduced`（self_reported=False）

### 泄漏筛查

- train↔test 骨架重叠（分子级）：0.000000（0/840）
- train↔test 精确 SMILES 重叠率：0.000000；canonical SMILES 重叠率：0.000000
- 随机 split 对照：骨架重叠率 0.486905，测试集 RF MAE 0.6307（随机−scaffold = -0.0991）

### 残差与校准

- 残差：mean=0.1756，std=0.9160，median=0.1963，IQR=1.1611，|残差|>2×RMSE 占比=0.0524
- 分箱校准（10 箱）：max|gap|=0.3053，mean|gap|=0.1756
- 树间离散度 vs 绝对误差 Spearman=0.2737；±1.96×离散度 经验覆盖率=0.9464（不是校准区间）

### OOD（相似度新颖子集代理）

- 定义：测试集中与任一训练分子的最大 Morgan Tanimoto（radius=2, fpSize=2048）< 0.3 的分子
- 新颖子集 n=52（占比 0.0619），MAE=1.0249；其余 n=788，MAE=0.7103
- 前瞻性 OOD：NOT_VERIFIED（未做时间外推 / 新化学系列 / 新靶点的前瞻性 OOD 评估；本卡只提供相似度新颖子集代理）

### 结论与未验证项

- 结论等级：L2（零模型对照通过（可复算））
- 可声称上限：仅可声称：在这份公开基准快照、这个划分与这个朴素模型下的计算结果。
- 升级阻断：锚点存在性未在本次构建中联网核验；前瞻性 OOD 未做；第三方核查未做

| 未验证项 | 状态 | 原因 |
| --- | --- | --- |
| 锚点存在性 | NOT_VERIFIED | 离线构建未重新探活 URL/DOI；RIA L0 图谱中无对应节点；快照期仅记录了上游 md5 |
| 前瞻性 OOD | NOT_VERIFIED | 未做时间外推 / 新化学系列 / 新靶点评估 |
| 上游数据集原始文献的撤稿状态 | NOT_VERIFIED | 未联网核查 |
| 第三方核查 | NOT_VERIFIED | 仅有本仓本地复现，无独立第三方复算 |
| 不确定度区间校准 | NOT_VERIFIED | 只给出树间离散度与误差的相关性，未做共形预测等区间校准 |

## drug-line-admet-solubility_aqsoldb

- 任务：水溶解度 logS 回归（regression），终点类型 `surrogate`（已声明）
- 数据集：Solubility_AqSolDB，快照 `data/snapshots/solubility_aqsoldb.csv`，sha256 `d44e597cd899e16c…`，9982 行
- 许可：TDC 页面 `CC BY 4.0`；Dataverse `CC0 1.0`
- 划分：`tdc.utils.create_scaffold_split`，seed=42，frac=[0.7, 0.1, 0.2]
- 被评模型：`RandomForestRegressor`（scikit-learn 1.5.2），特征 Morgan FP radius=2 n_bits=2048
- 结果来源：`reproduced`（self_reported=False）

### 泄漏筛查

- train↔test 骨架重叠（分子级）：0.000000（0/1997）
- train↔test 精确 SMILES 重叠率：0.000000；canonical SMILES 重叠率：0.000000
- 随机 split 对照：骨架重叠率 0.844689，测试集 RF MAE 0.9404（随机−scaffold = -0.4502）

### 残差与校准

- 残差：mean=-0.2719，std=1.7485，median=-0.1681，IQR=2.2968，|残差|>2×RMSE 占比=0.0446
- 分箱校准（10 箱）：max|gap|=0.7930，mean|gap|=0.2719
- 树间离散度 vs 绝对误差 Spearman=0.1658；±1.96×离散度 经验覆盖率=0.8933（不是校准区间）

### OOD（相似度新颖子集代理）

- 定义：测试集中与任一训练分子的最大 Morgan Tanimoto（radius=2, fpSize=2048）< 0.3 的分子
- 新颖子集 n=247（占比 0.1237），MAE=1.3852；其余 n=1750，MAE=1.3913
- 前瞻性 OOD：NOT_VERIFIED（未做时间外推 / 新化学系列 / 新靶点的前瞻性 OOD 评估；本卡只提供相似度新颖子集代理）

### 结论与未验证项

- 结论等级：L2（零模型对照通过（可复算））
- 可声称上限：仅可声称：在这份公开基准快照、这个划分与这个朴素模型下的计算结果。
- 升级阻断：锚点存在性未在本次构建中联网核验；前瞻性 OOD 未做；第三方核查未做

| 未验证项 | 状态 | 原因 |
| --- | --- | --- |
| 锚点存在性 | NOT_VERIFIED | 离线构建未重新探活 URL/DOI；RIA L0 图谱中无对应节点；快照期仅记录了上游 md5 |
| 前瞻性 OOD | NOT_VERIFIED | 未做时间外推 / 新化学系列 / 新靶点评估 |
| 上游数据集原始文献的撤稿状态 | NOT_VERIFIED | 未联网核查 |
| 第三方核查 | NOT_VERIFIED | 仅有本仓本地复现，无独立第三方复算 |
| 不确定度区间校准 | NOT_VERIFIED | 只给出树间离散度与误差的相关性，未做共形预测等区间校准 |

## 字段与 RIA 判据对齐

| 判据 | 卡片字段 | 状态 |
| --- | --- | --- |
| `RIA-J-SHADOWDEF` | `shadow_definition` | declared |
| `RIA-J-METRICFLIP` | `metric_flip` | declared |
| `RIA-J-COUNTERFACTUAL` | `claims[0].synthetic_or_twin_control` | not_applicable |
| `RIA-J-REGSTATUS` | `regulatory` | not_applicable |
| `RIA-J-MODELTRANSPARENCY` | `model_transparency` | declared |
| `RIA-J-ANCHOR` | `anchors[]` | not_verified |
| `RIA-J-HEADLINE` | `claims[0].margin_ablation` | not_applicable |
| `RIA-J-BENCHLEAK` | `evaluation.leakage_screening` | declared |
| `RIA-J-ENDPOINT` | `claims[0].endpoint` | declared |
| `RIA-J-LICENSE` | `release` | declared |
| `RIA-J-WITHDRAWN` | `withdrawal` | not_verified |

期望 flags：`[]`（`python -m eval.card verify` 会用 ria-lint 复核）。
