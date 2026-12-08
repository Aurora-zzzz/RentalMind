"""Convert RentalMindAgent's Eval V1 catalog to the current schema."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from rentalmind.evaluation.legacy import DEFAULT_CATALOG, write_migrated_catalog  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate the legacy RentalMind evaluation catalog")
    parser.add_argument("--source", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "data" / "eval" / "migrated_core_scenarios.json")
    args = parser.parse_args()
    output = write_migrated_catalog(args.output, source=args.source)
    print(f"migrated_scenarios={output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
