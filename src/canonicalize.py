#!/usr/bin/env python3
"""分子规范化：SMILES/CSV -> canonical SMILES + InChIKey + 分子式 + 分子量。

设计约束
--------
* 只做 RDKit canonical 化，**不做任何化学标准化**（不去盐、不中和电荷、不做互变异构化），
  保留输入分子的化学身份；规范化结果随 RDKit 版本变化，因此 RDKit 版本是契约的一部分。
* 同一输入重复运行，输出 CSV 与 manifest 逐字节一致（manifest 不含时间戳）。
* 输出文件与 manifest 都带 SHA256，manifest 记录工具版本与运行环境版本。

用法
----
    python src/canonicalize.py --smiles "CCO" "CC(=O)Oc1ccccc1C(=O)O" --out out.csv
    python src/canonicalize.py --csv in.csv --smiles-col smiles --out out.csv --passthrough
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
from pathlib import Path
from typing import Any, Iterable, Sequence

import pandas as pd
from rdkit import Chem
from rdkit import rdBase
from rdkit.Chem import Descriptors, rdMolDescriptors
from rdkit.Chem.inchi import MolToInchiKey

TOOL_NAME = "canonicalize"
TOOL_VERSION = "1.0.0"

OUTPUT_COLUMNS = [
    "input_smiles",
    "canonical_smiles",
    "inchikey",
    "formula",
    "mol_wt",
    "status",
    "error",
]

SETTINGS = {
    "isomeric_smiles": True,
    "standardization": "none",
    "mol_wt": "RDKit Descriptors.MolWt (average atomic weights), rounded to 4 decimals",
    "inchikey": "RDKit MolToInchiKey",
}


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def tool_versions() -> dict[str, str]:
    return {
        "python": platform.python_version(),
        "rdkit": rdBase.rdkitVersion,
        "pandas": pd.__version__,
    }


def canonicalize_smiles(smiles: str) -> dict[str, Any]:
    """把一条 SMILES 规范化为固定字段的字典。

    status 取值：``ok`` / ``invalid``（RDKit 无法解析）/ ``error``（解析成功但派生量失败）。
    """
    row: dict[str, Any] = {
        "input_smiles": smiles,
        "canonical_smiles": "",
        "inchikey": "",
        "formula": "",
        "mol_wt": "",
        "status": "ok",
        "error": "",
    }
    if not isinstance(smiles, str) or not smiles.strip():
        row["status"] = "invalid"
        row["error"] = "empty SMILES"
        return row

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        row["status"] = "invalid"
        row["error"] = "RDKit failed to parse SMILES"
        return row

    try:
        row["canonical_smiles"] = Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)
        row["inchikey"] = MolToInchiKey(mol)
        row["formula"] = rdMolDescriptors.CalcMolFormula(mol)
        row["mol_wt"] = round(float(Descriptors.MolWt(mol)), 4)
    except Exception as exc:  # noqa: BLE001 - 记录失败原因，不中断整批
        row["status"] = "error"
        row["error"] = f"{type(exc).__name__}: {exc}"
        return row

    if not row["inchikey"]:
        row["status"] = "error"
        row["error"] = "InChIKey generation returned an empty string"
    return row


def canonicalize_rows(smiles_list: Iterable[str]) -> list[dict[str, Any]]:
    return [canonicalize_smiles(s) for s in smiles_list]


def _counts(rows: Sequence[dict[str, Any]]) -> dict[str, int]:
    counts = {"ok": 0, "invalid": 0, "error": 0}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return counts


def write_outputs(
    rows: Sequence[dict[str, Any]],
    out_path: str | Path,
    manifest_path: str | Path,
    input_info: dict[str, Any],
    extra_columns: Sequence[str] = (),
) -> dict[str, Any]:
    """写出结果 CSV 与 manifest，返回 manifest 字典。"""
    out_path = Path(out_path)
    manifest_path = Path(manifest_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    columns = list(OUTPUT_COLUMNS) + [c for c in extra_columns if c not in OUTPUT_COLUMNS]
    frame = pd.DataFrame(list(rows), columns=OUTPUT_COLUMNS)
    if extra_columns:
        for col in extra_columns:
            if col not in frame.columns:
                frame[col] = [row.get(col, "") for row in rows]
        frame = frame[columns]

    frame.to_csv(out_path, index=False, lineterminator="\n", encoding="utf-8")

    manifest = {
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "tool_versions": tool_versions(),
        "settings": SETTINGS,
        "input": input_info,
        "output": {
            "path": str(out_path),
            "sha256": sha256_file(out_path),
            "rows": int(len(frame)),
            "columns": columns,
        },
        "counts": _counts(rows),
    }
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest


def _read_csv_inputs(path: Path, smiles_col: str) -> tuple[list[str], list[dict[str, str]], list[str]]:
    frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    if smiles_col not in frame.columns:
        raise SystemExit(f"输入 CSV 缺少列 {smiles_col!r}；实际列：{list(frame.columns)}")
    smiles = frame[smiles_col].tolist()
    passthrough_cols = [c for c in frame.columns if c != smiles_col]
    passthrough = frame[passthrough_cols].to_dict(orient="records") if passthrough_cols else []
    return smiles, passthrough, passthrough_cols


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="SMILES/CSV -> canonical SMILES + InChIKey + 分子式 + 分子量")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--smiles", nargs="+", help="直接给出若干 SMILES 字符串")
    src.add_argument("--csv", type=Path, help="输入 CSV 路径")
    parser.add_argument("--smiles-col", default="smiles", help="CSV 中 SMILES 所在列名（默认 smiles）")
    parser.add_argument("--out", type=Path, required=True, help="输出 CSV 路径")
    parser.add_argument("--manifest", type=Path, default=None, help="manifest JSON 路径（默认 <out>.manifest.json）")
    parser.add_argument(
        "--passthrough",
        action="store_true",
        help="把输入 CSV 中除 SMILES 列以外的列原样附加到输出",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    manifest_path = args.manifest or Path(str(args.out) + ".manifest.json")

    extra_columns: list[str] = []
    if args.csv is not None:
        smiles, passthrough, passthrough_cols = _read_csv_inputs(args.csv, args.smiles_col)
        input_info = {
            "kind": "csv",
            "path": str(args.csv),
            "sha256": sha256_file(args.csv),
            "rows": len(smiles),
            "smiles_col": args.smiles_col,
        }
    else:
        smiles = list(args.smiles)
        passthrough = []
        input_info = {
            "kind": "smiles_args",
            "rows": len(smiles),
            "sha256": sha256_bytes("\n".join(smiles).encode("utf-8")),
        }

    rows = canonicalize_rows(smiles)
    if args.passthrough and passthrough:
        for row, extra in zip(rows, passthrough):
            row.update(extra)
        extra_columns = passthrough_cols

    manifest = write_outputs(rows, args.out, manifest_path, input_info, extra_columns)
    counts = manifest["counts"]
    print(
        f"[{TOOL_NAME}] rows={manifest['output']['rows']} ok={counts['ok']} "
        f"invalid={counts['invalid']} error={counts['error']} sha256={manifest['output']['sha256']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
