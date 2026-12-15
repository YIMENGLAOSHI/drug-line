"""依赖钉版测试：requirements 必须全部钉版、与 lock 一致、且与当前环境一致。"""

from __future__ import annotations

import re
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REQ = ROOT / "env" / "requirements.txt"
DEV = ROOT / "env" / "requirements-dev.txt"
LOCK = ROOT / "env" / "requirements.lock.txt"

CORE = {"rdkit", "numpy", "pandas", "scikit-learn", "pytdc"}
PIN_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==([^\s#]+)$")


def _pins(path: Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        match = PIN_RE.match(line)
        assert match, f"{path.name}:{lineno} 未按 `name==version` 钉版：{raw!r}"
        pins[match.group(1).lower()] = match.group(2)
    return pins


def test_core_packages_are_pinned():
    pins = _pins(REQ)
    missing = CORE - set(pins)
    assert not missing, f"requirements.txt 缺少核心钉版：{sorted(missing)}"


def test_lock_matches_requirements():
    if not LOCK.exists():
        pytest.skip("NOT_VERIFIED: 缺少 env/requirements.lock.txt")
    lock = _pins(LOCK)
    for path in (REQ, DEV):
        for name, pinned in _pins(path).items():
            assert lock.get(name) == pinned, f"{path.name} 的 {name}=={pinned} 与 lock 不一致"


def test_installed_versions_match_pins():
    for path in (REQ, DEV):
        for name, pinned in _pins(path).items():
            try:
                installed = version(name)
            except PackageNotFoundError:
                pytest.fail(f"环境未按 {path.name} 安装：缺少 {name}=={pinned}")
            assert installed == pinned, f"{name} 已安装 {installed}，钉版要求 {pinned}"
