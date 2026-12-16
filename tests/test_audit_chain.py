"""追加式哈希链测试：链接、只追加、篡改检测、无密钥即 NOT_VERIFIED、真实密钥可复核。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import audit_chain as chain
import tdc_snapshot as ts

ROOT = Path(__file__).resolve().parents[1]
COMMITTED = ROOT / "compliance" / "chain.jsonl"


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


def test_real_key_produces_verifiable_hmac_and_is_never_written(tmp_path: Path):
    path = tmp_path / "chain.jsonl"
    key = "unit-test-key-not-a-real-secret"
    record = chain.append(path, action="create", actor="tester", authority="test", artifact="x", key=key)

    assert record["signature"]["status"] == "HMAC-SHA256"
    assert key not in json.dumps(record, ensure_ascii=False)
    assert chain.verify(path, key=key)["ok"] is True
    assert chain.verify(path, key="another-key")["ok"] is False
