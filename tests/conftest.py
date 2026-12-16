"""pytest 公共夹具与 NOT_VERIFIED 记录。

约定
----
* 需要联网的测试在无网络/上游不可达时 **skip**，并在 skip 原因里写 ``NOT_VERIFIED``。
* 所有带 ``NOT_VERIFIED`` 的 skip 会在会话结束时汇总写入
  ``reports/verification_status.json``（脚本生成，不手改）。
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for extra in (ROOT, SRC):
    if str(extra) not in sys.path:
        sys.path.insert(0, str(extra))

DATAVERSE_HOST = "dataverse.harvard.edu"
# 轻量元数据端点；用 HTTP 探活而不是裸 socket，这样在需要代理的网络里也能正确判定。
PROBE_URL = "https://dataverse.harvard.edu/api/files/4259569"

_NOT_VERIFIED: list[dict[str, str]] = []
_NETWORK_PROBE: tuple[bool, str] | None = None


def network_available(timeout: float = 20.0) -> tuple[bool, str]:
    """探测能否访问 Dataverse；结果在会话内缓存。"""
    global _NETWORK_PROBE
    if os.environ.get("DRUG_LINE_OFFLINE", "").strip().lower() not in ("", "0", "false", "no"):
        return False, "环境变量 DRUG_LINE_OFFLINE 强制离线"
    if _NETWORK_PROBE is None:
        try:
            import requests

            resp = requests.get(PROBE_URL, timeout=timeout, stream=True)
            status = resp.status_code
            resp.close()
        except Exception as exc:  # noqa: BLE001 - 任何网络异常都按「不可达」处理
            _NETWORK_PROBE = (False, f"{type(exc).__name__}: {exc}")
        else:
            _NETWORK_PROBE = (True, "") if status == 200 else (False, f"HTTP {status}")
    return _NETWORK_PROBE


@pytest.fixture(scope="session")
def network() -> bool:
    ok, reason = network_available()
    if not ok:
        pytest.skip(f"NOT_VERIFIED: 无法访问 {DATAVERSE_HOST}（{reason}）")
    return True


@pytest.fixture(scope="session")
def snapshot_dir() -> Path:
    path = ROOT / "data" / "snapshots"
    if not (path / "manifest.json").exists():
        pytest.skip("NOT_VERIFIED: 未找到已提交快照 data/snapshots/manifest.json")
    return path


def _skip_reason(longrepr: object) -> str:
    if isinstance(longrepr, tuple) and len(longrepr) == 3:
        return str(longrepr[2])
    return str(longrepr)


def _sanitize(reason: str) -> str:
    """去掉 URL 与超长文本：上游错误里可能带预签名参数（形似凭据），不写进仓库。"""
    cleaned = re.sub(r"https?://\S+", "<url>", reason.strip())
    return cleaned[:300]


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    if report.skipped and "NOT_VERIFIED" in _skip_reason(report.longrepr):
        _NOT_VERIFIED.append(
            {"nodeid": report.nodeid, "reason": _sanitize(_skip_reason(report.longrepr))}
        )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    payload = {
        "note": "由 pytest 自动生成；列出因缺少网络/快照而被跳过、因此未验证的测试。",
        "exitstatus": int(exitstatus),
        "not_verified_count": len(_NOT_VERIFIED),
        "not_verified": sorted(_NOT_VERIFIED, key=lambda item: item["nodeid"]),
    }
    out = ROOT / "reports" / "verification_status.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
