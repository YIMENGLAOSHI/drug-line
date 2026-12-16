#!/usr/bin/env python3
"""TDC ADMET 数据快照 + TDC 标准 scaffold split + 零模型/朴素基线。

三个子命令
----------
fetch     联网抓取 PyTDC 数据集，写出规范化 CSV + meta JSON（含上游来源/许可/校验和）+ manifest
verify    离线重算已提交快照的 SHA256，并与 meta / manifest 交叉核对
baseline  离线读取快照，按 TDC 标准 scaffold split（固定种子）跑均值/中位数零模型与
          Morgan 指纹 + 随机森林，输出指标表与运行记录

约束
----
* 不伪造数据：抓取失败就报错退出，不写任何替代数据。
* 快照表体只由本脚本生成，禁止手工编辑。
* 抓取与划分都钉死 PyTDC 版本；版本不符默认拒绝运行（可用 --allow-version-mismatch 覆盖并记录偏离）。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import audit_chain as chain

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ACTOR = "agent:trae-code"
DEFAULT_AUTHORITY = "repo-owner-authorized-automation"

import numpy as np
import pandas as pd

TOOL_NAME = "tdc_snapshot"
TOOL_VERSION = "1.0.0"

PINNED_TDC_VERSION = "0.4.17"
DEFAULT_SEED = 42
DEFAULT_FRAC = (0.7, 0.1, 0.2)
ENTITY_COL = "Drug"
LABEL_COL = "Y"
MORGAN_RADIUS = 2
MORGAN_NBITS = 2048
RF_PARAMS = {"n_estimators": 100, "random_state": 42, "n_jobs": 1}
H1_RELATIVE_IMPROVEMENT = 0.10  # 预注册判据：MAE_rf <= (1 - 0.10) * MAE_mean

DATAVERSE_DOI = "doi:10.7910/DVN/21LKWG"
DATAVERSE_FILE_API = "https://dataverse.harvard.edu/api/files/{file_id}"
DATAVERSE_ACCESS_URL = "https://dataverse.harvard.edu/api/access/datafile/{file_id}"
TDC_ADME_PAGE = "https://tdcommons.ai/single_pred_tasks/adme/"

DATASETS: dict[str, dict[str, Any]] = {
    "Caco2_Wang": {
        "slug": "caco2_wang",
        "task": "regression",
        "target": "Caco-2 细胞有效渗透系数（log）",
        "dataverse_file_id": 4259569,
        "upstream_filename": "caco2_wang.tab",
        "tdc_page_declared_size": 906,
        "tdc_declared_license": "Not Specified. CC BY 4.0",
        "dataverse_declared_license": "CC0 1.0",
        "references": [
            "Wang NN et al. ADME Properties Evaluation in Drug Discovery: Prediction of Caco-2 Cell "
            "Permeability Using a Combination of NSGA-II and Boosting. J. Chem. Inf. Model. 2016, 56(4), 763-773.",
        ],
    },
    "Lipophilicity_AstraZeneca": {
        "slug": "lipophilicity_astrazeneca",
        "task": "regression",
        "target": "logD（pH 7.4）",
        "dataverse_file_id": 4259595,
        "upstream_filename": "lipophilicity_astrazeneca.tab",
        "tdc_page_declared_size": 4200,
        "tdc_declared_license": "Not Specified. CC BY 4.0",
        "dataverse_declared_license": "CC0 1.0",
        "references": [
            "AstraZeneca. Experimental in vitro DMPK and physicochemical data on a set of publicly "
            "disclosed compounds (2016). doi:10.6019/chembl3301361",
            "Wu Z. et al. MoleculeNet: a benchmark for molecular machine learning. Chem. Sci. 2018, 9, 513-530.",
        ],
    },
    "Solubility_AqSolDB": {
        "slug": "solubility_aqsoldb",
        "task": "regression",
        "target": "水溶解度 logS",
        "dataverse_file_id": 4259610,
        "upstream_filename": "solubility_aqsoldb.tab",
        "tdc_page_declared_size": 9982,
        "tdc_declared_license": "CC BY 4.0",
        "dataverse_declared_license": "CC0 1.0",
        "references": [
            "Sorkun M.C., Khetan A. & Er S. AqSolDB, a curated reference set of aqueous solubility and 2D "
            "descriptors for a diverse set of compounds. Sci. Data 6, 143 (2019).",
        ],
    },
}

UPSTREAM_MD5_NOTE = (
    "served_md5 是 TDC 实际下载到的字节（Dataverse 默认访问端点返回的 ingested .tab）；"
    "dataverse_declared_md5 是 Dataverse 文件元数据里声明的校验和，对应 original 格式文件"
    "（api/access/datafile/<id>?format=original），两者通常不同。"
)


# --------------------------------------------------------------------------- 基础工具


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def md5_file(path: str | Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def installed_tdc_version() -> str:
    import importlib.metadata as md

    try:
        return md.version("pytdc")
    except md.PackageNotFoundError:
        return "NOT_INSTALLED"


def _pinned_versions() -> dict[str, str]:
    """从 env/requirements.lock.txt 读取钉版版本（跨环境确定）。"""
    lock_path = ROOT / "env" / "requirements.lock.txt"
    result: dict[str, str] = {}
    if not lock_path.exists():
        return result
    _PKG_MAP = {
        "numpy": "numpy",
        "pandas": "pandas",
        "scikit-learn": "scikit-learn",
        "rdkit": "rdkit",
        "pytdc": "pytdc",
    }
    for line in lock_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "==" not in line:
            continue
        pkg, version = line.split("==", 1)
        pkg_lower = pkg.lower().replace("_", "-")
        for canon in _PKG_MAP:
            if canon == pkg_lower or canon.replace("-", "_") == pkg_lower:
                result[canon] = version.strip()
                break
    return result


def tool_versions() -> dict[str, str]:
    """返回声明的钉版版本（从 requirements.lock.txt 读取）。

    跨环境确定性：不依赖运行时 import 到的版本，因为 CI 与开发环境
    可能 Python 版本不同或部分包未安装。用钉版作为唯一事实源。
    """
    pinned = _pinned_versions()
    return {
        "python": platform.python_version(),
        "numpy": pinned.get("numpy", "UNKNOWN"),
        "pandas": pinned.get("pandas", "UNKNOWN"),
        "scikit-learn": pinned.get("scikit-learn", "UNKNOWN"),
        "rdkit": pinned.get("rdkit", "UNKNOWN"),
        "pytdc": pinned.get("pytdc", "UNKNOWN"),
    }


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _dataverse_file_metadata(file_id: int) -> dict[str, Any] | None:
    """尽力而为地读取 Dataverse 文件元数据；失败返回 None（不编造）。"""
    try:
        import requests

        resp = requests.get(DATAVERSE_FILE_API.format(file_id=file_id), timeout=60)
        resp.raise_for_status()
        data = resp.json().get("data", {})
        df = data.get("dataFile", {})
        return {
            "declared_md5": df.get("md5"),
            "ingested_filesize": df.get("filesize"),
            "ingested_content_type": df.get("contentType"),
            "original_file_name": df.get("originalFileName"),
            "original_file_format": df.get("originalFileFormat"),
            "original_file_size": df.get("originalFileSize"),
            "dataset_version_id": data.get("datasetVersionId"),
        }
    except Exception:  # noqa: BLE001 - 记录不到就留空，由 verify 提示
        return None


# --------------------------------------------------------------------------- fetch


def _artifact_path(path: Path) -> str:
    """链里的 artifact 用相对仓库根的路径（不在仓库内时退回绝对路径）。"""
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def fetch_dataset(
    name: str,
    out_dir: Path,
    cache_dir: Path,
    allow_version_mismatch: bool = False,
    actor: str = DEFAULT_ACTOR,
    authority: str = DEFAULT_AUTHORITY,
    chain_path: Path | None = None,
) -> dict[str, Any]:
    spec = DATASETS[name]
    actual = installed_tdc_version()
    if actual != PINNED_TDC_VERSION and not allow_version_mismatch:
        raise SystemExit(
            f"PyTDC 版本不符：预注册钉版 {PINNED_TDC_VERSION}，当前 {actual}。"
            "如确需继续，请加 --allow-version-mismatch（偏离会写入 meta JSON）。"
        )

    from tdc.single_pred import ADME

    cache_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    data = ADME(name=name, path=str(cache_dir))
    frame = data.get_data(format="df")

    csv_path = out_dir / f"{spec['slug']}.csv"
    frame.to_csv(csv_path, index=False, lineterminator="\n", encoding="utf-8")

    raw_path = cache_dir / spec["upstream_filename"]
    served_md5 = md5_file(raw_path) if raw_path.exists() else None
    dataverse_meta = _dataverse_file_metadata(spec["dataverse_file_id"])

    meta: dict[str, Any] = {
        "dataset": name,
        "slug": spec["slug"],
        "task": spec["task"],
        "target": spec["target"],
        "columns": list(frame.columns),
        "rows": int(len(frame)),
        "tdc_page_declared_size": spec["tdc_page_declared_size"],
        "size_matches_tdc_page": int(len(frame)) == spec["tdc_page_declared_size"],
        "snapshot": {
            "filename": csv_path.name,
            "sha256": sha256_file(csv_path),
            "bytes": csv_path.stat().st_size,
        },
        "upstream": {
            "repository": "Harvard Dataverse",
            "doi": DATAVERSE_DOI,
            "dataverse_file_id": spec["dataverse_file_id"],
            "access_url": DATAVERSE_ACCESS_URL.format(file_id=spec["dataverse_file_id"]),
            "filename": spec["upstream_filename"],
            "served_md5": served_md5,
            "dataverse_declared_md5": (dataverse_meta or {}).get("declared_md5"),
            "dataverse_metadata": dataverse_meta,
            "md5_note": UPSTREAM_MD5_NOTE,
        },
        "license": {
            "tdc_page": TDC_ADME_PAGE,
            "tdc_declared": spec["tdc_declared_license"],
            "dataverse_deposit": spec["dataverse_declared_license"],
            "note": (
                "TDC 页面写明 'Not Specified' 的数据集表示原始作者未声明许可，TDC 以 CC BY 4.0 分发；"
                "引用与再分发前请自行确认。"
            ),
        },
        "references": spec["references"],
        "tool_versions": tool_versions(),
        "tdc_version_pinned": PINNED_TDC_VERSION,
        "tdc_version_mismatch": actual != PINNED_TDC_VERSION,
        "retrieved_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    _write_json(out_dir / f"{spec['slug']}.meta.json", meta)

    if chain_path is not None:
        inputs: dict[str, str] = {}
        if raw_path.exists():
            inputs[f"cache/{spec['upstream_filename']}"] = sha256_file(raw_path)
        chain.append(
            chain_path,
            action="create",
            actor=actor,
            authority=authority,
            artifact=_artifact_path(csv_path),
            input_sha256=inputs,
            output_sha256={
                _artifact_path(csv_path): meta["snapshot"]["sha256"],
                _artifact_path(out_dir / f"{spec['slug']}.meta.json"): sha256_file(
                    out_dir / f"{spec['slug']}.meta.json"
                ),
            },
            at=meta["retrieved_utc"],
            note=f"TDC 抓取；上游 served md5={served_md5}",
        )
    return meta


def write_manifest(out_dir: Path, metas: Sequence[dict[str, Any]]) -> dict[str, Any]:
    manifest = {
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "tool_versions": tool_versions(),
        "snapshots": [
            {
                "dataset": m["dataset"],
                "slug": m["slug"],
                "filename": m["snapshot"]["filename"],
                "sha256": m["snapshot"]["sha256"],
                "rows": m["rows"],
                "meta": f"{m['slug']}.meta.json",
            }
            for m in sorted(metas, key=lambda m: m["slug"])
        ],
    }
    _write_json(out_dir / "manifest.json", manifest)
    return manifest


def cmd_fetch(args: argparse.Namespace) -> int:
    out_dir = Path(args.out)
    cache_dir = Path(args.cache)
    names = args.datasets or list(DATASETS)
    metas = []
    for name in names:
        if name not in DATASETS:
            raise SystemExit(f"未知数据集 {name!r}；可选：{list(DATASETS)}")
        meta = fetch_dataset(
            name,
            out_dir,
            cache_dir,
            allow_version_mismatch=args.allow_version_mismatch,
            actor=args.actor,
            authority=args.authority,
            chain_path=args.chain,
        )
        metas.append(meta)
        print(
            f"[fetch] {name}: rows={meta['rows']} sha256={meta['snapshot']['sha256']} "
            f"upstream_md5={meta['upstream']['served_md5']}"
        )
    # manifest 汇总 out_dir 下全部 meta（保留未在本次抓取列表中的历史快照）
    existing = {}
    for meta_path in sorted(out_dir.glob("*.meta.json")):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            existing[meta["slug"]] = meta
        except Exception:  # noqa: BLE001
            continue
    for meta in metas:
        existing[meta["slug"]] = meta
    write_manifest(out_dir, list(existing.values()))
    return 0


# --------------------------------------------------------------------------- verify


REQUIRED_META_FIELDS = ("dataset", "slug", "rows", "snapshot", "upstream", "license", "tool_versions")


def verify_snapshots(out_dir: Path) -> list[str]:
    problems: list[str] = []
    metas: dict[str, dict[str, Any]] = {}
    for meta_path in sorted(out_dir.glob("*.meta.json")):
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{meta_path.name}: meta JSON 无法解析（{exc}）")
            continue
        metas[meta.get("slug", meta_path.stem)] = meta

    if not metas:
        problems.append(f"{out_dir}: 没有任何 *.meta.json 快照元数据")

    for slug, meta in sorted(metas.items()):
        for field in REQUIRED_META_FIELDS:
            if field not in meta:
                problems.append(f"{slug}: meta 缺少字段 {field}")
        csv_path = out_dir / f"{slug}.csv"
        if not csv_path.exists():
            problems.append(f"{slug}: 缺少快照文件 {csv_path.name}")
            continue
        actual = sha256_file(csv_path)
        expected = meta.get("snapshot", {}).get("sha256")
        if actual != expected:
            problems.append(f"{slug}: SHA256 不一致（meta={expected}，实际={actual}）")
        upstream = meta.get("upstream", {})
        for field in ("doi", "dataverse_file_id", "access_url"):
            if not upstream.get(field):
                problems.append(f"{slug}: upstream 缺少 {field}")
        lic = meta.get("license", {})
        for field in ("tdc_declared", "dataverse_deposit"):
            if not lic.get(field):
                problems.append(f"{slug}: license 缺少 {field}")

    manifest_path = out_dir / "manifest.json"
    if not manifest_path.exists():
        problems.append("缺少 manifest.json")
    else:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        listed = {entry["slug"]: entry for entry in manifest.get("snapshots", [])}
        for slug, meta in sorted(metas.items()):
            entry = listed.get(slug)
            if entry is None:
                problems.append(f"{slug}: manifest 未收录")
                continue
            if entry.get("sha256") != meta.get("snapshot", {}).get("sha256"):
                problems.append(f"{slug}: manifest 与 meta 的 SHA256 不一致")
        for slug in sorted(set(listed) - set(metas)):
            problems.append(f"{slug}: manifest 收录但缺少 meta JSON")
    return problems


def cmd_verify(args: argparse.Namespace) -> int:
    problems = verify_snapshots(Path(args.out))
    if problems:
        for p in problems:
            print(f"[verify] FAIL {p}")
        return 1
    print(f"[verify] OK {args.out}")
    return 0


# --------------------------------------------------------------------------- baseline


def load_snapshot(out_dir: Path, slug: str) -> tuple[pd.DataFrame, dict[str, Any]]:
    meta = json.loads((out_dir / f"{slug}.meta.json").read_text(encoding="utf-8"))
    frame = pd.read_csv(out_dir / f"{slug}.csv", dtype={ENTITY_COL: str, "Drug_ID": str})
    return frame, meta


def scaffold_split(frame: pd.DataFrame, seed: int, frac: Sequence[float]) -> dict[str, pd.DataFrame]:
    """TDC 标准 scaffold split（固定种子），直接调用 PyTDC 实现。"""
    from tdc.utils import create_scaffold_split

    return create_scaffold_split(frame, seed=seed, frac=list(frac), entity=ENTITY_COL)


def morgan_features(smiles: Sequence[str]) -> tuple[np.ndarray, list[int]]:
    """Morgan 指纹矩阵；返回 (X, 解析失败的下标列表)。"""
    from rdkit import Chem, RDLogger
    from rdkit.Chem import rdFingerprintGenerator

    RDLogger.DisableLog("rdApp.*")
    gen = rdFingerprintGenerator.GetMorganGenerator(radius=MORGAN_RADIUS, fpSize=MORGAN_NBITS)
    rows: list[np.ndarray] = []
    bad: list[int] = []
    for idx, smi in enumerate(smiles):
        mol = Chem.MolFromSmiles(smi) if isinstance(smi, str) else None
        if mol is None:
            bad.append(idx)
            continue
        rows.append(gen.GetFingerprintAsNumPy(mol))
    if not rows:
        return np.zeros((0, MORGAN_NBITS), dtype=np.uint8), bad
    return np.asarray(rows, dtype=np.float32), bad


def evaluate(y_true: Sequence[float], y_pred: Sequence[float]) -> dict[str, float]:
    from scipy.stats import spearmanr
    from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score

    yt = np.asarray(y_true, dtype=float)
    yp = np.asarray(y_pred, dtype=float)
    metrics = {
        "mae": float(mean_absolute_error(yt, yp)),
        "rmse": float(np.sqrt(mean_squared_error(yt, yp))),
        "r2": float(r2_score(yt, yp)),
    }
    if np.allclose(yp, yp[0]):
        metrics["spearman"] = float("nan")  # 常数预测器：秩相关无定义
    else:
        metrics["spearman"] = float(spearmanr(yt, yp).statistic)
    return metrics


def _split_matrix(df: pd.DataFrame) -> tuple[np.ndarray, np.ndarray, int]:
    X, bad = morgan_features(df[ENTITY_COL].tolist())
    keep = np.ones(len(df), dtype=bool)
    if bad:
        keep[bad] = False
    y = df[LABEL_COL].to_numpy(dtype=float)[keep]
    return X, y, len(bad)


def run_baseline(
    out_dir: Path,
    reports_dir: Path,
    seed: int = DEFAULT_SEED,
    frac: Sequence[float] = DEFAULT_FRAC,
    datasets: Sequence[str] | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    from sklearn.ensemble import RandomForestRegressor

    names = list(datasets) if datasets else list(DATASETS)
    metric_rows: list[dict[str, Any]] = []
    run_datasets: list[dict[str, Any]] = []

    for name in names:
        spec = DATASETS[name]
        slug = spec["slug"]
        frame, meta = load_snapshot(out_dir, slug)
        split = scaffold_split(frame, seed=seed, frac=frac)

        X_train, y_train, bad_train = _split_matrix(split["train"])
        X_valid, y_valid, bad_valid = _split_matrix(split["valid"])
        X_test, y_test, bad_test = _split_matrix(split["test"])

        model = RandomForestRegressor(**RF_PARAMS)
        model.fit(X_train, y_train)

        predictors = {
            "mean": np.full(len(y_test), float(np.mean(y_train))),
            "median": np.full(len(y_test), float(np.median(y_train))),
            "rf": model.predict(X_test),
        }
        valid_predictors = {
            "mean": np.full(len(y_valid), float(np.mean(y_train))),
            "median": np.full(len(y_valid), float(np.median(y_train))),
            "rf": model.predict(X_valid),
        }

        for split_name, y_true, preds in (("valid", y_valid, valid_predictors), ("test", y_test, predictors)):
            for model_name, y_pred in preds.items():
                metrics = evaluate(y_true, y_pred)
                metric_rows.append(
                    {
                        "dataset": name,
                        "split": split_name,
                        "model": model_name,
                        "n": int(len(y_true)),
                        **{k: round(v, 6) if not np.isnan(v) else float("nan") for k, v in metrics.items()},
                    }
                )

        test_mae = {r["model"]: r["mae"] for r in metric_rows if r["dataset"] == name and r["split"] == "test"}
        mae_mean = test_mae["mean"]
        mae_rf = test_mae["rf"]
        relative_improvement = 1.0 - mae_rf / mae_mean
        h1_pass = mae_rf <= (1.0 - H1_RELATIVE_IMPROVEMENT) * mae_mean

        run_datasets.append(
            {
                "dataset": name,
                "slug": slug,
                "snapshot_sha256": meta["snapshot"]["sha256"],
                "rows": int(len(frame)),
                "split_sizes": {k: int(len(v)) for k, v in split.items()},
                "unparsed_in_split": {"train": bad_train, "valid": bad_valid, "test": bad_test},
                "assigned_rows": int(sum(len(v) for v in split.values())),
                "test_mae_mean": round(mae_mean, 6),
                "test_mae_rf": round(mae_rf, 6),
                "relative_improvement": round(relative_improvement, 6),
                "h1_pass": bool(h1_pass),
                "outcome": "SUPPORTED" if h1_pass else "NOT_SUPPORTED",
            }
        )

    metrics_frame = pd.DataFrame(metric_rows)

    reports_dir.mkdir(parents=True, exist_ok=True)
    metrics_csv = reports_dir / "admet_baseline_metrics.csv"
    metrics_frame.to_csv(metrics_csv, index=False, lineterminator="\n", encoding="utf-8")

    md_lines = [
        "# ADMET 基线指标表（脚本生成，禁止手改）",
        "",
        f"- 生成脚本：`src/{TOOL_NAME}.py baseline`",
        f"- split：TDC scaffold split，seed={seed}，frac={list(frac)}",
        f"- 特征：Morgan FP radius={MORGAN_RADIUS}，fpSize={MORGAN_NBITS}",
        f"- 朴素模型：RandomForestRegressor({', '.join(f'{k}={v}' for k, v in RF_PARAMS.items())})",
        f"- 主指标：MAE；预注册判据：MAE_rf ≤ {1 - H1_RELATIVE_IMPROVEMENT:.2f} × MAE_mean（测试集）",
        "",
        "| dataset | split | model | n | mae | rmse | r2 | spearman |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in metric_rows:
        spearman = "NaN" if np.isnan(row["spearman"]) else f"{row['spearman']:.4f}"
        md_lines.append(
            f"| {row['dataset']} | {row['split']} | {row['model']} | {row['n']} | "
            f"{row['mae']:.4f} | {row['rmse']:.4f} | {row['r2']:.4f} | {spearman} |"
        )
    md_lines += [
        "",
        "## 预注册判据（测试集 MAE）",
        "",
        "| dataset | MAE_mean | MAE_rf | 相对改善 | H1 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for d in run_datasets:
        md_lines.append(
            f"| {d['dataset']} | {d['test_mae_mean']:.4f} | {d['test_mae_rf']:.4f} | "
            f"{d['relative_improvement'] * 100:.2f}% | {'PASS' if d['h1_pass'] else 'FAIL'} |"
        )
    md_lines.append("")
    (reports_dir / "admet_baseline_metrics.md").write_text("\n".join(md_lines), encoding="utf-8")

    run_info = {
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "tool_versions": tool_versions(),
        "config": {
            "split": "tdc.utils.create_scaffold_split",
            "seed": seed,
            "frac": list(frac),
            "entity_col": ENTITY_COL,
            "label_col": LABEL_COL,
            "morgan_radius": MORGAN_RADIUS,
            "morgan_nbits": MORGAN_NBITS,
            "rf_params": RF_PARAMS,
            "h1_relative_improvement": H1_RELATIVE_IMPROVEMENT,
        },
        "datasets": run_datasets,
        "metrics_csv": {
            "filename": metrics_csv.name,
            "sha256": sha256_file(metrics_csv),
            "rows": int(len(metrics_frame)),
        },
        "all_h1_pass": all(d["h1_pass"] for d in run_datasets),
        "evidence_level": "L1 可复算" + ("；L2 零模型对照（见 datasets[].h1_pass）" if run_datasets else ""),
    }
    _write_json(reports_dir / "admet_baseline_run.json", run_info)
    return metrics_frame, run_info


def cmd_baseline(args: argparse.Namespace) -> int:
    frame, run_info = run_baseline(
        Path(args.out),
        Path(args.reports),
        seed=args.seed,
        frac=tuple(args.frac),
        datasets=args.datasets,
    )
    for d in run_info["datasets"]:
        print(
            f"[baseline] {d['dataset']}: MAE_mean={d['test_mae_mean']:.4f} "
            f"MAE_rf={d['test_mae_rf']:.4f} 改善={d['relative_improvement'] * 100:.2f}% "
            f"H1={'PASS' if d['h1_pass'] else 'FAIL'}"
        )
    print(f"[baseline] 指标表行数={len(frame)} -> {args.reports}")
    return 0


# --------------------------------------------------------------------------- CLI


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="TDC ADMET 快照与基线")
    sub = parser.add_subparsers(dest="command", required=True)

    p_fetch = sub.add_parser("fetch", help="联网抓取快照（需要网络）")
    p_fetch.add_argument("--out", default="data/snapshots", help="快照输出目录")
    p_fetch.add_argument("--cache", default=".cache/tdc", help="TDC 原始文件缓存目录（不提交）")
    p_fetch.add_argument("--datasets", nargs="*", default=None, help="默认抓取全部三个数据集")
    p_fetch.add_argument("--allow-version-mismatch", action="store_true", help="允许 PyTDC 版本偏离钉版")
    p_fetch.add_argument("--actor", default=DEFAULT_ACTOR, help="写入哈希链的操作者标识")
    p_fetch.add_argument("--authority", default=DEFAULT_AUTHORITY, help="写入哈希链的权限依据")
    p_fetch.add_argument(
        "--chain",
        type=Path,
        default=chain.DEFAULT_CHAIN,
        help="追加式哈希链 JSONL 路径（默认 compliance/chain.jsonl）",
    )
    p_fetch.set_defaults(func=cmd_fetch)

    p_verify = sub.add_parser("verify", help="离线校验快照 SHA256")
    p_verify.add_argument("--out", default="data/snapshots")
    p_verify.set_defaults(func=cmd_verify)

    p_base = sub.add_parser("baseline", help="离线跑 scaffold split + 零模型/朴素基线")
    p_base.add_argument("--out", default="data/snapshots")
    p_base.add_argument("--reports", default="reports")
    p_base.add_argument("--seed", type=int, default=DEFAULT_SEED)
    p_base.add_argument("--frac", type=float, nargs=3, default=list(DEFAULT_FRAC))
    p_base.add_argument("--datasets", nargs="*", default=None)
    p_base.set_defaults(func=cmd_baseline)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
