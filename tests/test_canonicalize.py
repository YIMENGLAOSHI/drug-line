"""canonicalize.py 的测试：已知值、确定性、manifest、CSV 输入。

已知值是用钉版 RDKit 2023.09.6 实算出来的；canonical SMILES 随 RDKit 版本变化，
因此这些断言同时也是「版本契约」的一部分——升级 RDKit 必须同步更新期望值并说明原因。
"""

from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

import pytest

import canonicalize as canon

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "src" / "canonicalize.py"

# (名称, 输入 SMILES, canonical SMILES, InChIKey, 分子式, 分子量)
KNOWN = [
    (
        "aspirin",
        "CC(=O)Oc1ccccc1C(=O)O",
        "CC(=O)Oc1ccccc1C(=O)O",
        "BSYNRYMUTXBXSQ-UHFFFAOYSA-N",
        "C9H8O4",
        180.159,
    ),
    (
        "caffeine",
        "Cn1cnc2c1c(=O)n(C)c(=O)n2C",
        "Cn1c(=O)c2c(ncn2C)n(C)c1=O",
        "RYYVLZVUVIJVGH-UHFFFAOYSA-N",
        "C8H10N4O2",
        194.194,
    ),
    ("ethanol", "CCO", "CCO", "LFQSCWFLJHTTHZ-UHFFFAOYSA-N", "C2H6O", 46.069),
    (
        "paracetamol",
        "CC(=O)Nc1ccc(O)cc1",
        "CC(=O)Nc1ccc(O)cc1",
        "RZVAJINKPMORJF-UHFFFAOYSA-N",
        "C8H9NO2",
        151.165,
    ),
    (
        "ibuprofen",
        "CC(C)Cc1ccc(cc1)C(C)C(=O)O",
        "CC(C)Cc1ccc(C(C)C(=O)O)cc1",
        "HEFNNWSXXWATRW-UHFFFAOYSA-N",
        "C13H18O2",
        206.285,
    ),
]


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )


@pytest.mark.parametrize("name,smiles,canonical,inchikey,formula,mol_wt", KNOWN)
def test_known_values(name, smiles, canonical, inchikey, formula, mol_wt):
    row = canon.canonicalize_smiles(smiles)
    assert row["status"] == "ok", name
    assert row["canonical_smiles"] == canonical
    assert row["inchikey"] == inchikey
    assert row["formula"] == formula
    assert row["mol_wt"] == pytest.approx(mol_wt, abs=1e-4)


def test_alternative_writing_maps_to_same_identity():
    """同一分子的不同写法必须得到同一 canonical SMILES 与 InChIKey。"""
    a = canon.canonicalize_smiles("CC(=O)Oc1ccccc1C(=O)O")
    b = canon.canonicalize_smiles("OC(=O)c1ccccc1OC(C)=O")
    assert b["status"] == "ok"
    assert b["canonical_smiles"] == a["canonical_smiles"]
    assert b["inchikey"] == a["inchikey"]


def test_invalid_smiles_is_marked_not_dropped():
    row = canon.canonicalize_smiles("not_a_smiles")
    assert row["status"] == "invalid"
    assert row["canonical_smiles"] == ""
    assert row["inchikey"] == ""
    assert row["error"]


def test_empty_smiles_is_marked():
    row = canon.canonicalize_smiles("   ")
    assert row["status"] == "invalid"
    assert "empty" in row["error"]


def test_mixture_keeps_all_components():
    """不做去盐/中和：多组分分子必须原样保留全部组分。"""
    row = canon.canonicalize_smiles("CC(=O)Oc1ccccc1C(=O)[O-].[Na+]")
    assert row["status"] == "ok"
    assert "." in row["canonical_smiles"]
    assert row["formula"] == "C9H7NaO4"


def test_function_is_deterministic():
    smiles = [item[1] for item in KNOWN]
    first = canon.canonicalize_rows(smiles)
    second = canon.canonicalize_rows(smiles)
    assert first == second


def test_cli_repeatable_bytes(tmp_path: Path):
    """同一输入重复运行：输出 CSV 与 manifest 逐字节一致。"""
    out = tmp_path / "out.csv"
    manifest = tmp_path / "out.manifest.json"
    args = ["--smiles", *[item[1] for item in KNOWN], "--out", str(out), "--manifest", str(manifest)]

    _run_cli(*args)
    first_csv = out.read_bytes()
    first_manifest = manifest.read_bytes()

    _run_cli(*args)
    assert out.read_bytes() == first_csv
    assert manifest.read_bytes() == first_manifest


def test_manifest_records_versions_and_checksums(tmp_path: Path):
    out = tmp_path / "out.csv"
    manifest_path = tmp_path / "out.manifest.json"
    _run_cli("--smiles", "CCO", "bad_smiles", "--out", str(out), "--manifest", str(manifest_path))

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["tool"] == "canonicalize"
    assert manifest["tool_versions"]["rdkit"]
    assert manifest["tool_versions"]["python"]
    assert manifest["output"]["sha256"] == canon.sha256_file(out)
    assert manifest["output"]["rows"] == 2
    assert manifest["counts"] == {"ok": 1, "invalid": 1, "error": 0}
    assert manifest["settings"]["standardization"] == "none"
    assert manifest["input"]["sha256"]

    with out.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["status"] for r in rows] == ["ok", "invalid"]
    assert rows[0]["inchikey"] == "LFQSCWFLJHTTHZ-UHFFFAOYSA-N"


def test_csv_input_preserves_order_and_passthrough(tmp_path: Path):
    src = tmp_path / "in.csv"
    src.write_text(
        "id,smiles,note\n"
        "a1,CCO,first\n"
        "a2,Cn1cnc2c1c(=O)n(C)c(=O)n2C,second\n"
        "a3,not_a_smiles,third\n",
        encoding="utf-8",
    )
    out = tmp_path / "out.csv"
    manifest_path = tmp_path / "out.manifest.json"
    _run_cli(
        "--csv", str(src),
        "--smiles-col", "smiles",
        "--passthrough",
        "--out", str(out),
        "--manifest", str(manifest_path),
    )

    with out.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == canon.OUTPUT_COLUMNS + ["id", "note"]
        rows = list(reader)

    assert [r["id"] for r in rows] == ["a1", "a2", "a3"]
    assert [r["note"] for r in rows] == ["first", "second", "third"]
    assert rows[1]["inchikey"] == "RYYVLZVUVIJVGH-UHFFFAOYSA-N"
    assert rows[2]["status"] == "invalid"

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["input"]["kind"] == "csv"
    assert manifest["input"]["sha256"] == canon.sha256_file(src)


def test_cli_requires_input(tmp_path: Path):
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(tmp_path / "x.csv")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 2
