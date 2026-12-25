#!/usr/bin/env python3
"""RIA 主张审计层：钉版 ria-lint → `lint --receipt` → `verify-receipt` → 断言预期 flags 与可复算回执。

流程
----
1. 断言 ria-lint 版本 == `claims/expected_flags.json` 里的钉版；
2. `ria-lint --json verify` 重算 bundled 图谱/判据镜像的 sha256，断言与说明书核验值一致；
3. `ria-lint --json lint --receipt claims/*.claim.json` 生成确定性回执（存在缺陷时退出码为 1）；
4. 再跑一次 lint，断言两次 `core_sha256` 完全一致（确定性）；
5. `ria-lint --json verify-receipt reports/ria_receipts.json` 重算回执 core 哈希并检查图谱/判据漂移；
6. 本进程内独立重算 `core_sha256`（不依赖 CLI 的校验路径）；
7. 断言每条记录的判据集合与 `claims/expected_flags.json` 完全一致。

边界：只判"披露 / 主张-证据一致性"，不判科学效果真伪；全程离线，不联网。

用法
----
    python tools/ria_check.py
    python tools/ria_check.py --claims claims --reports reports

退出码：0 全部断言通过；1 存在不一致；2 用法或调用错误。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
TOOL_NAME = "ria_check"
TOOL_VERSION = "1.0.0"
CLAIM_GLOB = "*.claim.json"
EXPECTATIONS_FILE = "expected_flags.json"
RECEIPTS_NAME = "ria_receipts.json"
AUDIT_NAME = "ria_audit.json"


class AuditError(RuntimeError):
    """ria-lint 调用失败或输出无法解析。"""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _run(args: Sequence[str], allowed: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        [sys.executable, "-m", "ria_lint", *args],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode not in allowed:
        raise AuditError(
            f"ria-lint {' '.join(args)} 退出码 {proc.returncode}：{(proc.stderr or proc.stdout).strip()[:400]}"
        )
    return proc


def run_cli_json(args: Sequence[str], allowed: tuple[int, ...] = (0,)) -> Any:
    proc = _run(args, allowed)
    out = proc.stdout.strip()
    if not out:
        raise AuditError(f"ria-lint {' '.join(args)} 没有输出")
    try:
        return json.loads(out)
    except json.JSONDecodeError as exc:
        raise AuditError(f"ria-lint {' '.join(args)} 输出不是 JSON：{exc}") from exc


def run_cli_text(args: Sequence[str]) -> str:
    return _run(args).stdout.strip()


def recompute_core_sha256(receipt: dict[str, Any]) -> str:
    """用 ria_lint.receipt.sha_obj 独立重算回执 core 哈希。"""
    from ria_lint import receipt as ria_receipt

    core = {k: v for k, v in receipt.items() if k != "core_sha256"}
    return ria_receipt.sha_obj(core)


def audit(claims_dir: Path, reports_dir: Path) -> tuple[dict[str, Any], list[str]]:
    problems: list[str] = []

    exp_path = claims_dir / EXPECTATIONS_FILE
    if not exp_path.exists():
        raise AuditError(f"缺少期望文件：{exp_path}")
    expectations = json.loads(exp_path.read_text(encoding="utf-8"))
    expected_provenance = expectations["provenance"]
    pinned_version = expectations["ria_lint_version"]
    expected_records: dict[str, list[str]] = expectations["records"]

    # 1. 版本钉死
    version = run_cli_text(["--version"])
    if version != pinned_version:
        problems.append(f"ria-lint 版本不符：期望 {pinned_version}，实际 {version}")

    # 2. 镜像完整性（离线重算 sha256）
    integrity = run_cli_json(["--json", "verify"])
    if not integrity.get("ok"):
        problems.append(f"ria-lint verify 未通过：{integrity.get('issues')}")
    for key in ("anchors_sha256", "criteria_sha256"):
        actual = integrity.get("anchors_actual" if key == "anchors_sha256" else "criteria_actual")
        if actual != expected_provenance[key]:
            problems.append(f"{key} 与说明书核验值不一致：期望 {expected_provenance[key]}，实际 {actual}")
    for key in ("node_count", "judgment_count"):
        if integrity.get(key) != expected_provenance[key]:
            problems.append(f"{key} 不一致：期望 {expected_provenance[key]}，实际 {integrity.get(key)}")

    # 3. 记录与期望一一对应
    files = sorted(claims_dir.glob(CLAIM_GLOB))
    if not files:
        problems.append(f"{claims_dir} 下没有 {CLAIM_GLOB}")
    names = {p.name for p in files}
    for missing in sorted(set(expected_records) - names):
        problems.append(f"期望文件缺少主张记录：{missing}")
    for extra in sorted(names - set(expected_records)):
        problems.append(f"主张记录缺少期望 flags：{extra}")

    arg_paths = [str(p) for p in files]

    # 4. lint --receipt（存在缺陷时退出码 1）
    lint_out = run_cli_json(["--json", "lint", "--receipt", *arg_paths], allowed=(0, 1))
    lint_out_again = run_cli_json(["--json", "lint", "--receipt", *arg_paths], allowed=(0, 1))

    reports_dir.mkdir(parents=True, exist_ok=True)
    receipts_path = reports_dir / RECEIPTS_NAME
    receipts_path.write_text(
        json.dumps(lint_out, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )

    # 5. verify-receipt（重算 core 哈希 + 图谱/判据漂移检查）
    verify_out = run_cli_json(["--json", "verify-receipt", str(receipts_path)], allowed=(0, 1))
    if not verify_out.get("ok"):
        problems.append(f"verify-receipt 未通过：{verify_out}")
    verified_by_id = {r.get("record_id"): r for r in verify_out.get("receipts", [])}

    records_report: list[dict[str, Any]] = []
    for path in files:
        key = str(path)
        entry = lint_out.get(key)
        if not entry or "receipt" not in entry:
            problems.append(f"{path.name}: lint 输出里没有回执")
            continue
        receipt = entry["receipt"]
        flags = sorted(f["judgment"] for f in receipt.get("flags", []))
        expected_flags = sorted(expected_records.get(path.name, []))
        if flags != expected_flags:
            problems.append(f"{path.name}: flags 不符，期望 {expected_flags}，实际 {flags}")

        recomputed = recompute_core_sha256(receipt)
        if recomputed != receipt.get("core_sha256"):
            problems.append(f"{path.name}: core_sha256 不可复算（回执 {receipt.get('core_sha256')}，重算 {recomputed}）")

        again = lint_out_again.get(key, {}).get("receipt", {})
        if again.get("core_sha256") != receipt.get("core_sha256"):
            problems.append(f"{path.name}: 两次 lint 的 core_sha256 不一致（不具确定性）")

        prov = receipt.get("provenance") or {}
        for key_prov in ("anchors_sha256", "criteria_sha256"):
            if prov.get(key_prov) != expected_provenance[key_prov]:
                problems.append(f"{path.name}: 回执 provenance.{key_prov} 与期望不一致")

        verified = verified_by_id.get(receipt.get("record_id"), {})
        if not verified.get("ok"):
            problems.append(f"{path.name}: verify-receipt 判定失败：{verified.get('issues')}")

        records_report.append(
            {
                "file": path.name,
                "record_id": receipt.get("record_id"),
                "product": receipt.get("product"),
                "record_sha256": sha256_file(path),
                "expected_flags": expected_flags,
                "actual_flags": flags,
                "flags_match": flags == expected_flags,
                "flag_count": receipt.get("flag_count"),
                "core_sha256": receipt.get("core_sha256"),
                "core_sha256_recomputed": recomputed,
                "core_sha256_reproducible": recomputed == receipt.get("core_sha256"),
                "deterministic": again.get("core_sha256") == receipt.get("core_sha256"),
                "verified_by_cli": bool(verified.get("ok")),
                "receipt": receipt,
            }
        )

    summary = {
        "tool": TOOL_NAME,
        "tool_version": TOOL_VERSION,
        "ria_lint_version": version,
        "ria_lint_version_pinned": pinned_version,
        "provenance_expected": expected_provenance,
        "provenance_actual": {
            "anchors_sha256": integrity.get("anchors_actual"),
            "criteria_sha256": integrity.get("criteria_actual"),
            "node_count": integrity.get("node_count"),
            "judgment_count": integrity.get("judgment_count"),
        },
        "integrity_ok": bool(integrity.get("ok")),
        "records": records_report,
        "verify_receipt_ok": bool(verify_out.get("ok")),
        "receipts_file": {"filename": receipts_path.name, "sha256": sha256_file(receipts_path)},
        "problems": problems,
        "ok": not problems,
        "boundary": "只判披露 / 主张-证据一致性，不判科学效果真伪；离线执行。",
    }
    audit_path = reports_dir / AUDIT_NAME
    audit_path.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return summary, problems


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="RIA 主张审计：lint --receipt + verify-receipt + 断言")
    parser.add_argument("--claims", type=Path, default=ROOT / "claims", help="主张记录目录")
    parser.add_argument("--reports", type=Path, default=ROOT / "reports", help="回执与审计报告输出目录")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary, problems = audit(args.claims, args.reports)
    except AuditError as exc:
        print(f"[{TOOL_NAME}] ERROR {exc}", file=sys.stderr)
        return 2

    for record in summary["records"]:
        print(
            f"[{TOOL_NAME}] {record['file']}: flags={record['flag_count']} "
            f"core_sha256={str(record['core_sha256'])[:16]} "
            f"flags_match={record['flags_match']} reproducible={record['core_sha256_reproducible']}"
        )
    if problems:
        for problem in problems:
            print(f"[{TOOL_NAME}] FAIL {problem}")
        return 1
    print(
        f"[{TOOL_NAME}] OK records={len(summary['records'])} "
        f"ria-lint={summary['ria_lint_version']} "
        f"anchors={str(summary['provenance_actual']['anchors_sha256'])[:12]} "
        f"criteria={str(summary['provenance_actual']['criteria_sha256'])[:12]}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
