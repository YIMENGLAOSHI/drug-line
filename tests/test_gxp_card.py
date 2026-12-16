"""GxP 数据完整性卡片投影测试：重算一致、链条目一致、策略一致、无伪造签名、回执汇总。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import audit_chain as chain
import gxp_card as G

ROOT = Path(__file__).resolve().parents[1]
CARDS = ROOT / "compliance" / "cards"
RECEIPTS = ROOT / "compliance" / "receipts"
POLICIES = ROOT / "compliance" / "policies"

SIGNATURE_CHECKS = (
    "gxp.p11_sig_name",
    "gxp.p11_sig_datetime",
    "gxp.p11_sig_meaning",
    "gxp.p11_sig_linking",
    "gxp.a11_sig_link",
    "gxp.a11_sig_time",
)


def _cards() -> list[dict]:
    return [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted(CARDS.glob("*.json"))
        if path.name != G.MANIFEST_NAME
    ]


def test_cards_verify_against_rebuild_and_chain():
    assert G.verify() == []


def test_cards_declare_no_signatures_and_flag_unverified():
    for card in _cards():
        assert card["schema"] == G.CARD_SCHEMA
        assert "signatures" not in card  # 没有签名密钥 → 不声明签名
        assert card["audit_trail"]["secure"] is False
        assert card["audit_trail"]["computer_generated"] is True
        # v2 加入 VAL-2026-01 验证声明 → report_ref/version 非空、覆盖生命周期
        assert card["validation"]["report_ref"] == "compliance/validation/VAL-2026-01.md"
        assert card["validation"]["version"] == "1.0"
        assert card["validation"]["lifecycle_steps_covered"] is True
        assert card["record"]["original"] is False
        assert card["record"]["true_copy"]["method"]
        items = {item["item"] for item in card["unverified"]}
        assert {"电子签名", "审计轨迹防篡改", "保留期内持续可检索"} <= items
        assert "系统验证" not in items  # v2 已有验证声明
        assert all(item["status"] == "NOT_VERIFIED" for item in card["unverified"])


def test_card_entries_match_chain_records():
    for path in sorted(CARDS.glob("*.json")):
        if path.name == G.MANIFEST_NAME:
            continue
        card = json.loads(path.read_text(encoding="utf-8"))
        entries = chain.chain_entries_for(f"data/snapshots/{path.stem}.csv")
        assert entries, path.name
        projected = card["audit_trail"]["entries"]
        assert [item["record_hash"] for item in projected] == [item["record_hash"] for item in entries]
        assert all(item["signature"]["status"] == "NOT_VERIFIED" for item in projected)


def test_policies_are_consistent_with_cards():
    retention = json.loads((POLICIES / "retention.json").read_text(encoding="utf-8"))
    access = json.loads((POLICIES / "access_control.json").read_text(encoding="utf-8"))
    for card in _cards():
        assert card["retention"]["record_until"] == retention["record_until"]
        assert card["retention"]["audit_trail_until"] == retention["audit_trail_until"]
        assert card["access_control"]["authorized_users"] == access["authorized_users"]
        assert card["access_control"]["role_permissions"] == access["role_permissions"]
        assert any(item["item"] == "分支保护" for item in access["unverified"])


def test_restore_check_is_real_and_backs_backup_claims():
    restore = json.loads((ROOT / "compliance" / "restore_check.json").read_text(encoding="utf-8"))
    assert restore["ok"] is True
    assert restore["files"] and all(item["match"] for item in restore["files"])
    for card in _cards():
        assert card["backup"]["restore_checked_at"] == restore["checked_at"]
        assert card["storage"]["accessibility_checked_at"] == restore["checked_at"]
        assert card["availability"]["checked_at"] == restore["checked_at"]


def test_receipts_have_expected_shape_and_outcomes():
    receipts = sorted(RECEIPTS.glob("*.receipt.json"))
    assert receipts, "缺少已提交的 conformance-kit 回执"
    for path in receipts:
        receipt = json.loads(path.read_text(encoding="utf-8"))
        summary = receipt["core"]["summary"]
        assert summary["machine_checks"] == 30
        assert summary["manual_checks"] == 16
        assert summary["pass"] + summary["fail"] + summary["not_verified"] == summary["total"]

        statuses = {item["check_id"]: item["status"] for item in receipt["core"]["checks"]}
        # 没有签名密钥 → 6 个签名相关检查项必须保持 NOT_VERIFIED
        for check_id in SIGNATURE_CHECKS:
            assert statuses[check_id] == "NOT_VERIFIED", check_id
        # v2 已有 VAL-2026-01 验证声明 → 这两项变 PASS
        assert statuses["gxp.p11_validation"] == "PASS"
        assert statuses["gxp.a11_validation_doc"] == "PASS"
        # 唯一剩余 FAIL：审计轨迹无 HMAC 签名（诚实声明）
        assert statuses["gxp.p11_audit_trail"] == "FAIL"
        # 审计链真实存在 → 身份与定义类检查项应通过
        assert statuses["gxp.a11_operator_identity"] == "PASS"
        assert statuses["gxp.fda_audit_trail_def"] == "PASS"


def test_receipt_core_hash_verifies_when_kit_is_available():
    receipt_mod = pytest.importorskip("conformance.receipt")
    for path in sorted(RECEIPTS.glob("*.receipt.json")):
        receipt = json.loads(path.read_text(encoding="utf-8"))
        assert receipt_mod.verify_receipt(receipt)["ok"] is True
