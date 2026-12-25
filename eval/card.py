"""benchmark card：构建（build）与校验（verify）。

    python -m eval.card build    # 由已提交快照 + 基线生成 reports/benchmark_cards/*.json 与 docs/BENCHMARK-CARDS.md
    python -m eval.card verify   # schema 校验 + 重算关键数字 + 与已提交指标表交叉核对 + RIA 判据复核

build 只读快照与钉版环境，不联网；算不出来的写 NOT_VERIFIED，不编数。
卡片同时是一份合法的 RIA 主张记录：顶层 id/product/source/recorded_on/release/evaluation/claims/
model_transparency/regulatory/shadow_definition/metric_flip/withdrawal/anchors 直接供 ria-lint 判据读取。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import platform
import sys
from pathlib import Path
from typing import Any, Sequence

from . import ROOT, SCHEMA_PATH, __version__
from . import audit as A  # noqa: F401  （同时把 src/ 加入 sys.path）
from .card_schema import load_schema, validate_card

import audit_chain as chain  # noqa: E402
import tdc_snapshot as ts  # noqa: E402

CARD_FORMAT_VERSION = "1.0"
DEFAULT_SNAPSHOTS = ROOT / "data" / "snapshots"
DEFAULT_OUT = ROOT / "reports" / "benchmark_cards"
DEFAULT_DOCS = ROOT / "docs" / "BENCHMARK-CARDS.md"
DEFAULT_METRICS_CSV = ROOT / "reports" / "admet_baseline_metrics.csv"
MANIFEST_NAME = "manifest.json"

RIA_JUDGMENTS = (
    "RIA-J-SHADOWDEF",
    "RIA-J-METRICFLIP",
    "RIA-J-COUNTERFACTUAL",
    "RIA-J-REGSTATUS",
    "RIA-J-MODELTRANSPARENCY",
    "RIA-J-ANCHOR",
    "RIA-J-HEADLINE",
    "RIA-J-BENCHLEAK",
    "RIA-J-ENDPOINT",
    "RIA-J-LICENSE",
    "RIA-J-WITHDRAWN",
)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _round(value: float) -> float:
    return round(float(value), 6)


def _card_tool_versions() -> dict[str, str]:
    """卡片里的工具版本。

    解释器只记到 major.minor：本仓钉的是 Python 3.11，不钉补丁版本；
    记录补丁版本会让卡片在不同环境（本地 3.11.16 / CI 3.11.18）之间无法逐字节复算。
    """
    versions = dict(ts.tool_versions())
    versions["python"] = ".".join(platform.python_version_tuple()[:2])
    return versions


# --------------------------------------------------------------------------- 构建


def build_card(name: str, snapshots_dir: Path = DEFAULT_SNAPSHOTS) -> dict[str, Any]:
    spec = ts.DATASETS[name]
    slug = spec["slug"]
    frame, meta = ts.load_snapshot(snapshots_dir, slug)

    seed, frac = ts.DEFAULT_SEED, ts.DEFAULT_FRAC
    split = ts.scaffold_split(frame, seed=seed, frac=frac)
    rsplit = A.random_split(frame, seed, frac)

    model, y_train, bad_train = A.fit_baseline(split["train"])
    X_test, y_test, preds_test, bad_test = A.predict_split(model, y_train, split["test"])
    _, y_valid, preds_valid, bad_valid = A.predict_split(model, y_train, split["valid"])

    rmodel, ry_train, _ = A.fit_baseline(rsplit["train"])
    _, ry_test, rpreds_test, _ = A.predict_split(rmodel, ry_train, rsplit["test"])

    metrics_test = A.metrics_block(y_test, preds_test)
    metrics_valid = A.metrics_block(y_valid, preds_valid)
    random_metrics_test = A.metrics_block(ry_test, rpreds_test)

    leakage = A.leakage_audit(split)
    random_leakage = A.leakage_audit(rsplit)

    mae_mean = metrics_test["mean"]["mae"]
    mae_rf = metrics_test["rf"]["mae"]
    improvement = _round(1.0 - mae_rf / mae_mean)
    h1_pass = bool(mae_rf <= (1.0 - ts.H1_RELATIVE_IMPROVEMENT) * mae_mean)

    upstream = meta["upstream"]
    dataverse_meta = upstream.get("dataverse_metadata") or {}

    card: dict[str, Any] = {
        "card_format_version": CARD_FORMAT_VERSION,
        "card_id": f"drug-line-admet-{slug}",
        "generated_by": {
            "tool": "eval.card",
            "tool_version": __version__,
            "tool_versions": _card_tool_versions(),
        },
        # ---- RIA 主张记录字段（ria-lint 直接读取）----
        "id": f"CLAIM-DRUGLINE-BENCH-{slug.upper()}",
        "product": f"drug-line ADMET 基线（Morgan FP + RandomForest）· {name}",
        "source": f"data/snapshots/{slug}.csv + reports/admet_baseline_metrics.csv（本仓本地复算）",
        "recorded_on": str(meta.get("retrieved_utc", ""))[:10],
        "release": {
            "claims_open": True,
            "code_url": "https://github.com/yimeng2026/drug-line",
            "license": "MIT",
        },
        "evaluation": {
            "leakage_screening": {
                "declared": True,
                "scope": "见 leakage_screening：骨架 / 精确 SMILES / canonical SMILES 重叠 + 随机 split 对照",
            }
        },
        "claims": [
            {
                "text": (
                    f"在 TDC scaffold split（seed={seed}）下，Morgan FP + 随机森林在 {name} 测试集上的 "
                    f"MAE={mae_rf}，低于训练集均值零模型的 MAE={mae_mean}"
                    f"（相对改善 {improvement * 100:.2f}%）"
                ),
                "headline": True,
                "public_benchmark_avg": None,
                "margin_ablation": None,
                "superior_to_humans": False,
                "endpoint": {
                    "type": "surrogate",
                    "measure": spec["target"],
                    "surrogate_declared": True,
                    "note": "体外 ADMET 测量是临床结局的替代终点；本卡不作任何临床或药效结论",
                },
                "synthetic_or_twin_control": False,
                "control_design_declared": False,
            }
        ],
        "model_transparency": {
            "model_drives_claim": True,
            "spec_reproducible": True,
            "third_party_check": False,
            "note": "代码、参数、种子、快照哈希齐备，可独立复算；未做第三方核查",
        },
        "regulatory": {
            "claims_qualified": False,
            "status_declared": False,
            "actual_status": "不适用：本卡不主张任何监管状态",
        },
        "shadow_definition": {
            "present": True,
            "declared": True,
            "note": "测量对象是 TDC 公开基准快照里的体外 ADMET 测量，是临床结局的替身；已在 task.endpoint 与 conclusion 中声明",
        },
        "metric_flip": {
            "claimed_metric": "mae",
            "actual_metric": "mae",
            "declared": True,
            "note": "主指标 MAE 与实算口径一致；rmse / r2 / spearman 为次要指标",
        },
        "withdrawal": {
            "retracted": False,
            "disclosed": True,
            "reason": "本卡不依赖单一文献结论；上游数据集原始文献的撤稿状态未联网核查（见 unverified）",
        },
        "anchors": [
            {
                "kind": "url",
                "value": "TDC 数据文件（抓取来源）",
                "url": upstream["access_url"],
                "verified": None,
                "http_status": None,
                "checked_at": None,
                "note": "离线构建未重新探活；快照期记录了上游 md5",
            },
            {
                "kind": "doi",
                "value": "TDC Dataverse 仓库",
                "doi": str(upstream["doi"]).replace("doi:", ""),
                "verified": None,
                "note": "未在 RIA L0 图谱中命中，未联网核验",
            },
        ],
        # ---- 卡片本体 ----
        "task": {
            "name": f"{spec['target']} 回归",
            "type": spec["task"],
            "entity_col": ts.ENTITY_COL,
            "label_col": ts.LABEL_COL,
            "endpoint": {
                "type": "surrogate",
                "measure": spec["target"],
                "surrogate_declared": True,
                "note": "体外 ADMET 测量 ≠ 临床结局",
            },
        },
        "dataset": {
            "name": name,
            "provider": f"PyTDC {ts.PINNED_TDC_VERSION}",
            "version": {
                "dataverse_dataset_version_id": dataverse_meta.get("dataset_version_id"),
                "tdc_page_declared_size": spec["tdc_page_declared_size"],
                "pytdc": meta["tool_versions"]["pytdc"],
            },
            "snapshot": {
                "path": f"data/snapshots/{slug}.csv",
                "sha256": meta["snapshot"]["sha256"],
                "rows": meta["rows"],
                "columns": meta["columns"],
            },
            "upstream": {
                "repository": upstream["repository"],
                "doi": upstream["doi"],
                "dataverse_file_id": upstream["dataverse_file_id"],
                "access_url": upstream["access_url"],
                "served_md5": upstream["served_md5"],
                "dataverse_declared_md5": upstream["dataverse_declared_md5"],
            },
            "license": {
                "tdc_declared": spec["tdc_declared_license"],
                "dataverse_deposit": spec["dataverse_declared_license"],
                "note": meta["license"]["note"],
            },
            "size_matches_tdc_page": meta["size_matches_tdc_page"],
            "references": spec["references"],
        },
        "split": {
            "primary": {
                "method": "tdc.utils.create_scaffold_split",
                "seed": seed,
                "frac": list(frac),
                "scaffold_definition": A.SCAFFOLD_DEFINITION,
                "sizes": {key: int(len(part)) for key, part in split.items()},
                "unparsed": {"train": bad_train, "valid": bad_valid, "test": bad_test},
                "assigned_rows": int(sum(len(part) for part in split.values())),
            },
            "comparison": {
                "method": "tdc.utils.create_fold",
                "seed": seed,
                "frac": list(frac),
                "sizes": {key: int(len(part)) for key, part in rsplit.items()},
            },
            "rule": "所有模型只在 train 上拟合；valid 不用于任何选择或调参；未使用外部数据",
        },
        "metrics": {
            "primary": "mae",
            "reported": ["mae", "rmse", "r2", "spearman"],
            "source": "reports/admet_baseline_metrics.csv（已提交指标表）",
            "test": metrics_test,
            "valid": metrics_valid,
        },
        "baselines": {
            "zero_model": {"name": "训练集均值", "test": metrics_test["mean"]},
            "naive_model": {"name": "Morgan FP + RandomForestRegressor", "test": metrics_test["rf"]},
            "improvement": {
                "relative_mae_improvement": improvement,
                "h1_threshold": ts.H1_RELATIVE_IMPROVEMENT,
                "h1_pass": h1_pass,
            },
        },
        "model": {
            "name": "RandomForestRegressor",
            "library": "scikit-learn",
            "version": ts.tool_versions()["scikit-learn"],
            "params": dict(ts.RF_PARAMS),
            "features": {
                "type": "morgan_fingerprint",
                "radius": ts.MORGAN_RADIUS,
                "n_bits": ts.MORGAN_NBITS,
                "rdkit": ts.tool_versions()["rdkit"],
            },
            "training_data": "仅 split.primary 的 train 子集",
            "is_foundation_model": False,
            "note": "本轮不训练基础模型，只评测该朴素基线",
        },
        "result_source": {
            "type": "reproduced",
            "self_reported": False,
            "reproduced_by": "drug-line 钉版环境内本地复算（src/tdc_snapshot.py + eval/card.py）",
            "evidence": "reports/admet_baseline_metrics.csv 与本卡数字一致（eval.card verify 断言）",
            "note": "本卡不含任何厂商自报数字；若未来引入自报结果，必须把 type 改为 self_reported",
        },
        "leakage_screening": {
            "declared": True,
            "method": "train↔test 与 train↔valid 的骨架重叠、精确 SMILES 重叠、canonical SMILES 重叠",
            "scaffold_definition": A.SCAFFOLD_DEFINITION,
            "train_test": leakage["train_test"],
            "train_valid": leakage["train_valid"],
            "random_split_comparison": {
                "split": {"method": "tdc.utils.create_fold", "seed": seed, "frac": list(frac)},
                "train_test": random_leakage["train_test"],
                "test_metrics": random_metrics_test,
                "delta_test_mae_rf_random_minus_scaffold": _round(
                    random_metrics_test["rf"]["mae"] - metrics_test["rf"]["mae"]
                ),
            },
        },
        "calibration": {
            "method": (
                "预测值排序后等分 10 箱比较箱内均值预测与均值实测；残差分布统计；"
                "随机森林树间离散度与绝对误差的相关性（不是校准区间）"
            ),
            "residual": A.residual_stats(y_test, preds_test["rf"]),
            "binned": A.binned_calibration(y_test, preds_test["rf"]),
            "uncertainty": A.uncertainty_spread(model, X_test, y_test),
            "probability_calibration": "not_applicable（回归任务）",
        },
        "ood": {
            "setting": "tanimoto_novelty_subset",
            "definition": (
                f"测试集中与任一训练分子的最大 Morgan Tanimoto（radius={ts.MORGAN_RADIUS}, "
                f"fpSize={ts.MORGAN_NBITS}）< {A.NOVELTY_THRESHOLD} 的分子"
            ),
            "threshold": A.NOVELTY_THRESHOLD,
            "computed": A.novelty_report(split["train"], split["test"], y_test, preds_test),
            "prospective_ood": {
                "status": "NOT_VERIFIED",
                "note": "未做时间外推 / 新化学系列 / 新靶点的前瞻性 OOD 评估；本卡只提供相似度新颖子集代理",
            },
        },
        "conclusion": {
            "level": "L2",
            "level_name": "零模型对照通过（可复算）",
            "statement": (
                f"在 TDC scaffold split（seed={seed}）下，Morgan FP + 随机森林在 {name} 测试集上的 MAE "
                f"低于训练集均值零模型，相对改善 {improvement * 100:.2f}%，"
                f"{'达到' if h1_pass else '未达到'}预注册判据。"
            ),
            "max_claimable": "仅可声称：在这份公开基准快照、这个划分与这个朴素模型下的计算结果。",
            "not_claimable": [
                "不得声称药效、临床价值或监管结论",
                "不得把体外 ADMET 测量等同于临床结局",
                "不得把本地复现写成第三方验证",
                "不得升级为 machine_checked：锚点存在性未核验",
            ],
            "upgrade_blockers": [
                "锚点存在性未在本次构建中联网核验",
                "前瞻性 OOD 未做",
                "第三方核查未做",
            ],
        },
        "unverified": [
            {
                "item": "锚点存在性",
                "status": "NOT_VERIFIED",
                "reason": "离线构建未重新探活 URL/DOI；RIA L0 图谱中无对应节点；快照期仅记录了上游 md5",
            },
            {
                "item": "前瞻性 OOD",
                "status": "NOT_VERIFIED",
                "reason": "未做时间外推 / 新化学系列 / 新靶点评估",
            },
            {
                "item": "上游数据集原始文献的撤稿状态",
                "status": "NOT_VERIFIED",
                "reason": "未联网核查",
            },
            {
                "item": "第三方核查",
                "status": "NOT_VERIFIED",
                "reason": "仅有本仓本地复现，无独立第三方复算",
            },
            {
                "item": "不确定度区间校准",
                "status": "NOT_VERIFIED",
                "reason": "只给出树间离散度与误差的相关性，未做共形预测等区间校准",
            },
        ],
        "ria": {
            "expected_flags": [],
            "judgment_mapping": {
                "RIA-J-SHADOWDEF": {"field": "shadow_definition", "status": "declared"},
                "RIA-J-METRICFLIP": {"field": "metric_flip", "status": "declared"},
                "RIA-J-COUNTERFACTUAL": {
                    "field": "claims[0].synthetic_or_twin_control",
                    "status": "not_applicable",
                },
                "RIA-J-REGSTATUS": {"field": "regulatory", "status": "not_applicable"},
                "RIA-J-MODELTRANSPARENCY": {"field": "model_transparency", "status": "declared"},
                "RIA-J-ANCHOR": {"field": "anchors[]", "status": "not_verified"},
                "RIA-J-HEADLINE": {"field": "claims[0].margin_ablation", "status": "not_applicable"},
                "RIA-J-BENCHLEAK": {"field": "evaluation.leakage_screening", "status": "declared"},
                "RIA-J-ENDPOINT": {"field": "claims[0].endpoint", "status": "declared"},
                "RIA-J-LICENSE": {"field": "release", "status": "declared"},
                "RIA-J-WITHDRAWN": {"field": "withdrawal", "status": "not_verified"},
            },
        },
    }
    return card


def build_all(names: Sequence[str] | None = None, snapshots_dir: Path = DEFAULT_SNAPSHOTS) -> dict[str, dict[str, Any]]:
    return {name: build_card(name, snapshots_dir) for name in (names or list(ts.DATASETS))}


# --------------------------------------------------------------------------- 写出


def _dump(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def write_cards(
    cards: dict[str, dict[str, Any]],
    out_dir: Path,
    record: bool = True,
    chain_path: Path | None = None,
    actor: str = ts.DEFAULT_ACTOR,
    authority: str = ts.DEFAULT_AUTHORITY,
) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    entries = []
    for name, card in sorted(cards.items()):
        path = out_dir / f"{ts.DATASETS[name]['slug']}.card.json"
        _dump(path, card)
        entries.append(
            {
                "dataset": name,
                "card_id": card["card_id"],
                "filename": path.name,
                "sha256": sha256_file(path),
                "rows": card["dataset"]["snapshot"]["rows"],
            }
        )
        if record and chain_path is not None:
            snapshot_path = card["dataset"]["snapshot"]["path"]
            chain.append(
                chain_path,
                action="create",
                actor=actor,
                authority=authority,
                artifact=ts._artifact_path(path),
                input_sha256={snapshot_path: card["dataset"]["snapshot"]["sha256"]},
                output_sha256={ts._artifact_path(path): sha256_file(path)},
                note=f"benchmark card 生成（{name}）",
            )
    manifest = {
        "tool": "eval.card",
        "tool_version": __version__,
        "card_format_version": CARD_FORMAT_VERSION,
        "schema": str(SCHEMA_PATH.relative_to(ROOT)),
        "cards": sorted(entries, key=lambda item: item["filename"]),
    }
    _dump(out_dir / MANIFEST_NAME, manifest)
    return manifest


def _fmt(value: Any, digits: int = 4) -> str:
    if value is None:
        return "null"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def write_docs(cards: dict[str, dict[str, Any]], docs_path: Path) -> None:
    lines: list[str] = [
        "# Benchmark Cards（脚本生成，禁止手改）",
        "",
        f"- 生成命令：`python -m eval.card build`（工具版本 {__version__}）",
        f"- 卡片 schema：`{SCHEMA_PATH.relative_to(ROOT)}`",
        "- 工具版本记录到解释器 major.minor（本仓钉 Python 3.11，不钉补丁版本），以保证跨环境逐字节可复算",
        "- 卡片同时是一份合法的 RIA 主张记录，顶层字段直接供 `ria-lint` 判据读取",
        "- 数字全部来自已提交快照 + 钉版环境的本地复算；算不出来的写 `NOT_VERIFIED`",
        "",
        "## 汇总",
        "",
        "| 卡片 | 数据集 | 行数 | train/valid/test | 测试集 MAE（均值零模型） | 测试集 MAE（RF） | 相对改善 | H1 | 骨架重叠率（scaffold） | 骨架重叠率（随机） | 随机−scaffold MAE | 结论等级 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for name, card in sorted(cards.items()):
        sizes = card["split"]["primary"]["sizes"]
        leak = card["leakage_screening"]
        lines.append(
            f"| `{card['card_id']}` | {name} | {card['dataset']['snapshot']['rows']} | "
            f"{sizes['train']}/{sizes['valid']}/{sizes['test']} | "
            f"{_fmt(card['metrics']['test']['mean']['mae'])} | {_fmt(card['metrics']['test']['rf']['mae'])} | "
            f"{card['baselines']['improvement']['relative_mae_improvement'] * 100:.2f}% | "
            f"{'PASS' if card['baselines']['improvement']['h1_pass'] else 'FAIL'} | "
            f"{_fmt(leak['train_test']['scaffold']['molecule_level']['rate'], 4)} | "
            f"{_fmt(leak['random_split_comparison']['train_test']['scaffold']['molecule_level']['rate'], 4)} | "
            f"{_fmt(leak['random_split_comparison']['delta_test_mae_rf_random_minus_scaffold'])} | "
            f"{card['conclusion']['level']} |"
        )

    for name, card in sorted(cards.items()):
        leak = card["leakage_screening"]
        cal = card["calibration"]
        ood = card["ood"]["computed"]
        lines += [
            "",
            f"## {card['card_id']}",
            "",
            f"- 任务：{card['task']['name']}（{card['task']['type']}），终点类型 `{card['task']['endpoint']['type']}`（已声明）",
            f"- 数据集：{card['dataset']['name']}，快照 `{card['dataset']['snapshot']['path']}`，"
            f"sha256 `{card['dataset']['snapshot']['sha256'][:16]}…`，{card['dataset']['snapshot']['rows']} 行",
            f"- 许可：TDC 页面 `{card['dataset']['license']['tdc_declared']}`；Dataverse `{card['dataset']['license']['dataverse_deposit']}`",
            f"- 划分：`{card['split']['primary']['method']}`，seed={card['split']['primary']['seed']}，"
            f"frac={card['split']['primary']['frac']}",
            f"- 被评模型：`{card['model']['name']}`（{card['model']['library']} {card['model']['version']}），"
            f"特征 Morgan FP radius={card['model']['features']['radius']} n_bits={card['model']['features']['n_bits']}",
            f"- 结果来源：`{card['result_source']['type']}`（self_reported={card['result_source']['self_reported']}）",
            "",
            "### 泄漏筛查",
            "",
            f"- train↔test 骨架重叠（分子级）：{_fmt(leak['train_test']['scaffold']['molecule_level']['rate'], 6)}"
            f"（{leak['train_test']['scaffold']['molecule_level']['n_overlap']}/"
            f"{leak['train_test']['scaffold']['molecule_level']['n_other']}）",
            f"- train↔test 精确 SMILES 重叠率：{_fmt(leak['train_test']['exact_smiles']['rate'], 6)}；"
            f"canonical SMILES 重叠率：{_fmt(leak['train_test']['canonical_smiles']['rate'], 6)}",
            f"- 随机 split 对照：骨架重叠率 {_fmt(leak['random_split_comparison']['train_test']['scaffold']['molecule_level']['rate'], 6)}，"
            f"测试集 RF MAE {_fmt(leak['random_split_comparison']['test_metrics']['rf']['mae'])}"
            f"（随机−scaffold = {_fmt(leak['random_split_comparison']['delta_test_mae_rf_random_minus_scaffold'])}）",
            "",
            "### 残差与校准",
            "",
            f"- 残差：mean={_fmt(cal['residual']['mean'])}，std={_fmt(cal['residual']['std'])}，"
            f"median={_fmt(cal['residual']['median'])}，IQR={_fmt(cal['residual']['iqr'])}，"
            f"|残差|>2×RMSE 占比={_fmt(cal['residual']['frac_abs_resid_gt_2rmse'])}",
            f"- 分箱校准（{cal['binned']['n_bins']} 箱）：max|gap|={_fmt(cal['binned']['max_abs_gap'])}，"
            f"mean|gap|={_fmt(cal['binned']['mean_abs_gap'])}",
            f"- 树间离散度 vs 绝对误差 Spearman={_fmt(cal['uncertainty']['spearman_spread_vs_abs_error'])}；"
            f"±1.96×离散度 经验覆盖率={_fmt(cal['uncertainty']['empirical_coverage_at_1p96_spread'])}（不是校准区间）",
            "",
            "### OOD（相似度新颖子集代理）",
            "",
            f"- 定义：{card['ood']['definition']}",
            f"- 新颖子集 n={ood['n_novel']}（占比 {_fmt(ood['novel_rate'])}），"
            f"MAE={_fmt((ood['metrics_novel'] or {}).get('rf', {}).get('mae'))}；"
            f"其余 n={ood['n_test'] - ood['n_novel']}，"
            f"MAE={_fmt((ood['metrics_rest'] or {}).get('rf', {}).get('mae'))}",
            f"- 前瞻性 OOD：{card['ood']['prospective_ood']['status']}（{card['ood']['prospective_ood']['note']}）",
            "",
            "### 结论与未验证项",
            "",
            f"- 结论等级：{card['conclusion']['level']}（{card['conclusion']['level_name']}）",
            f"- 可声称上限：{card['conclusion']['max_claimable']}",
            f"- 升级阻断：{'；'.join(card['conclusion']['upgrade_blockers'])}",
            "",
            "| 未验证项 | 状态 | 原因 |",
            "| --- | --- | --- |",
        ]
        for item in card["unverified"]:
            lines.append(f"| {item['item']} | {item['status']} | {item['reason']} |")

    first = cards[sorted(cards)[0]] if cards else None
    if first is not None:
        lines += [
            "",
            "## 字段与 RIA 判据对齐",
            "",
            "| 判据 | 卡片字段 | 状态 |",
            "| --- | --- | --- |",
        ]
        for judgment in RIA_JUDGMENTS:
            mapping = first["ria"]["judgment_mapping"][judgment]
            lines.append(f"| `{judgment}` | `{mapping['field']}` | {mapping['status']} |")
        lines += [
            "",
            f"期望 flags：`{first['ria']['expected_flags']}`（`python -m eval.card verify` 会用 ria-lint 复核）。",
        ]

    docs_path.parent.mkdir(parents=True, exist_ok=True)
    docs_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------- 校验


def _canonical(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _same_number(left: Any, right: Any) -> bool:
    if left is None and (right is None or (isinstance(right, float) and math.isnan(right))):
        return True
    if right is None and isinstance(left, float) and math.isnan(left):
        return True
    if isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return math.isclose(float(left), float(right), rel_tol=0.0, abs_tol=1e-9)
    return left == right


def load_committed_metrics(path: Path = DEFAULT_METRICS_CSV) -> dict[tuple[str, str, str], dict[str, Any]]:
    import csv

    rows: dict[tuple[str, str, str], dict[str, Any]] = {}
    with open(path, encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            key = (row["dataset"], row["split"], row["model"])
            rows[key] = {
                "n": int(row["n"]),
                "mae": float(row["mae"]),
                "rmse": float(row["rmse"]),
                "r2": float(row["r2"]),
                "spearman": float(row["spearman"]) if row["spearman"] not in ("", "NaN") else None,
            }
    return rows


def verify(
    out_dir: Path = DEFAULT_OUT,
    schema_path: Path = SCHEMA_PATH,
    metrics_csv: Path = DEFAULT_METRICS_CSV,
    snapshots_dir: Path = DEFAULT_SNAPSHOTS,
    names: Sequence[str] | None = None,
) -> list[str]:
    """校验已提交卡片：schema、重算一致性、与指标表一致、RIA 判据复核、不变量。"""
    problems: list[str] = []
    schema = load_schema(schema_path)
    committed_metrics = load_committed_metrics(metrics_csv)
    rebuilt = build_all(names, snapshots_dir)

    manifest_path = out_dir / MANIFEST_NAME
    if not manifest_path.exists():
        return [f"缺少 {manifest_path}"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    listed = {entry["dataset"]: entry for entry in manifest.get("cards", [])}

    for name, card in sorted(rebuilt.items()):
        slug = ts.DATASETS[name]["slug"]
        path = out_dir / f"{slug}.card.json"
        if not path.exists():
            problems.append(f"{name}: 缺少卡片文件 {path.name}")
            continue
        try:
            committed = json.loads(path.read_text(encoding="utf-8"))
            problems += _check_card(name, committed, card, schema, committed_metrics, listed.get(name), path)
        except Exception as exc:  # noqa: BLE001 - 卡片损坏时报告问题，而不是抛栈
            problems.append(f"{name}: 卡片校验异常 {type(exc).__name__}: {exc}")

    if names is None:
        for dataset in sorted(set(listed) - set(rebuilt)):
            problems.append(f"{dataset}: manifest 收录但未重算（不在本次数据集列表中）")

    return problems


def _check_card(
    name: str,
    committed: dict[str, Any],
    rebuilt: dict[str, Any],
    schema: dict[str, Any],
    committed_metrics: dict[tuple[str, str, str], dict[str, Any]],
    manifest_entry: dict[str, Any] | None,
    path: Path,
) -> list[str]:
    """单张卡片的全部校验项。"""
    problems: list[str] = []

    problems += [f"{name}: schema {error}" for error in validate_card(committed, schema)]

    if _canonical(committed) != _canonical(rebuilt):
        problems.append(f"{name}: 重算结果与已提交卡片不一致（关键数字漂移）")

    if manifest_entry is None:
        problems.append(f"{name}: manifest 未收录")
    elif manifest_entry.get("sha256") != sha256_file(path):
        problems.append(f"{name}: manifest sha256 与卡片文件不一致")

    # 与已提交指标表交叉核对（scaffold split 的 valid/test × mean/median/rf）
    for split_name in ("test", "valid"):
        for model_name in ("mean", "median", "rf"):
            key = (name, split_name, model_name)
            if key not in committed_metrics:
                problems.append(f"{name}: 指标表缺少 {key}")
                continue
            expected = committed_metrics[key]
            actual = committed["metrics"][split_name][model_name]
            for field in ("n", "mae", "rmse", "r2", "spearman"):
                if not _same_number(actual[field], expected[field]):
                    problems.append(
                        f"{name}: {split_name}/{model_name}.{field} 与指标表不一致"
                        f"（卡片 {actual[field]}，指标表 {expected[field]}）"
                    )

    # 不变量：scaffold split 的 train↔test 骨架重叠必须为 0
    rate = committed["leakage_screening"]["train_test"]["scaffold"]["molecule_level"]["rate"]
    if rate != 0:
        problems.append(f"{name}: scaffold split 的 train↔test 骨架重叠率应为 0，实际 {rate}")

    # 结果来源：复现值不得写成自报
    source = committed["result_source"]
    if source["type"] == "reproduced" and source["self_reported"] is not False:
        problems.append(f"{name}: result_source 自相矛盾（reproduced 但 self_reported 不为 false）")

    # 未验证项必须显式标注
    for item in committed["unverified"]:
        if item["status"] != "NOT_VERIFIED":
            problems.append(f"{name}: 未验证项 {item['item']} 的状态应为 NOT_VERIFIED")

    # RIA 判据复核
    try:
        import ria_lint
    except ImportError:  # pragma: no cover - 环境未装 ria-lint 时不阻塞 schema/重算校验
        problems.append(f"{name}: 未安装 ria-lint，无法复核 RIA 判据")
        return problems

    flags = sorted(flag["judgment"] for flag in ria_lint.audit(committed))
    expected_flags = sorted(committed["ria"]["expected_flags"])
    if flags != expected_flags:
        problems.append(f"{name}: RIA flags 与期望不符，期望 {expected_flags}，实际 {flags}")
    return problems


# --------------------------------------------------------------------------- CLI


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m eval.card", description="benchmark card 构建与校验")
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="由快照 + 基线生成卡片与文档（离线）")
    p_build.add_argument("--snapshots", type=Path, default=DEFAULT_SNAPSHOTS)
    p_build.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p_build.add_argument("--docs", type=Path, default=DEFAULT_DOCS)
    p_build.add_argument("--datasets", nargs="*", default=None)
    p_build.add_argument("--chain", type=Path, default=chain.DEFAULT_CHAIN, help="追加式哈希链 JSONL 路径")
    p_build.add_argument("--actor", default=ts.DEFAULT_ACTOR, help="写入哈希链的操作者标识")
    p_build.add_argument("--authority", default=ts.DEFAULT_AUTHORITY, help="写入哈希链的权限依据")
    p_build.add_argument("--no-record", action="store_true", help="不写哈希链（仅用于调试）")

    p_verify = sub.add_parser("verify", help="schema 校验 + 重算关键数字 + 与指标表一致 + RIA 复核")
    p_verify.add_argument("--out", type=Path, default=DEFAULT_OUT)
    p_verify.add_argument("--schema", type=Path, default=SCHEMA_PATH)
    p_verify.add_argument("--metrics", type=Path, default=DEFAULT_METRICS_CSV)
    p_verify.add_argument("--snapshots", type=Path, default=DEFAULT_SNAPSHOTS)
    p_verify.add_argument("--datasets", nargs="*", default=None)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "build":
        cards = build_all(args.datasets, args.snapshots)
        manifest = write_cards(
            cards,
            args.out,
            record=not args.no_record,
            chain_path=args.chain,
            actor=args.actor,
            authority=args.authority,
        )
        write_docs(cards, args.docs)
        for name, card in sorted(cards.items()):
            print(
                f"[eval.card] {card['card_id']}: test MAE mean={card['metrics']['test']['mean']['mae']} "
                f"rf={card['metrics']['test']['rf']['mae']} "
                f"改善={card['baselines']['improvement']['relative_mae_improvement'] * 100:.2f}% "
                f"H1={'PASS' if card['baselines']['improvement']['h1_pass'] else 'FAIL'}"
            )
        print(f"[eval.card] 写出 {len(manifest['cards'])} 张卡片 -> {args.out}；文档 -> {args.docs}")
        return 0

    problems = verify(args.out, args.schema, args.metrics, args.snapshots, args.datasets)
    if problems:
        for problem in problems:
            print(f"[eval.card] FAIL {problem}")
        return 1
    print(f"[eval.card] OK {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
