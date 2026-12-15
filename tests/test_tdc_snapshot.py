"""tdc_snapshot.py 的测试：快照校验和、划分性质、基线确定性、联网抓取。

标记
----
* ``snapshot``：依赖已提交的 data/snapshots；快照缺失时 skip 并记 NOT_VERIFIED。
* ``network``：需要联网；无网络或上游不可达时 skip 并记 NOT_VERIFIED（不伪造数据、不静默失败）。
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
from rdkit import Chem
from rdkit.Chem.Scaffolds import MurckoScaffold

import tdc_snapshot as ts

pytestmark = pytest.mark.snapshot

SEED = ts.DEFAULT_SEED
FRAC = ts.DEFAULT_FRAC


def _read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype={ts.ENTITY_COL: str, "Drug_ID": str})


def _scaffolds(frame: pd.DataFrame) -> set[str]:
    out: set[str] = set()
    for smi in frame[ts.ENTITY_COL]:
        mol = Chem.MolFromSmiles(smi)
        if mol is None:
            continue
        out.add(MurckoScaffold.MurckoScaffoldSmiles(mol=mol, includeChirality=False))
    return out


def _require_upstream(url: str) -> None:
    """HTTP 层探活：不可达或非 200 一律 skip 并记 NOT_VERIFIED。"""
    import requests

    try:
        resp = requests.get(url, timeout=60, stream=True)
        status = resp.status_code
        resp.close()
    except Exception as exc:  # noqa: BLE001 - 网络异常一律按未验证处理
        pytest.skip(f"NOT_VERIFIED: 上游不可达 {url}（{type(exc).__name__}: {exc}）")
    if status != 200:
        pytest.skip(f"NOT_VERIFIED: 上游返回 HTTP {status}（{url}）")


def test_verify_snapshots_clean(snapshot_dir: Path):
    assert ts.verify_snapshots(snapshot_dir) == []


def test_snapshot_metadata_complete(snapshot_dir: Path):
    for name, spec in ts.DATASETS.items():
        meta = json.loads((snapshot_dir / f"{spec['slug']}.meta.json").read_text(encoding="utf-8"))
        assert meta["dataset"] == name
        assert meta["rows"] > 0
        assert meta["columns"] == ["Drug_ID", "Drug", "Y"]
        assert meta["snapshot"]["sha256"] == ts.sha256_file(snapshot_dir / f"{spec['slug']}.csv")
        assert meta["upstream"]["doi"] == ts.DATAVERSE_DOI
        assert meta["upstream"]["dataverse_file_id"] == spec["dataverse_file_id"]
        assert meta["upstream"]["served_md5"]
        assert meta["license"]["tdc_declared"] == spec["tdc_declared_license"]
        assert meta["license"]["dataverse_deposit"] == spec["dataverse_declared_license"]
        assert meta["references"]
        assert meta["tool_versions"]["pytdc"] == ts.PINNED_TDC_VERSION
        assert meta["tdc_version_mismatch"] is False


def test_scaffold_split_is_deterministic(snapshot_dir: Path):
    frame = _read_csv(snapshot_dir / "caco2_wang.csv")
    first = ts.scaffold_split(frame, seed=SEED, frac=FRAC)
    second = ts.scaffold_split(frame, seed=SEED, frac=FRAC)
    assert set(first) == {"train", "valid", "test"}
    for key in first:
        pd.testing.assert_frame_equal(first[key], second[key])


def test_scaffold_split_has_no_scaffold_leakage(snapshot_dir: Path):
    frame = _read_csv(snapshot_dir / "caco2_wang.csv")
    split = ts.scaffold_split(frame, seed=SEED, frac=FRAC)

    unparsed = sum(1 for smi in frame[ts.ENTITY_COL] if Chem.MolFromSmiles(smi) is None)
    assert sum(len(part) for part in split.values()) == len(frame) - unparsed

    keys = ["train", "valid", "test"]
    for i, left in enumerate(keys):
        for right in keys[i + 1:]:
            assert not (set(split[left][ts.ENTITY_COL]) & set(split[right][ts.ENTITY_COL])), (
                f"{left}/{right} 出现同一 SMILES"
            )
            assert not (_scaffolds(split[left]) & _scaffolds(split[right])), (
                f"{left}/{right} 出现同一骨架"
            )


def test_baseline_is_deterministic_and_complete(snapshot_dir: Path, tmp_path: Path):
    first = ts.run_baseline(snapshot_dir, tmp_path / "r1", seed=SEED, frac=FRAC, datasets=["Caco2_Wang"])
    second = ts.run_baseline(snapshot_dir, tmp_path / "r2", seed=SEED, frac=FRAC, datasets=["Caco2_Wang"])

    csv_a = tmp_path / "r1" / "admet_baseline_metrics.csv"
    csv_b = tmp_path / "r2" / "admet_baseline_metrics.csv"
    assert csv_a.read_bytes() == csv_b.read_bytes()

    frame = first[0]
    assert list(frame.columns) == ["dataset", "split", "model", "n", "mae", "rmse", "r2", "spearman"]
    assert len(frame) == 6  # 2 个划分 × 3 个模型
    assert set(frame["model"]) == {"mean", "median", "rf"}
    assert set(frame["split"]) == {"valid", "test"}

    info = first[1]
    assert info["config"]["seed"] == SEED
    assert info["config"]["frac"] == list(FRAC)
    assert info["config"]["morgan_radius"] == ts.MORGAN_RADIUS
    assert info["config"]["morgan_nbits"] == ts.MORGAN_NBITS
    assert info["datasets"][0]["dataset"] == "Caco2_Wang"
    assert info["datasets"][0]["h1_pass"] in (True, False)
    assert info["metrics_csv"]["sha256"] == ts.sha256_file(csv_a)

    md = (tmp_path / "r1" / "admet_baseline_metrics.md").read_text(encoding="utf-8")
    assert "| Caco2_Wang |" in md
    assert "H1" in md


@pytest.mark.network
def test_fetch_matches_committed_snapshot(network, snapshot_dir: Path, tmp_path: Path):
    import requests

    name = "Caco2_Wang"
    spec = ts.DATASETS[name]
    _require_upstream(ts.DATAVERSE_ACCESS_URL.format(file_id=spec["dataverse_file_id"]))

    try:
        meta = ts.fetch_dataset(name, tmp_path / "snap", tmp_path / "cache")
    except (requests.RequestException, OSError) as exc:
        pytest.skip(f"NOT_VERIFIED: 抓取失败（{type(exc).__name__}: {exc}）")

    committed = json.loads((snapshot_dir / f"{spec['slug']}.meta.json").read_text(encoding="utf-8"))
    assert meta["snapshot"]["sha256"] == committed["snapshot"]["sha256"]
    assert meta["rows"] == committed["rows"]
    assert meta["upstream"]["served_md5"] == committed["upstream"]["served_md5"]


@pytest.mark.network
def test_tdc_native_split_matches_snapshot_split(network, snapshot_dir: Path, tmp_path: Path):
    """用 PyTDC 自己的 get_split 复核本仓从快照 CSV 得到的划分。"""
    import requests

    name = "Caco2_Wang"
    spec = ts.DATASETS[name]
    _require_upstream(ts.DATAVERSE_ACCESS_URL.format(file_id=spec["dataverse_file_id"]))

    from tdc.single_pred import ADME

    try:
        data = ADME(name=name, path=str(tmp_path / "cache"))
        native = data.get_split(method="scaffold", seed=SEED, frac=list(FRAC))
    except (requests.RequestException, OSError) as exc:
        pytest.skip(f"NOT_VERIFIED: 抓取失败（{type(exc).__name__}: {exc}）")

    ours = ts.scaffold_split(_read_csv(snapshot_dir / f"{spec['slug']}.csv"), seed=SEED, frac=FRAC)
    for key in ("train", "valid", "test"):
        pd.testing.assert_frame_equal(native[key], ours[key], check_dtype=False)
