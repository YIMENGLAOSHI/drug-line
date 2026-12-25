#!/usr/bin/env python3
"""追加式哈希链审计记录（JSONL）。

每条记录一行 JSON，字段：

    seq / at / recorded_at / action / actor / authority / artifact
    input_sha256 / output_sha256 / prev_hash / note / record_hash / signature

* ``at`` 是事件发生时间，``recorded_at`` 是这条链记录被追加的时间（补录时两者不同）。
* ``record_hash = sha256(canonical_json(core))``，core 为除 ``record_hash`` 与 ``signature`` 外的全部字段；
  ``prev_hash`` 指向上一条的 ``record_hash``（首条为 64 个 0），因此任何改动都会断链。
* **签名**：只有环境变量 ``DRUG_LINE_AUDIT_KEY`` 提供真实密钥时才计算 HMAC-SHA256；
  没有密钥就写 ``{"status": "NOT_VERIFIED", ...}``，绝不伪造签名。

只追加（``mode="a"``），不重写、不删除历史行。

用法：
    python src/audit_chain.py verify [--chain compliance/chain.jsonl]
    python src/audit_chain.py review --actor <id> --authority <依据>
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CHAIN = ROOT / "compliance" / "chain.jsonl"
GENESIS = "0" * 64
KEY_ENV = "DRUG_LINE_AUDIT_KEY"

CORE_FIELDS = (
    "seq",
    "at",
    "recorded_at",
    "action",
    "actor",
    "authority",
    "artifact",
    "input_sha256",
    "output_sha256",
    "prev_hash",
    "note",
)


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha_obj(obj: Any) -> str:
    return hashlib.sha256(canonical_json(obj).encode("utf-8")).hexdigest()


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def signing_key(
    explicit: str | None = None,
    *,
    key_file: str | Path | None = None,
    min_bytes: int = 32,
) -> str | None:
    """返回真实密钥；缺失就返回 None（不伪造）。

    优先级：explicit > key_file > 环境变量 DRUG_LINE_AUDIT_KEY。
    密钥长度 < min_bytes 视为无效（返回 None，不警告也不打印密钥）。
    """
    key: str | None = None
    if explicit is not None:
        key = explicit
    elif key_file is not None:
        p = Path(key_file)
        if p.exists():
            key = p.read_text(encoding="utf-8").strip() or None
    else:
        key = os.environ.get(KEY_ENV) or None

    if key is None:
        return None
    # 长度检查（utf-8 字节数）
    if len(key.encode("utf-8")) < min_bytes:
        return None
    return key


def signature_block(record_hash: str, key: str | None = None) -> dict[str, Any]:
    if not key:
        return {
            "status": "NOT_VERIFIED",
            "reason": f"未提供签名密钥（环境变量 {KEY_ENV} 或 --key-file）；哈希链只能发现改动，不能防止有写权限者整体重算",
        }
    mac = hmac.new(key.encode("utf-8"), record_hash.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "status": "HMAC-SHA256",
        "key_id": hashlib.sha256(key.encode("utf-8")).hexdigest()[:12],
        "value": mac,
    }


def sign_all(
    path: str | Path = DEFAULT_CHAIN,
    *,
    key: str | None = None,
    key_file: str | Path | None = None,
) -> dict[str, Any]:
    """用真实密钥重签整条链的所有记录（原子替换）。

    * 没有密钥时拒绝执行（返回 ok=False），绝不伪造签名。
    * 原子性：先写到临时文件，成功后 os.replace 覆盖，中途失败不破坏原链。
    """
    key = signing_key(key, key_file=key_file)
    if not key:
        return {
            "ok": False,
            "path": str(path),
            "signed": 0,
            "unsigned": 0,
            "error": "no_key: 需要至少 32 字节的真实签名密钥（--key-file 或环境变量）",
        }

    path = Path(path)
    records = load(path)
    if not records:
        return {"ok": True, "path": str(path), "signed": 0, "unsigned": 0, "note": "空链无需签名"}

    tmp_path = path.with_suffix(path.suffix + ".signing_tmp")
    signed_count = 0
    unsigned_count = 0
    # newline="\n"：链是字节级证据（record_hash 覆盖全部字段、csv 里的 sha256 也按字节算），
    # 默认文本模式在 Windows 会把 \n 写成 \r\n，同一个提交在两个平台就不是同一串字节。
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
        for record in records:
            record_hash = record.get("record_hash") or sha_obj({f: record[f] for f in CORE_FIELDS})
            new_sig = signature_block(record_hash, key)
            record["signature"] = new_sig
            if new_sig.get("status") == "HMAC-SHA256":
                signed_count += 1
            else:
                unsigned_count += 1
            fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    tmp_path.replace(path)

    return {
        "ok": True,
        "path": str(path),
        "count": len(records),
        "signed": signed_count,
        "unsigned": unsigned_count,
        "key_id": hashlib.sha256(key.encode("utf-8")).hexdigest()[:12],
    }


def load(path: str | Path = DEFAULT_CHAIN) -> list[dict[str, Any]]:
    path = Path(path)
    if not path.exists():
        return []
    records = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ValueError(f"{path}:{lineno} 不是合法 JSON：{exc}") from exc
    return records


def append(
    path: str | Path = DEFAULT_CHAIN,
    *,
    action: str,
    actor: str,
    authority: str,
    artifact: str,
    input_sha256: dict[str, str] | None = None,
    output_sha256: dict[str, str] | None = None,
    at: str | None = None,
    note: str | None = None,
    key: str | None = None,
    key_file: str | Path | None = None,
) -> dict[str, Any]:
    """追加一条链记录并返回它。只追加，不改写历史。"""
    path = Path(path)
    records = load(path)
    core = {
        "seq": len(records) + 1,
        "at": at or utc_now(),
        "recorded_at": utc_now(),
        "action": action,
        "actor": actor,
        "authority": authority,
        "artifact": artifact,
        "input_sha256": dict(input_sha256 or {}),
        "output_sha256": dict(output_sha256 or {}),
        "prev_hash": records[-1]["record_hash"] if records else GENESIS,
        "note": note,
    }
    record_hash = sha_obj(core)
    sig_key = signing_key(key, key_file=key_file)
    record = {**core, "record_hash": record_hash, "signature": signature_block(record_hash, sig_key)}
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    return record


def verify(
    path: str | Path = DEFAULT_CHAIN,
    key: str | None = None,
    *,
    key_file: str | Path | None = None,
    strict: bool = False,
    use_env_key: bool = False,
) -> dict[str, Any]:
    """重算全部 record_hash 并检查 prev_hash 链、序号连续性；有密钥时复核 HMAC。

    verify 默认 **不** 从环境变量读密钥（use_env_key=False），
    因为 CI 可能有密钥但链还没签名 —— verify 应该显式传 key/key_file 才验证。
    strict=True 时：如果链中存在 HMAC-SHA256 签名但当前无密钥可复核，记为 issue。
    """
    path = Path(path)
    records = load(path)
    issues: list[str] = []
    prev = GENESIS
    # verify 只读显式传入的密钥，不自动读 env（除非 use_env_key=True）
    key = signing_key(key, key_file=key_file) if (key or key_file or use_env_key) else None
    signed = 0
    unsigned = 0

    for index, record in enumerate(records, start=1):
        label = f"seq={record.get('seq', index)}"
        missing = [field for field in CORE_FIELDS if field not in record]
        if missing:
            issues.append(f"{label}: 缺少字段 {missing}")
            continue
        if record["seq"] != index:
            issues.append(f"{label}: 序号不连续（期望 {index}）")
        core = {field: record[field] for field in CORE_FIELDS}
        actual = sha_obj(core)
        if actual != record.get("record_hash"):
            issues.append(f"{label}: record_hash 不符（记录 {record.get('record_hash')}，重算 {actual}）")
        if record["prev_hash"] != prev:
            issues.append(f"{label}: prev_hash 断链（记录 {record['prev_hash']}，期望 {prev}）")
        prev = actual  # 以重算值为准：历史被改动时，后续记录也会被判为断链

        signature = record.get("signature") or {}
        if signature.get("status") == "HMAC-SHA256":
            signed += 1
            if key:
                expected = signature_block(record["record_hash"], key)
                if not hmac.compare_digest(expected.get("value", ""), signature.get("value", "")):
                    issues.append(f"{label}: HMAC 签名不符")
            elif strict:
                issues.append(f"{label}: 记录带 HMAC 签名，但当前没有密钥可复核")
        else:
            unsigned += 1

    return {
        "ok": not issues,
        "path": str(path),
        "count": len(records),
        "head": prev,
        "signed": signed,
        "unsigned": unsigned,
        "signature_status": "HMAC-SHA256" if key else "NOT_VERIFIED",
        "strict": strict,
        "issues": issues,
    }


def chain_entries_for(artifact: str, path: str | Path = DEFAULT_CHAIN) -> list[dict[str, Any]]:
    return [record for record in load(path) if record.get("artifact") == artifact]


def latest_action(action: str, path: str | Path = DEFAULT_CHAIN) -> dict[str, Any] | None:
    for record in reversed(load(path)):
        if record.get("action") == action:
            return record
    return None


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="追加式哈希链审计记录")
    sub = parser.add_subparsers(dest="command", required=True)

    p_verify = sub.add_parser("verify", help="重算哈希链并检查断链/签名")
    p_verify.add_argument("--chain", type=Path, default=DEFAULT_CHAIN)
    p_verify.add_argument("--key-file", type=Path, default=None, help="密钥文件（UTF-8，≥32 字节）；否则用环境变量")
    p_verify.add_argument("--strict", action="store_true", help="链中有 HMAC 但当前无密钥可复核时记 issue")
    p_verify.add_argument("--use-env-key", action="store_true", help="显式读环境变量密钥（默认 verify 不隐式读 env）")
    p_verify.add_argument("--json", action="store_true")

    p_sign = sub.add_parser("sign-all", help="用真实密钥重签整条链的所有记录（原子替换）")
    p_sign.add_argument("--chain", type=Path, default=DEFAULT_CHAIN)
    p_sign.add_argument("--key-file", type=Path, default=None, help="密钥文件（UTF-8，≥32 字节）；否则用环境变量")

    p_review = sub.add_parser("review", help="先校验整条链，再追加一条 review 记录")
    p_review.add_argument("--chain", type=Path, default=DEFAULT_CHAIN)
    p_review.add_argument("--actor", required=True)
    p_review.add_argument("--authority", required=True)
    p_review.add_argument("--note", default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "verify":
        result = verify(args.chain, key_file=args.key_file, strict=args.strict, use_env_key=args.use_env_key)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        else:
            print(
                f"[audit_chain] ok={result['ok']} count={result['count']} "
                f"head={result['head'][:16]} signed={result['signed']} unsigned={result['unsigned']} "
                f"signature={result['signature_status']}"
            )
            for issue in result["issues"]:
                print(f"[audit_chain] FAIL {issue}")
        return 0 if result["ok"] else 1

    if args.command == "sign-all":
        result = sign_all(args.chain, key_file=args.key_file)
        if not result["ok"]:
            print(f"[audit_chain] sign-all 失败: {result.get('error', result.get('issues', ''))}")
            return 1
        print(
            f"[audit_chain] sign-all 完成 count={result['count']} "
            f"signed={result['signed']} unsigned={result['unsigned']} "
            f"key_id={result['key_id']}"
        )
        return 0

    result = verify(args.chain)
    if not result["ok"]:
        for issue in result["issues"]:
            print(f"[audit_chain] FAIL {issue}")
        return 1
    record = append(
        args.chain,
        action="review",
        actor=args.actor,
        authority=args.authority,
        artifact=str(args.chain.relative_to(ROOT)) if args.chain.is_absolute() and ROOT in args.chain.parents else str(args.chain),
        input_sha256={str(args.chain): sha256_file(args.chain)} if args.chain.exists() else {},
        output_sha256={},
        note=args.note or "整条链重算校验通过后记录的审核条目（自动化审核，非人工 QA）",
    )
    print(f"[audit_chain] review 已追加 seq={record['seq']} record_hash={record['record_hash'][:16]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
