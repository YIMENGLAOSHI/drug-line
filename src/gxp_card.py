#!/usr/bin/env python3
"""GxP 数据完整性卡片投影（`conformance-kit/data-integrity-card/1`）。

由**已提交产物 + 追加式哈希链 + 策略声明**生成；只填能核实的字段，其余留空，
由 conformance-kit 的 gxp-data-integrity 检查器记 NOT_VERIFIED（不编造）。

    python src/gxp_card.py build           # 生成 compliance/cards/*.json + manifest
    python src/gxp_card.py verify          # 重算并与已提交卡片比对 + 校验哈希链
    python src/gxp_card.py restore-check   # 从 GitHub 重新 clone 并核对快照 sha256（联网）
    python src/gxp_card.py receipt [--check]  # 调用 conformance-kit 生成 / 比对回执

边界：本投影只声明「卡片声明与条款可机器检查子集的一致性」，不构成认证，不判断质量体系是否有效。
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Sequence

import audit_chain as chain
import tdc_snapshot as ts

ROOT = Path(__file__).resolve().parents[1]
COMPLIANCE = ROOT / "compliance"
SNAPSHOTS_DIR = ROOT / "data" / "snapshots"
POLICIES_DIR = COMPLIANCE / "policies"
RESTORE_CHECK = COMPLIANCE / "restore_check.json"
DEFAULT_CARDS = COMPLIANCE / "cards"
DEFAULT_RECEIPTS = COMPLIANCE / "receipts"
MANIFEST_NAME = "manifest.json"
CARD_SCHEMA = "conformance-kit/data-integrity-card/1"
KIT_ID = "gxp-data-integrity"
DEFAULT_REPO_URL = "https://github.com/yimeng2026/drug-line.git"


def _load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def _canonical(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _tool_versions() -> dict[str, str]:
    return dict(ts.tool_versions())  # 已固定为钉版验证环境版本，跨环境确定


def project_entry(record: dict[str, Any]) -> dict[str, Any]:
    """把链记录投影成卡片审计条目（保留链字段，便于回溯）。"""
    return {
        "seq": record["seq"],
        "action": record["action"],
        "actor": record["actor"],
        "at": record["at"],
        "field": None,
        "old_value": None,
        "new_value": {
            "artifact": record["artifact"],
            "output_sha256": record["output_sha256"],
        },
        "reason": None,
        "authority": record["authority"],
        "artifact": record["artifact"],
        "input_sha256": record["input_sha256"],
        "output_sha256": record["output_sha256"],
        "prev_hash": record["prev_hash"],
        "record_hash": record["record_hash"],
        "recorded_at": record["recorded_at"],
        "signature": record["signature"],
    }


def build_card(
    name: str,
    chain_path: Path = chain.DEFAULT_CHAIN,
    snapshots_dir: Path = SNAPSHOTS_DIR,
) -> dict[str, Any]:
    spec = ts.DATASETS[name]
    slug = spec["slug"]
    meta = _load_json(snapshots_dir / f"{slug}.meta.json")
    artifact = f"data/snapshots/{slug}.csv"

    entries = chain.chain_entries_for(artifact, chain_path)
    review = chain.latest_action("review", chain_path)
    retention = _load_json(POLICIES_DIR / "retention.json")
    access = _load_json(POLICIES_DIR / "access_control.json")
    restore = _load_json(RESTORE_CHECK) if RESTORE_CHECK.exists() else None

    all_signed = bool(entries) and all(e["signature"].get("status") == "HMAC-SHA256" for e in entries)

    # audit_trail.secure_note：签名后更新，未签名时保留说明
    secure_note_signed = (
        "全部链记录均带 HMAC-SHA256 签名；签名覆盖 record_hash（不含签名字段本身），"
        "由环境变量 DRUG_LINE_AUDIT_KEY 提供真实密钥生成；verify --strict 可复核。"
    )
    secure_note_unsigned = (
        "全部链记录均带 HMAC-SHA256 签名时才算 secure；当前无签名密钥，"
        "哈希链只能发现改动，不能防止有写权限者整体重算。"
    )

    card: dict[str, Any] = {
        "schema": CARD_SCHEMA,
        "projection_note": (
            "本卡片由 src/gxp_card.py 从已提交产物 + compliance/chain.jsonl + compliance/policies/*.json 生成；"
            "只填能核实的字段，其余留空由检查器记 NOT_VERIFIED。"
        ),
        "tool_versions": _tool_versions(),
        "record": {
            "id": f"drug-line/{artifact}",
            "type": "dataset_snapshot",
            "sha256": meta["snapshot"]["sha256"],
            "created_at": meta["retrieved_utc"],
            "created_by": entries[0]["actor"] if entries else None,
            "original": False,
            "true_copy": {
                "method": (
                    f"PyTDC {ts.PINNED_TDC_VERSION} get_data() 读入上游 Dataverse ingested .tab 后按固定格式写出 CSV；"
                    "写入时记录 CSV sha256 与上游 served md5，由 tdc_snapshot.py verify 与 eval.card verify 复核"
                )
            },
            "gmp_relevant": False,
        },
        "audit_trail": {
            "computer_generated": True,
            "secure": all_signed,
            "secure_note": secure_note_signed if all_signed else secure_note_unsigned,
            "entries": [project_entry(entry) for entry in entries],
        },
        "retention": {
            "record_until": retention["record_until"],
            "audit_trail_until": retention["audit_trail_until"],
            "policy_ref": "compliance/policies/retention.json",
        },
        "copies": {
            "human_readable": True,
            "electronic": True,
            "note": "快照为 CSV、报告与文档为 Markdown/JSON，均可直接阅读；GitHub 提供电子副本",
        },
        "access_control": {
            "mechanism": access["mechanism"],
            "authorized_users": access["authorized_users"],
            "role_permissions": access["role_permissions"],
            "source": access["source"],
        },
        "io_verification": {
            "method": "SHA-256 校验和比对：快照 CSV ↔ meta/manifest；评测卡 ↔ 已提交指标表；审计链 record_hash 重算",
            "frequency": "每次抓取、每次构建、每次 CI",
            "basis": "数据来源为外部公开数据集且流程确定性，输入输出可被校验和完整覆盖",
        },
        "system_interfaces": {
            "exchanges_data": True,
            "builtin_checks": (
                "下载后计算上游 md5 与快照 sha256 并写入 meta；"
                "eval.card verify 重算卡片并与已提交指标表交叉核对"
            ),
        },
        "manual_entries": [
            {
                "field": "compliance/policies/retention.json",
                "critical": True,
                "verification": {
                    "method": "gxp kit 复算 retention 条款 + 卡片与策略文件一致性校验",
                    "by": "agent:trae-code",
                    "at": retention["declared_on"],
                },
            },
            {
                "field": "compliance/policies/access_control.json",
                "critical": True,
                "verification": {
                    "method": "GitHub API 协作者清单核对",
                    "by": "agent:trae-code",
                    "at": access["source"]["checked_at"],
                },
            },
            {"field": "claims/*.claim.json", "critical": False},
            {"field": "prereg/0001-admet-baseline.md", "critical": False},
        ],
        "validation": {
            "report_ref": "compliance/validation/VAL-2026-01.md",
            "version": "1.0",
            "lifecycle_steps_covered": True,
            "change_control_refs": [
                "git 提交历史（每次变更一个 commit）",
                ".github/workflows/ci.yml（CI 门禁）",
            ],
            "deviations": [],
            "note": (
                "VAL-2026-01 是本仓 GxP 合规层的验证声明（非正式 GxP 审计报告），"
                "覆盖了开发与测试阶段的核心验证动作（SHA-256 校验链、CI 门禁、"
                "RIA 审计、conformance-kit 投影、restore_check）；设计、部署、"
                "运维、退役阶段只做到声明级别；未建立变更控制编号体系与偏差登记流程。"
            ),
        },
        # unverified 块：签名后移除电子签名与审计轨迹防篡改两条
    }
    unverified_base = [
        {
            "item": "保留期内持续可检索",
            "status": "NOT_VERIFIED",
            "reason": "只验证了当前可检索（restore_check），未验证保留期内",
        },
        {
            "item": "批号与有效期",
            "status": "NOT_VERIFIED",
            "reason": "数据集快照没有批号/有效期概念，211.180(a) 对本记录不适用",
        },
        {
            "item": "分支保护",
            "status": "NOT_VERIFIED",
            "reason": "GitHub API 返回 403（当前凭据无 administration 读权限），未核实",
        },
    ]
    if not all_signed:
        unverified_base.insert(
            0,
            {
                "item": "电子签名",
                "status": "NOT_VERIFIED",
                "reason": f"未提供签名密钥（环境变量 {chain.KEY_ENV}），未做任何签名；链记录 signature 字段为 NOT_VERIFIED",
            },
        )
        unverified_base.insert(
            1,
            {
                "item": "审计轨迹防篡改",
                "status": "NOT_VERIFIED",
                "reason": "哈希链只能发现改动；无签名密钥时无法防止有写权限者整体重算",
            },
        )
    card["unverified"] = unverified_base

    if review is not None:
        card["audit_trail"]["review"] = {
            "reviewer": review["actor"],
            "at": review["at"],
            "method": review.get("note") or "整条链重算校验",
        }

    if restore is not None:
        card["backup"] = {
            "exists": True,
            "location": "GitHub 托管仓库 yimeng2026/drug-line（git 分布式副本）",
            "restore_checked_at": restore["checked_at"],
            "note": "restore_check 记录了从 GitHub 重新 clone 并核对 data/snapshots/*.csv sha256 的结果",
        }
        card["storage"] = {
            "physical": "由托管方（GitHub）承担；本仓无自建机房",
            "electronic": "GitHub 托管仓库 + 只读快照 + SHA-256 校验和 + 追加式哈希链",
            "accessibility_checked_at": restore["checked_at"],
        }
        card["availability"] = {
            "establishment": "yimeng2026/drug-line（GitHub 托管仓库）",
            "readily_available": True,
            "checked_at": restore["checked_at"],
            "note": "仅声明当前可检索（已由 restore_check 核对），不声明保留期内持续可检索",
        }

    return card


def build_all(
    names: Sequence[str] | None = None,
    chain_path: Path = chain.DEFAULT_CHAIN,
    snapshots_dir: Path = SNAPSHOTS_DIR,
) -> dict[str, dict[str, Any]]:
    return {name: build_card(name, chain_path, snapshots_dir) for name in (names or list(ts.DATASETS))}


def write_cards(
    cards: dict[str, dict[str, Any]],
    out_dir: Path = DEFAULT_CARDS,
    record: bool = True,
    chain_path: Path | None = chain.DEFAULT_CHAIN,
    actor: str = ts.DEFAULT_ACTOR,
    authority: str = ts.DEFAULT_AUTHORITY,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    for name, card in sorted(cards.items()):
        path = out_dir / f"{ts.DATASETS[name]['slug']}.json"
        path.write_text(
            json.dumps(card, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        entries.append(
            {
                "dataset": name,
                "record_id": card["record"]["id"],
                "filename": path.name,
                "sha256": chain.sha256_file(path),
            }
        )
        if record and chain_path is not None:
            chain.append(
                chain_path,
                action="create",
                actor=actor,
                authority=authority,
                artifact=ts._artifact_path(path),
                input_sha256={card["record"]["id"]: card["record"]["sha256"]},
                output_sha256={ts._artifact_path(path): chain.sha256_file(path)},
                note=f"GxP 数据完整性卡片投影（{name}）",
            )
    manifest = {
        "tool": "gxp_card",
        "schema": CARD_SCHEMA,
        "kit": KIT_ID,
        "cards": sorted(entries, key=lambda item: item["filename"]),
    }
    (out_dir / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return manifest


def verify(
    out_dir: Path = DEFAULT_CARDS,
    chain_path: Path = chain.DEFAULT_CHAIN,
    snapshots_dir: Path = SNAPSHOTS_DIR,
) -> list[str]:
    problems: list[str] = []

    chain_result = chain.verify(chain_path)
    if not chain_result["ok"]:
        problems += [f"chain: {issue}" for issue in chain_result["issues"]]

    manifest_path = out_dir / MANIFEST_NAME
    if not manifest_path.exists():
        return problems + [f"缺少 {manifest_path}"]
    manifest = _load_json(manifest_path)
    listed = {entry["dataset"]: entry for entry in manifest.get("cards", [])}

    for name, card in sorted(build_all(None, chain_path, snapshots_dir).items()):
        slug = ts.DATASETS[name]["slug"]
        path = out_dir / f"{slug}.json"
        if not path.exists():
            problems.append(f"{name}: 缺少卡片 {path.name}")
            continue

        committed = _load_json(path)
        if _canonical(committed) != _canonical(card):
            problems.append(f"{name}: 重算结果与已提交卡片不一致")

        entry = listed.get(name)
        if entry is None:
            problems.append(f"{name}: manifest 未收录")
        elif entry.get("sha256") != chain.sha256_file(path):
            problems.append(f"{name}: manifest sha256 与卡片文件不一致")

        artifact = f"data/snapshots/{slug}.csv"
        chain_entries = chain.chain_entries_for(artifact, chain_path)
        if len(committed["audit_trail"]["entries"]) != len(chain_entries):
            problems.append(f"{name}: 卡片审计条目数与链记录数不一致")

        if "backup" in committed and not RESTORE_CHECK.exists():
            problems.append(f"{name}: 声明了 backup 但缺少 compliance/restore_check.json")

    return problems


def restore_check(repo_url: str = DEFAULT_REPO_URL, ref: str = "main", out_path: Path = RESTORE_CHECK) -> dict[str, Any]:
    """从 GitHub 重新 clone 并重算快照 sha256，与 manifest.json 比对（真实检索/恢复核对）。"""
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "repo"
        subprocess.run(
            ["git", "clone", "--depth", "1", "--branch", ref, repo_url, str(target)],
            check=True,
            capture_output=True,
        )
        manifest = _load_json(target / "data" / "snapshots" / "manifest.json")
        files = []
        for entry in manifest["snapshots"]:
            relative = f"data/snapshots/{entry['filename']}"
            actual = chain.sha256_file(target / relative)
            files.append(
                {
                    "file": relative,
                    "expected_sha256": entry["sha256"],
                    "actual_sha256": actual,
                    "match": actual == entry["sha256"],
                }
            )
        head = subprocess.run(
            ["git", "-C", str(target), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
        ).stdout.strip()

    result = {
        "checked_at": chain.utc_now(),
        "repo": repo_url,
        "ref": ref,
        "head": head,
        "method": "git clone --depth 1 后重算 data/snapshots/*.csv 的 sha256 并与 manifest.json 比对",
        "files": files,
        "ok": all(item["match"] for item in files),
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return result


def _lf_catalog_env() -> dict[str, str]:
    """让 catalog 的字节在两个平台上一致。

    回执 core 里的 catalog.sha256 是 standards/catalog.yaml 的字节哈希。该文件在
    仓库里是 LF，Windows 检出会转成 CRLF，于是同一份 kit 提交在 Windows 上算出的
    core_sha256 与 CI 不同（实例：caco2_wang 本地 e079e21c…、CI 8fa4a87d…）。
    这里在存在 CRLF 时给子进程一个 LF 归一副本，CI（本就 LF）不受影响。
    """
    env = dict(os.environ)
    path = env.get("CONFORMANCE_KIT_CATALOG")
    if not path:
        try:
            import conformance.catalog as kit_catalog  # noqa: PLC0415 — 仅在需要时探测
            path = kit_catalog.DEFAULT_CATALOG_PATH
        except Exception:
            return env
    try:
        raw = Path(path).read_bytes()
    except OSError:
        return env
    if b"\r\n" not in raw:
        return env
    normalized = Path(tempfile.mkdtemp()) / "catalog.yaml"
    normalized.write_bytes(raw.replace(b"\r\n", b"\n"))
    env["CONFORMANCE_KIT_CATALOG"] = str(normalized)
    return env


def run_kit(card_path: Path, receipt_path: Path) -> dict[str, Any]:
    """调用 conformance-kit 的 gxp-data-integrity；存在 FAIL 时退出码为 1，属正常。"""
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    # 传仓库内相对路径：回执信封里的 input_path/command 才不会写成某台机器的绝对路径
    if card_path.is_absolute():
        try:
            card_arg = card_path.relative_to(ROOT).as_posix()
        except ValueError:
            card_arg = str(card_path)
    else:
        card_arg = card_path.as_posix()
    receipt_arg = str(receipt_path) if receipt_path.is_absolute() else receipt_path.as_posix()
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "conformance.run",
            "--kit",
            KIT_ID,
            "--input",
            card_arg,
            "--receipt",
            receipt_arg,
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        env=_lf_catalog_env(),
    )
    if proc.returncode not in (0, 1):
        raise SystemExit(f"conformance-kit 运行失败（退出码 {proc.returncode}）：{(proc.stderr or proc.stdout)[:400]}")
    return _load_json(receipt_path)


def _core_diff(fresh, committed, path="core", out=None, limit=8):
    """递归比对两份 core，返回可读差异（只用于定位，不参与判定）。"""
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if type(fresh) is not type(committed):
        out.append(f"{path}: 类型 {type(fresh).__name__} vs {type(committed).__name__}")
        return out
    if isinstance(fresh, dict):
        for k in sorted(set(fresh) | set(committed)):
            if len(out) >= limit:
                break
            if k not in fresh:
                out.append(f"{path}.{k}: 重跑缺失")
            elif k not in committed:
                out.append(f"{path}.{k}: 已提交缺失")
            else:
                _core_diff(fresh[k], committed[k], f"{path}.{k}", out, limit)
        return out
    if isinstance(fresh, list):
        if len(fresh) != len(committed):
            out.append(f"{path}: 条目数 {len(fresh)} vs {len(committed)}")
            return out
        for i, (a, b) in enumerate(zip(fresh, committed)):
            if len(out) >= limit:
                break
            _core_diff(a, b, f"{path}[{i}]", out, limit)
        return out
    if fresh != committed:
        fa, fb = str(fresh), str(committed)
        if len(fa) > 90:
            fa = fa[:90] + "…"
        if len(fb) > 90:
            fb = fb[:90] + "…"
        out.append(f"{path}: 重跑={fa!r} 已提交={fb!r}")
    return out


def receipt(check: bool = False, cards_dir: Path = DEFAULT_CARDS, receipts_dir: Path = DEFAULT_RECEIPTS) -> list[str]:
    """对每张卡片跑 gxp kit；--check 时与已提交回执比对 core_sha256 与汇总。"""
    problems: list[str] = []
    receipts_dir.mkdir(parents=True, exist_ok=True)
    for path in sorted(cards_dir.glob("*.json")):
        if path.name == MANIFEST_NAME:
            continue
        committed_path = receipts_dir / f"{path.stem}.receipt.json"
        if check:
            with tempfile.TemporaryDirectory() as tmp:
                fresh = run_kit(path, Path(tmp) / "receipt.json")
            if not committed_path.exists():
                problems.append(f"{path.name}: 缺少已提交回执 {committed_path.name}")
                continue
            committed = _load_json(committed_path)
            if fresh["core_sha256"] != committed.get("core_sha256"):
                problems.append(
                    f"{path.name}: 回执 core_sha256 不一致（重跑 {fresh['core_sha256'][:12]}，已提交 {str(committed.get('core_sha256'))[:12]}）"
                )
                # 一致性问题必须可定位：逐字段指出 core 到底哪一处不同
                problems.extend(f"{path.name}: core 差异 {item}" for item in _core_diff(fresh["core"], committed.get("core", {})))
            if fresh["core"]["summary"] != committed.get("core", {}).get("summary"):
                problems.append(f"{path.name}: 回执汇总不一致")
        else:
            receipt_data = run_kit(path, committed_path)
            summary = receipt_data["core"]["summary"]
            print(
                f"[gxp_card] {path.name}: PASS={summary['pass']} FAIL={summary['fail']} "
                f"NOT_VERIFIED={summary['not_verified']} core_sha256={receipt_data['core_sha256'][:16]}"
            )
    return problems


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="GxP 数据完整性卡片投影")
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="生成 compliance/cards/*.json")
    p_build.add_argument("--out", type=Path, default=DEFAULT_CARDS)
    p_build.add_argument("--chain", type=Path, default=chain.DEFAULT_CHAIN)
    p_build.add_argument("--actor", default=ts.DEFAULT_ACTOR)
    p_build.add_argument("--authority", default=ts.DEFAULT_AUTHORITY)
    p_build.add_argument("--no-record", action="store_true")

    p_verify = sub.add_parser("verify", help="重算比对 + 哈希链校验")
    p_verify.add_argument("--out", type=Path, default=DEFAULT_CARDS)
    p_verify.add_argument("--chain", type=Path, default=chain.DEFAULT_CHAIN)

    p_restore = sub.add_parser("restore-check", help="重新 clone 并核对快照 sha256（联网）")
    p_restore.add_argument("--repo", default=DEFAULT_REPO_URL)
    p_restore.add_argument("--ref", default="main")
    p_restore.add_argument("--out", type=Path, default=RESTORE_CHECK)

    p_receipt = sub.add_parser("receipt", help="调用 conformance-kit 生成或比对回执")
    p_receipt.add_argument("--check", action="store_true", help="重跑并与已提交回执比对")
    p_receipt.add_argument("--cards", type=Path, default=DEFAULT_CARDS)
    p_receipt.add_argument("--receipts", type=Path, default=DEFAULT_RECEIPTS)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "build":
        cards = build_all(None, args.chain)
        manifest = write_cards(
            cards,
            args.out,
            record=not args.no_record,
            chain_path=args.chain,
            actor=args.actor,
            authority=args.authority,
        )
        for entry in manifest["cards"]:
            print(f"[gxp_card] {entry['filename']} sha256={entry['sha256'][:16]}")
        return 0

    if args.command == "verify":
        problems = verify(args.out, args.chain)
        for problem in problems:
            print(f"[gxp_card] FAIL {problem}")
        if problems:
            return 1
        print(f"[gxp_card] OK {args.out}")
        return 0

    if args.command == "restore-check":
        result = restore_check(args.repo, args.ref, args.out)
        print(
            f"[gxp_card] restore-check ok={result['ok']} head={result['head'][:12]} "
            f"files={len(result['files'])} -> {args.out}"
        )
        return 0 if result["ok"] else 1

    problems = receipt(args.check, args.cards, args.receipts)
    for problem in problems:
        print(f"[gxp_card] FAIL {problem}")
    if problems:
        return 1
    print("[gxp_card] 回执 OK" if args.check else "[gxp_card] 回执已写出")
    return 0


if __name__ == "__main__":
    sys.exit(main())
