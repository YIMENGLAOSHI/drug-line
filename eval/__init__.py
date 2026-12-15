"""drug-line 评测层：benchmark card 的构建、校验与审计。

本包只做评测与披露，不训练基础模型，不产出临床结论。

CLI
---
    python -m eval.card build     # 由快照 + 基线生成 reports/benchmark_cards/*.json 与 docs/BENCHMARK-CARDS.md
    python -m eval.card verify    # schema 校验 + 重算关键数字 + 与已提交指标表一致性 + RIA 判据复核
"""

from pathlib import Path

__version__ = "1.0.0"

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = Path(__file__).resolve().parent / "schemas" / "benchmark_card.schema.json"
