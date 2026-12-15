"""评测审计：泄漏筛查（骨架/精确/规范 SMILES 重叠）、随机 vs scaffold 划分对照、残差与校准、相似度新颖子集。

全部离线计算，输入只有已提交的快照与钉版环境；算不出来的由调用方写 NOT_VERIFIED，这里不编数。
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Sequence

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import tdc_snapshot as ts  # noqa: E402  复用基线实现，保证与已提交指标表同一口径

from rdkit import Chem, DataStructs, RDLogger  # noqa: E402
from rdkit.Chem import rdFingerprintGenerator  # noqa: E402
from rdkit.Chem.Scaffolds import MurckoScaffold  # noqa: E402
from scipy.stats import spearmanr  # noqa: E402
from sklearn.ensemble import RandomForestRegressor  # noqa: E402

RDLogger.DisableLog("rdApp.*")

SCAFFOLD_DEFINITION = "RDKit MurckoScaffold.MurckoScaffoldSmiles(mol, includeChirality=False)"
NOVELTY_THRESHOLD = 0.3
N_CALIBRATION_BINS = 10


# --------------------------------------------------------------------------- 分子键


def canonical_smiles(smiles: str) -> str | None:
    mol = Chem.MolFromSmiles(smiles) if isinstance(smiles, str) else None
    if mol is None:
        return None
    return Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)


def scaffold_of(smiles: str) -> str | None:
    mol = Chem.MolFromSmiles(smiles) if isinstance(smiles, str) else None
    if mol is None:
        return None
    return MurckoScaffold.MurckoScaffoldSmiles(mol=mol, includeChirality=False)


def _keys(values: Sequence[str], fn) -> list[str]:
    out = []
    for value in values:
        key = fn(value)
        if key is not None:
            out.append(key)
    return out


# --------------------------------------------------------------------------- 泄漏筛查


def overlap_stats(train_smiles: Sequence[str], other_smiles: Sequence[str]) -> dict[str, Any]:
    """train 与另一个子集之间的重叠：精确 SMILES / canonical SMILES / 骨架（骨架级与分子级）。"""
    n_other = len(other_smiles)
    train_exact = set(train_smiles)
    other_exact = [s for s in other_smiles]
    exact_hits = sum(1 for s in other_exact if s in train_exact)

    train_canon = set(_keys(train_smiles, canonical_smiles))
    other_canon = _keys(other_smiles, canonical_smiles)
    canon_hits = sum(1 for key in other_canon if key in train_canon)

    train_scaffolds = set(_keys(train_smiles, scaffold_of))
    other_scaffolds = _keys(other_smiles, scaffold_of)
    scaffold_hits = sum(1 for key in other_scaffolds if key in train_scaffolds)
    other_scaffold_set = set(other_scaffolds)
    overlapping_scaffolds = other_scaffold_set & train_scaffolds

    def rate(hits: int, total: int) -> float | None:
        return round(hits / total, 6) if total else None

    return {
        "exact_smiles": {
            "n_other": n_other,
            "n_overlap": exact_hits,
            "rate": rate(exact_hits, n_other),
        },
        "canonical_smiles": {
            "n_other": len(other_canon),
            "n_overlap": canon_hits,
            "rate": rate(canon_hits, len(other_canon)),
        },
        "scaffold": {
            "scaffold_level": {
                "n_other_scaffolds": len(other_scaffold_set),
                "n_overlap": len(overlapping_scaffolds),
                "rate": rate(len(overlapping_scaffolds), len(other_scaffold_set)),
            },
            "molecule_level": {
                "n_other": len(other_scaffolds),
                "n_overlap": scaffold_hits,
                "rate": rate(scaffold_hits, len(other_scaffolds)),
            },
        },
    }


def leakage_audit(split: dict[str, pd.DataFrame]) -> dict[str, Any]:
    train = split["train"][ts.ENTITY_COL].tolist()
    return {
        "train_test": overlap_stats(train, split["test"][ts.ENTITY_COL].tolist()),
        "train_valid": overlap_stats(train, split["valid"][ts.ENTITY_COL].tolist()),
    }


# --------------------------------------------------------------------------- 划分与基线


def random_split(frame: pd.DataFrame, seed: int, frac: Sequence[float]) -> dict[str, pd.DataFrame]:
    from tdc.utils import create_fold

    return create_fold(frame, seed, list(frac))


def fit_baseline(train_df: pd.DataFrame) -> tuple[RandomForestRegressor, np.ndarray, int]:
    """与 src/tdc_snapshot.py 的基线完全同口径：只在 train 上拟合随机森林。"""
    X_train, y_train, bad_train = ts._split_matrix(train_df)
    model = RandomForestRegressor(**ts.RF_PARAMS)
    model.fit(X_train, y_train)
    return model, y_train, bad_train


def predict_split(
    model: RandomForestRegressor, y_train: np.ndarray, frame: pd.DataFrame
) -> tuple[np.ndarray, np.ndarray, dict[str, np.ndarray], int]:
    """在某个子集上给出均值/中位数零模型与随机森林的预测。"""
    X, y, bad = ts._split_matrix(frame)
    preds = {
        "mean": np.full(len(y), float(np.mean(y_train))),
        "median": np.full(len(y), float(np.median(y_train))),
        "rf": model.predict(X),
    }
    return X, y, preds, bad


def _round(value: float) -> float | None:
    return None if value is None or (isinstance(value, float) and np.isnan(value)) else round(float(value), 6)


def metrics_block(y_true: np.ndarray, preds: dict[str, np.ndarray]) -> dict[str, Any]:
    """与已提交指标表同口径的指标块（NaN → null，便于 JSON）。"""
    out: dict[str, Any] = {}
    for name, y_pred in preds.items():
        metrics = ts.evaluate(y_true, y_pred)
        out[name] = {
            "n": int(len(y_true)),
            "mae": _round(metrics["mae"]),
            "rmse": _round(metrics["rmse"]),
            "r2": _round(metrics["r2"]),
            "spearman": _round(metrics["spearman"]),
        }
    return out


def subset_metrics(y_true: np.ndarray, preds: dict[str, np.ndarray], mask: np.ndarray) -> dict[str, Any] | None:
    """对测试集子集重算指标；样本太少（< 2）时返回 None，不硬算。"""
    if int(np.sum(mask)) < 2:
        return None
    subset = {name: values[mask] for name, values in preds.items()}
    return metrics_block(y_true[mask], subset)


# --------------------------------------------------------------------------- 残差与校准


def residual_stats(y_true: np.ndarray, y_pred: np.ndarray) -> dict[str, Any]:
    resid = y_true - y_pred
    abs_resid = np.abs(resid)
    rmse = float(np.sqrt(np.mean(resid**2)))
    return {
        "n": int(len(y_true)),
        "mean": round(float(np.mean(resid)), 6),
        "std": round(float(np.std(resid, ddof=0)), 6),
        "median": round(float(np.median(resid)), 6),
        "iqr": round(float(np.percentile(resid, 75) - np.percentile(resid, 25)), 6),
        "mae": round(float(np.mean(abs_resid)), 6),
        "rmse": round(rmse, 6),
        "frac_abs_resid_gt_2rmse": round(float(np.mean(abs_resid > 2 * rmse)), 6),
        "spearman_pred_vs_abs_resid": _round(float(spearmanr(y_pred, abs_resid).statistic)),
    }


def binned_calibration(y_true: np.ndarray, y_pred: np.ndarray, n_bins: int = N_CALIBRATION_BINS) -> dict[str, Any]:
    """按预测值排序后等分箱，比较箱内均值预测与均值实测（回归任务的“校准”检查）。"""
    order = np.argsort(y_pred, kind="stable")
    bins: list[dict[str, Any]] = []
    for index, idx in enumerate(np.array_split(order, n_bins), start=1):
        if len(idx) == 0:
            continue
        mean_pred = float(np.mean(y_pred[idx]))
        mean_true = float(np.mean(y_true[idx]))
        bins.append(
            {
                "bin": index,
                "n": int(len(idx)),
                "mean_pred": round(mean_pred, 6),
                "mean_true": round(mean_true, 6),
                "gap": round(mean_true - mean_pred, 6),
                "mae": round(float(np.mean(np.abs(y_true[idx] - y_pred[idx]))), 6),
            }
        )
    gaps = [abs(b["gap"]) for b in bins]
    return {
        "n_bins": len(bins),
        "bins": bins,
        "max_abs_gap": round(max(gaps), 6) if gaps else None,
        "mean_abs_gap": round(float(np.mean(gaps)), 6) if gaps else None,
        "spearman_mean_pred_vs_mean_true": _round(
            float(spearmanr([b["mean_pred"] for b in bins], [b["mean_true"] for b in bins]).statistic)
        )
        if len(bins) >= 3
        else None,
    }


def uncertainty_spread(model: RandomForestRegressor, X_test: np.ndarray, y_true: np.ndarray) -> dict[str, Any]:
    """用森林树间离散度当作粗略不确定度，检查它与误差的关系（不是校准区间）。"""
    tree_preds = np.asarray([estimator.predict(X_test) for estimator in model.estimators_], dtype=float)
    mean_pred = tree_preds.mean(axis=0)
    spread = tree_preds.std(axis=0)
    abs_err = np.abs(y_true - mean_pred)
    lower = mean_pred - 1.96 * spread
    upper = mean_pred + 1.96 * spread
    coverage = float(np.mean((y_true >= lower) & (y_true <= upper)))
    return {
        "n_trees": int(tree_preds.shape[0]),
        "spread_mean": round(float(np.mean(spread)), 6),
        "spread_median": round(float(np.median(spread)), 6),
        "spearman_spread_vs_abs_error": _round(float(spearmanr(spread, abs_err).statistic)),
        "empirical_coverage_at_1p96_spread": round(coverage, 6),
        "note": "树间离散度不是校准区间；覆盖率与 0.95 的偏离说明该区间未经校准（可能过宽或过窄）",
    }


# --------------------------------------------------------------------------- 相似度新颖子集（OOD 代理）


def max_tanimoto_to_train(
    train_smiles: Sequence[str], other_smiles: Sequence[str]
) -> tuple[np.ndarray, list[int]]:
    """每个 other 分子到任一 train 分子的最大 Morgan Tanimoto；返回 (相似度, 解析失败下标)。"""
    generator = rdFingerprintGenerator.GetMorganGenerator(radius=ts.MORGAN_RADIUS, fpSize=ts.MORGAN_NBITS)
    train_fps = []
    for smiles in train_smiles:
        mol = Chem.MolFromSmiles(smiles) if isinstance(smiles, str) else None
        if mol is not None:
            train_fps.append(generator.GetFingerprint(mol))

    sims: list[float] = []
    bad: list[int] = []
    for index, smiles in enumerate(other_smiles):
        mol = Chem.MolFromSmiles(smiles) if isinstance(smiles, str) else None
        if mol is None:
            bad.append(index)
            sims.append(float("nan"))
            continue
        fp = generator.GetFingerprint(mol)
        sims.append(max(DataStructs.BulkTanimotoSimilarity(fp, train_fps)) if train_fps else float("nan"))
    return np.asarray(sims, dtype=float), bad


def novelty_report(
    train_df: pd.DataFrame,
    test_df: pd.DataFrame,
    y_test: np.ndarray,
    preds: dict[str, np.ndarray],
    threshold: float = NOVELTY_THRESHOLD,
) -> dict[str, Any]:
    """新颖子集：测试集中与任一训练分子最大 Tanimoto < threshold 的分子。"""
    sims, bad = max_tanimoto_to_train(
        train_df[ts.ENTITY_COL].tolist(), test_df[ts.ENTITY_COL].tolist()
    )
    valid = ~np.isnan(sims)
    mask = valid & (sims < threshold)
    n_valid = int(np.sum(valid))
    return {
        "definition": (
            f"测试集中与任一训练分子的最大 Morgan Tanimoto（radius={ts.MORGAN_RADIUS}, "
            f"fpSize={ts.MORGAN_NBITS}）< {threshold} 的分子"
        ),
        "threshold": threshold,
        "n_test": int(len(sims)),
        "n_unparsed": len(bad),
        "n_novel": int(np.sum(mask)),
        "novel_rate": round(float(np.sum(mask)) / n_valid, 6) if n_valid else None,
        "max_tanimoto_mean": round(float(np.mean(sims[valid])), 6) if n_valid else None,
        "max_tanimoto_median": round(float(np.median(sims[valid])), 6) if n_valid else None,
        "metrics_novel": subset_metrics(y_test, preds, mask),
        "metrics_rest": subset_metrics(y_test, preds, valid & ~mask),
        "small_sample_warning": bool(np.sum(mask) < 30),
    }
