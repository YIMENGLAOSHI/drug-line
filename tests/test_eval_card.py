"""评测层测试：卡片 schema、泄漏审计、确定性、与已提交指标表一致、RIA 复核、边界。

重建类测试只用最小的 Caco2_Wang（秒级），全量重算由 CI 的 `python -m eval.card verify` 负责。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from eval import card as C
from eval import audit as A
from eval.card_schema import load_schema, validate_card

ROOT = Path(__file__).resolve().parents[1]
CARDS_DIR = ROOT / "reports" / "benchmark_cards"
SCHEMA = load_schema(C.SCHEMA_PATH)
SMALL = "Caco2_Wang"


def _committed_cards() -> dict[str, dict]:
    cards = {}
    for path in sorted(CARDS_DIR.glob("*.card.json")):
        card = json.loads(path.read_text(encoding="utf-8"))
        cards[card["dataset"]["name"]] = card
    return cards


def test_committed_cards_exist_for_all_datasets():
    cards = _committed_cards()
    assert set(cards) == set(C.ts.DATASETS)
    assert (CARDS_DIR / C.MANIFEST_NAME).exists()


def test_schema_validates_committed_cards():
    for name, card in _committed_cards().items():
        assert validate_card(card, SCHEMA) == [], name


def test_schema_rejects_broken_cards():
    card = _committed_cards()[SMALL]

    missing = json.loads(json.dumps(card))
    missing.pop("leakage_screening")
    assert any("缺少必填字段" in error for error in validate_card(missing, SCHEMA))

    wrong_type = json.loads(json.dumps(card))
    wrong_type["metrics"]["test"]["rf"]["mae"] = "0.43"
    assert any("类型应为" in error for error in validate_card(wrong_type, SCHEMA))

    extra = json.loads(json.dumps(card))
    extra["surprise"] = 1
    assert any("额外字段" in error for error in validate_card(extra, SCHEMA))

    bad_enum = json.loads(json.dumps(card))
    bad_enum["result_source"]["type"] = "vendor-claim"
    assert any("不在允许集合" in error for error in validate_card(bad_enum, SCHEMA))

    bad_status = json.loads(json.dumps(card))
    bad_status["unverified"][0]["status"] = "VERIFIED"
    assert any("常量" in error for error in validate_card(bad_status, SCHEMA))


def test_manifest_matches_card_files():
    manifest = json.loads((CARDS_DIR / C.MANIFEST_NAME).read_text(encoding="utf-8"))
    assert len(manifest["cards"]) == len(C.ts.DATASETS)
    for entry in manifest["cards"]:
        path = CARDS_DIR / entry["filename"]
        assert path.exists()
        assert entry["sha256"] == C.sha256_file(path)


def test_cards_match_committed_metrics_table():
    """卡片里的 scaffold split 指标必须与已提交的 reports/admet_baseline_metrics.csv 一致。"""
    committed = C.load_committed_metrics()
    for name, card in _committed_cards().items():
        for split_name in ("test", "valid"):
            for model_name in ("mean", "median", "rf"):
                expected = committed[(name, split_name, model_name)]
                actual = card["metrics"][split_name][model_name]
                for field in ("n", "mae", "rmse", "r2", "spearman"):
                    assert C._same_number(actual[field], expected[field]), (
                        f"{name} {split_name}/{model_name}.{field}"
                    )


def test_scaffold_split_has_zero_scaffold_overlap():
    """泄漏审计：scaffold split 下 train↔test 骨架与精确 SMILES 重叠必须为 0。"""
    frame, _ = C.ts.load_snapshot(C.DEFAULT_SNAPSHOTS, C.ts.DATASETS[SMALL]["slug"])
    split = C.ts.scaffold_split(frame, seed=C.ts.DEFAULT_SEED, frac=C.ts.DEFAULT_FRAC)
    stats = A.leakage_audit(split)["train_test"]

    assert stats["scaffold"]["molecule_level"]["rate"] == 0.0
    assert stats["scaffold"]["scaffold_level"]["rate"] == 0.0
    assert stats["exact_smiles"]["rate"] == 0.0
    assert stats["canonical_smiles"]["rate"] == 0.0


def test_random_split_leaks_scaffolds_and_looks_better():
    """对照：随机 split 下存在骨架重叠，且测试集 MAE 更乐观。"""
    card = _committed_cards()[SMALL]
    comparison = card["leakage_screening"]["random_split_comparison"]

    assert comparison["train_test"]["scaffold"]["molecule_level"]["rate"] > 0
    assert comparison["delta_test_mae_rf_random_minus_scaffold"] < 0
    assert card["leakage_screening"]["train_test"]["scaffold"]["molecule_level"]["rate"] == 0.0


def test_leakage_audit_is_deterministic():
    frame, _ = C.ts.load_snapshot(C.DEFAULT_SNAPSHOTS, C.ts.DATASETS[SMALL]["slug"])
    split = C.ts.scaffold_split(frame, seed=C.ts.DEFAULT_SEED, frac=C.ts.DEFAULT_FRAC)
    first = A.leakage_audit(split)
    second = A.leakage_audit(split)
    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)


def test_build_is_deterministic():
    first = C.build_card(SMALL)
    second = C.build_card(SMALL)
    assert C._canonical(first) == C._canonical(second)


def test_rebuilt_card_matches_committed_card():
    rebuilt = C.build_card(SMALL)
    committed = _committed_cards()[SMALL]
    assert C._canonical(rebuilt) == C._canonical(committed)


def test_verify_passes_for_small_dataset():
    problems = C.verify(names=[SMALL])
    assert problems == []


def test_cards_are_clean_ria_claim_records():
    import ria_lint

    for name, card in _committed_cards().items():
        flags = sorted(flag["judgment"] for flag in ria_lint.audit(card))
        assert flags == sorted(card["ria"]["expected_flags"]) == [], name
        assert set(card["ria"]["judgment_mapping"]) == set(C.RIA_JUDGMENTS)


def test_result_source_is_reproduced_not_self_reported():
    for name, card in _committed_cards().items():
        source = card["result_source"]
        assert source["type"] == "reproduced", name
        assert source["self_reported"] is False, name


def test_unverified_items_are_explicit():
    for name, card in _committed_cards().items():
        items = {item["item"] for item in card["unverified"]}
        assert all(item["status"] == "NOT_VERIFIED" for item in card["unverified"]), name
        assert "前瞻性 OOD" in items
        assert "锚点存在性" in items
        assert card["ood"]["prospective_ood"]["status"] == "NOT_VERIFIED"
        assert card["conclusion"]["level"] == "L2"


def test_no_foundation_model_and_surrogate_declared():
    for name, card in _committed_cards().items():
        assert card["model"]["is_foundation_model"] is False, name
        assert card["task"]["endpoint"]["type"] == "surrogate"
        assert card["task"]["endpoint"]["surrogate_declared"] is True
        assert card["claims"][0]["superior_to_humans"] is False
