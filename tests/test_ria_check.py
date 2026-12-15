"""RIA 主张审计层测试：钉版、镜像哈希、预期 flags、回执可复算与确定性、正控/负控。

ria-lint 全程离线，本文件不需要网络标记。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import ria_check  # noqa: E402

CLAIMS = ROOT / "claims"
EXPECTED = json.loads((CLAIMS / "expected_flags.json").read_text(encoding="utf-8"))


def _claim_files() -> list[Path]:
    return sorted(CLAIMS.glob("*.claim.json"))


def _fully_declared_record() -> dict:
    """正控：所有披露项齐全、锚点已核验 → 不应产生任何缺陷。"""
    return {
        "id": "TEST-FULLY-DECLARED",
        "product": "正控记录（测试用，非真实主张）",
        "release": {"claims_open": True, "code_url": "https://example.com/code", "license": "MIT"},
        "evaluation": {"leakage_screening": {"declared": True}},
        "claims": [
            {
                "text": "已声明的标题",
                "headline": True,
                "public_benchmark_avg": {"n_benchmarks": 3, "score": 0.5},
                "margin_ablation": {
                    "avg_margin": 0.1,
                    "ablations": [{"remove": "任务组 A", "margin": 0.02}],
                    "decomposition_declared_in_headline": True,
                },
                "superior_to_humans": True,
                "endpoint": {"type": "surrogate", "measure": "替代测量", "surrogate_declared": True},
                "synthetic_or_twin_control": True,
                "control_design_declared": True,
            }
        ],
        "model_transparency": {
            "model_drives_claim": True,
            "spec_reproducible": True,
            "third_party_check": False,
        },
        "regulatory": {"claims_qualified": True, "status_declared": True, "actual_status": "draft"},
        "shadow_definition": {"present": True, "declared": True, "note": "已声明替身"},
        "metric_flip": {"claimed_metric": "MAE", "actual_metric": "RMSE", "declared": True},
        "withdrawal": {"retracted": True, "disclosed": True, "reason": "已标注撤稿"},
        "anchors": [
            {"kind": "url", "value": "已核验锚点", "url": "https://example.com/a", "verified": True}
        ],
    }


def test_ria_lint_version_is_pinned():
    assert ria_check.run_cli_text(["--version"]) == EXPECTED["ria_lint_version"] == "0.6.0"


def test_claims_are_marked_as_fictional_examples():
    for path in _claim_files():
        record = json.loads(path.read_text(encoding="utf-8"))
        assert record.get("example") is True, path.name
        assert record.get("example_note"), path.name


def test_examples_cover_all_judgments():
    rows = ria_check.run_cli_json(["--json", "criteria"])
    ids = {row["id"] for row in rows}
    assert len(ids) == EXPECTED["provenance"]["judgment_count"] == 11

    covered: set[str] = set()
    for flags in EXPECTED["records"].values():
        covered |= set(flags)
    assert covered == ids


def test_audit_passes_with_expected_flags(tmp_path: Path):
    summary, problems = ria_check.audit(CLAIMS, tmp_path)
    assert problems == []
    assert summary["ok"] is True
    assert summary["ria_lint_version"] == "0.6.0"
    assert summary["provenance_actual"]["anchors_sha256"] == EXPECTED["provenance"]["anchors_sha256"]
    assert summary["provenance_actual"]["criteria_sha256"] == EXPECTED["provenance"]["criteria_sha256"]
    assert summary["provenance_actual"]["node_count"] == 61
    assert summary["provenance_actual"]["judgment_count"] == 11
    assert len(summary["records"]) == len(_claim_files())

    for record in summary["records"]:
        assert record["flags_match"], record["file"]
        assert record["core_sha256_reproducible"], record["file"]
        assert record["deterministic"], record["file"]
        assert record["verified_by_cli"], record["file"]
        assert record["flag_count"] == len(record["actual_flags"])


def test_receipt_artifacts_are_written(tmp_path: Path):
    summary, _ = ria_check.audit(CLAIMS, tmp_path)
    receipts = json.loads((tmp_path / "ria_receipts.json").read_text(encoding="utf-8"))
    audit_report = json.loads((tmp_path / "ria_audit.json").read_text(encoding="utf-8"))

    assert len(receipts) == len(_claim_files())
    for entry in receipts.values():
        receipt = entry["receipt"]
        assert receipt["engine"] == "ria-lint"
        assert receipt["engine_version"] == "0.6.0"
        assert receipt["core_sha256"]
        assert receipt["provenance"]["anchors_sha256"] == EXPECTED["provenance"]["anchors_sha256"]

    assert audit_report["ok"] is True
    assert audit_report["receipts_file"]["sha256"] == ria_check.sha256_file(
        tmp_path / "ria_receipts.json"
    )
    assert audit_report["records"] == summary["records"]


def test_cli_exit_code(tmp_path: Path):
    proc = subprocess.run(
        [sys.executable, str(TOOLS / "ria_check.py"), "--claims", str(CLAIMS), "--reports", str(tmp_path)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "OK records=3" in proc.stdout


def test_checker_detects_wrong_expectation(tmp_path: Path):
    claims = tmp_path / "claims"
    claims.mkdir()
    for path in _claim_files():
        shutil.copy(path, claims / path.name)

    wrong = json.loads((CLAIMS / "expected_flags.json").read_text(encoding="utf-8"))
    wrong["records"]["cofold-af3-vendor.claim.json"] = ["RIA-J-ANCHOR"]
    (claims / "expected_flags.json").write_text(json.dumps(wrong, ensure_ascii=False), encoding="utf-8")

    _, problems = ria_check.audit(claims, tmp_path / "reports")
    assert any("flags 不符" in problem for problem in problems)


def test_tampered_receipt_is_rejected(tmp_path: Path):
    ria_check.audit(CLAIMS, tmp_path)
    receipts = json.loads((tmp_path / "ria_receipts.json").read_text(encoding="utf-8"))
    entry = next(iter(receipts.values()))
    entry["receipt"]["flag_count"] += 1

    tampered = tmp_path / "tampered.json"
    tampered.write_text(json.dumps(receipts, ensure_ascii=False), encoding="utf-8")

    out = ria_check.run_cli_json(["--json", "verify-receipt", str(tampered)], allowed=(0, 1))
    assert out["ok"] is False


def test_fully_declared_record_has_no_flags():
    import ria_lint

    assert ria_lint.audit(_fully_declared_record()) == []
