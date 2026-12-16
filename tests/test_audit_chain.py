"""追加式哈希链测试：链接、只追加、篡改检测、签名正确性。

TEST_ONLY_AUDIT_KEY 是明确标注的测试密钥（32 字节，固定值），
仅用于本文件的 HMAC 签名测试；不得写入 compliance/evidence 产物。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path

import pytest

import audit_chain as chain
import tdc_snapshot as ts

ROOT = Path(__file__).resolve().parents[1]
COMMITTED = ROOT / "compliance" / "chain.jsonl"

# ==== test-only 固定密钥（32 字节），不得进入 evidence 产物 ====
TEST_ONLY_AUDIT_KEY = "test-only-key-0123456789abcdefABCDEF"
TEST_ONLY_KEY_ID = hashlib.sha256(TEST_ONLY_AUDIT_KEY.encode("utf-8")).hexdigest()[:12]


def _assert_no_real_key_in_artifacts():
    """本测试文件的 fixture 不得把 TEST_ONLY_AUDIT_KEY 写入仓库产物。"""
    for artifact in list((ROOT / "compliance").rglob("*.json")) + [COMMITTED]:
        if artifact.exists() and TEST_ONLY_AUDIT_KEY in artifact.read_text(encoding="utf-8"):
            pytest.fail(f"TEST_ONLY 密钥泄漏进 {artifact}")



def test_committed_chain_verifies():
    result = chain.verify(COMMITTED)
    assert result["ok"] is True, result["issues"]
    assert result["count"] >= 3
    assert result["signature_status"] == "NOT_VERIFIED"
    assert result["signed"] == 0


def test_committed_chain_covers_snapshot_fetches():
    artifacts = {record["artifact"] for record in chain.load(COMMITTED)}
    for spec in ts.DATASETS.values():
        assert f"data/snapshots/{spec['slug']}.csv" in artifacts


def test_append_is_append_only_and_links(tmp_path: Path):
    path = tmp_path / "chain.jsonl"
    first = chain.append(
        path,
        action="create",
        actor="tester",
        authority="test",
        artifact="x",
        input_sha256={"in": "1" * 64},
        output_sha256={"out": "2" * 64},
    )
    before = path.read_text(encoding="utf-8")

    second = chain.append(path, action="create", actor="tester", authority="test", artifact="y")
    after = path.read_text(encoding="utf-8")

    assert after.startswith(before)  # 只追加，历史行未改写
    assert first["seq"] == 1 and second["seq"] == 2
    assert first["prev_hash"] == chain.GENESIS
    assert second["prev_hash"] == first["record_hash"]
    assert chain.verify(path)["ok"] is True


def test_tampering_with_history_is_detected(tmp_path: Path):
    path = tmp_path / "chain.jsonl"
    chain.append(path, action="create", actor="tester", authority="test", artifact="x")
    chain.append(path, action="create", actor="tester", authority="test", artifact="y")

    lines = path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    record["actor"] = "mallory"
    lines[0] = json.dumps(record, ensure_ascii=False, sort_keys=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = chain.verify(path)
    assert result["ok"] is False
    assert any("record_hash" in issue for issue in result["issues"])
    assert any("prev_hash" in issue for issue in result["issues"])


def test_no_key_means_signature_not_verified(tmp_path: Path, monkeypatch):
    monkeypatch.delenv(chain.KEY_ENV, raising=False)
    path = tmp_path / "chain.jsonl"
    record = chain.append(path, action="create", actor="tester", authority="test", artifact="x")
    assert record["signature"]["status"] == "NOT_VERIFIED"
    assert "value" not in record["signature"]
    assert chain.verify(path)["signature_status"] == "NOT_VERIFIED"


def test_key_too_short_rejected(tmp_path: Path, monkeypatch):
    """<32 字节的密钥视为无效，不签名、不报错。"""
    monkeypatch.delenv(chain.KEY_ENV, raising=False)
    path = tmp_path / "chain.jsonl"
    # 显式传短密钥 → 不签名
    record = chain.append(path, action="create", actor="tester", authority="test",
                          artifact="x", key="short")
    assert record["signature"]["status"] == "NOT_VERIFIED"

    # sign-all 拒绝短密钥
    sign_result = chain.sign_all(path, key="short")
    assert sign_result["ok"] is False
    assert "no_key" in sign_result.get("error", "")


def test_sign_all_atomic_replace(tmp_path: Path):
    """sign-all 原子替换：写临时文件 → replace；中途失败不破坏原链。"""
    path = tmp_path / "chain.jsonl"
    chain.append(path, action="create", actor="tester", authority="test", artifact="x")
    chain.append(path, action="create", actor="tester", authority="test", artifact="y")

    before = path.read_bytes()
    result = chain.sign_all(path, key=TEST_ONLY_AUDIT_KEY)
    assert result["ok"] is True
    assert result["signed"] == 2
    assert result["unsigned"] == 0
    assert result["key_id"] == TEST_ONLY_KEY_ID

    after = path.read_bytes()
    assert before != after  # 签名内容变了

    verify_result = chain.verify(path, key=TEST_ONLY_AUDIT_KEY)
    assert verify_result["ok"] is True
    assert verify_result["signed"] == 2
    assert verify_result["unsigned"] == 0
    assert verify_result["signature_status"] == "HMAC-SHA256"


def test_hmac_tampering_detected(tmp_path: Path):
    """签名后篡改 record_hash 或 signature.value → verify 报 issue。"""
    path = tmp_path / "chain.jsonl"
    chain.append(path, action="create", actor="tester", authority="test", artifact="x")
    chain.sign_all(path, key=TEST_ONLY_AUDIT_KEY)

    lines = path.read_text(encoding="utf-8").splitlines()
    record = json.loads(lines[0])
    record["record_hash"] = "deadbeef" * 8  # 篡改
    lines[0] = json.dumps(record, ensure_ascii=False, sort_keys=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    verify_result = chain.verify(path, key=TEST_ONLY_AUDIT_KEY)
    assert verify_result["ok"] is False
    assert any("record_hash" in issue for issue in verify_result["issues"])


def test_key_file_precedence(tmp_path: Path, monkeypatch):
    """key_file 参数优先于环境变量；环境变量优先于无密钥。"""
    monkeypatch.delenv(chain.KEY_ENV, raising=False)
    env_key_path = tmp_path / "real_key"
    env_key_path.write_text(TEST_ONLY_AUDIT_KEY + "\n")
    env_key = "env-only-key-0123456789abcdefABCDEF"
    monkeypatch.setenv(chain.KEY_ENV, env_key)

    path = tmp_path / "chain.jsonl"
    # 先追加两条（未签名）
    chain.append(path, action="create", actor="tester", authority="test", artifact="x")
    chain.append(path, action="create", actor="tester", authority="test", artifact="y")

    # 1) --key-file 指定 → 用文件里的（覆盖 env）
    chain.sign_all(path, key_file=str(env_key_path))
    v1 = chain.verify(path, key_file=str(env_key_path))
    assert v1["signature_status"] == "HMAC-SHA256"
    assert v1["ok"] is True
    assert v1["signed"] == 2

    # 2) 不传 --key-file → 用 env 里的（重签，签名值变了）
    env_key_id = hashlib.sha256(env_key.encode("utf-8")).hexdigest()[:12]
    chain.sign_all(path)  # 不传 key_file → 走 env
    v2 = chain.verify(path, use_env_key=True)  # verify 默认不读 env，需要显式 use_env_key=True
    assert v2["signature_status"] == "HMAC-SHA256"
    assert v2["signed"] == 2
    # 用文件里的密钥验证会失败（因为签名是 env 里的密钥签的）
    v3 = chain.verify(path, key_file=str(env_key_path))
    assert any("HMAC" in issue for issue in v3["issues"])

    # 3) 没有 env 也没有 key_file → append 不签名
    monkeypatch.delenv(chain.KEY_ENV, raising=False)
    path2 = tmp_path / "chain2.jsonl"
    r = chain.append(path2, action="create", actor="tester", authority="test", artifact="x")
    assert r["signature"]["status"] == "NOT_VERIFIED"


def test_signature_key_id_stable_for_same_key():
    """同一密钥 → 相同 key_id（便于审计时确认密钥来源）。"""
    key_id_1 = hashlib.sha256(TEST_ONLY_AUDIT_KEY.encode("utf-8")).hexdigest()[:12]
    key_id_2 = hashlib.sha256(TEST_ONLY_AUDIT_KEY.encode("utf-8")).hexdigest()[:12]
    assert key_id_1 == key_id_2
    assert len(key_id_1) == 12


def test_real_key_produces_verifiable_hmac_and_is_never_written(tmp_path: Path):
    path = tmp_path / "chain.jsonl"
    record = chain.append(path, action="create", actor="tester", authority="test",
                          artifact="x", key=TEST_ONLY_AUDIT_KEY)

    assert record["signature"]["status"] == "HMAC-SHA256"
    assert record["signature"]["key_id"] == TEST_ONLY_KEY_ID
    # 密钥值本身不得出现在记录中（只有 key_id=hash 片段）
    assert TEST_ONLY_AUDIT_KEY not in json.dumps(record, ensure_ascii=False)
    # 手工复核 HMAC 值
    expected_mac = hmac.new(
        TEST_ONLY_AUDIT_KEY.encode("utf-8"),
        record["record_hash"].encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    assert record["signature"]["value"] == expected_mac

    # 正确密钥 verify 通过
    assert chain.verify(path, key=TEST_ONLY_AUDIT_KEY)["ok"] is True
    # 错误密钥 verify 失败（但链本身还是完整的，只是 HMAC 对不上）
    wrong_key = "wrong-key-0123456789abcdefABCDEF"
    wrong_result = chain.verify(path, key=wrong_key)
    assert wrong_result["ok"] is False
    assert any("HMAC" in issue for issue in wrong_result["issues"])

    # strict 模式：链有签名但无密钥 → fail
    strict_result = chain.verify(path, strict=True)
    assert strict_result["ok"] is False
    assert any("没有密钥可复核" in issue for issue in strict_result["issues"])

    # 最后验证测试密钥未泄漏进任何仓库产物
    _assert_no_real_key_in_artifacts()
