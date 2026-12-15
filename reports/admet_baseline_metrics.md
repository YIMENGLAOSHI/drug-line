# ADMET 基线指标表（脚本生成，禁止手改）

- 生成脚本：`src/tdc_snapshot.py baseline`
- split：TDC scaffold split，seed=42，frac=[0.7, 0.1, 0.2]
- 特征：Morgan FP radius=2，fpSize=2048
- 朴素模型：RandomForestRegressor(n_estimators=100, random_state=42, n_jobs=1)
- 主指标：MAE；预注册判据：MAE_rf ≤ 0.90 × MAE_mean（测试集）

| dataset | split | model | n | mae | rmse | r2 | spearman |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Caco2_Wang | valid | mean | 91 | 0.6544 | 0.7715 | -0.0087 | NaN |
| Caco2_Wang | valid | median | 91 | 0.6544 | 0.7938 | -0.0678 | NaN |
| Caco2_Wang | valid | rf | 91 | 0.4265 | 0.5349 | 0.5151 | 0.7560 |
| Caco2_Wang | test | mean | 182 | 0.5665 | 0.6968 | -0.0306 | NaN |
| Caco2_Wang | test | median | 182 | 0.5865 | 0.7299 | -0.1310 | NaN |
| Caco2_Wang | test | rf | 182 | 0.4321 | 0.5249 | 0.4152 | 0.6683 |
| Lipophilicity_AstraZeneca | valid | mean | 420 | 0.9368 | 1.1748 | -0.0001 | NaN |
| Lipophilicity_AstraZeneca | valid | median | 420 | 0.9209 | 1.1875 | -0.0217 | NaN |
| Lipophilicity_AstraZeneca | valid | rf | 420 | 0.6800 | 0.9084 | 0.4021 | 0.6409 |
| Lipophilicity_AstraZeneca | test | mean | 840 | 0.9920 | 1.2035 | -0.0282 | NaN |
| Lipophilicity_AstraZeneca | test | median | 840 | 0.9654 | 1.1875 | -0.0010 | NaN |
| Lipophilicity_AstraZeneca | test | rf | 840 | 0.7298 | 0.9327 | 0.3824 | 0.6094 |
| Solubility_AqSolDB | valid | mean | 998 | 2.4423 | 3.1113 | -0.2852 | NaN |
| Solubility_AqSolDB | valid | median | 998 | 2.5191 | 3.2258 | -0.3815 | NaN |
| Solubility_AqSolDB | valid | rf | 998 | 1.5876 | 2.0359 | 0.4497 | 0.7646 |
| Solubility_AqSolDB | test | mean | 1997 | 1.8889 | 2.4381 | -0.1290 | NaN |
| Solubility_AqSolDB | test | median | 1997 | 1.9498 | 2.5250 | -0.2108 | NaN |
| Solubility_AqSolDB | test | rf | 1997 | 1.3906 | 1.7695 | 0.4053 | 0.6258 |

## 预注册判据（测试集 MAE）

| dataset | MAE_mean | MAE_rf | 相对改善 | H1 |
| --- | --- | --- | --- | --- |
| Caco2_Wang | 0.5665 | 0.4321 | 23.73% | PASS |
| Lipophilicity_AstraZeneca | 0.9920 | 0.7298 | 26.43% | PASS |
| Solubility_AqSolDB | 1.8889 | 1.3906 | 26.38% | PASS |
