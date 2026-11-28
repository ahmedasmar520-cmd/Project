from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
from sqlalchemy.orm import Session

if __package__ in (None, ""):
    _PROJECT_ROOT = Path(__file__).resolve().parents[1]
    if str(_PROJECT_ROOT) not in sys.path:
        sys.path.insert(0, str(_PROJECT_ROOT))

from avb.models import SQLiteItemWriter, get_engine, init_db  # noqa: E402


def _clean_value(value: Any) -> Any:
    """Convert NaN floats to None for clean SQLite3 insertion."""
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def _clean_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of the dictionary with NaN values converted to None."""
    return {key: _clean_value(val) for key, val in data.items()}


def load_parquet_to_sqlite(
    parquet_path: str | Path = "apartments.parquet",
    db_path: str | Path = "avb.db",
    batch_size: int = 500,
) -> int:
    """Stream Parquet batches into the 3NF SQLite3 database."""
    src = Path(parquet_path)
    if not src.exists():
        raise FileNotFoundError(f"Parquet file not found: {src}")

    parquet_file = pq.ParquetFile(src)
    if parquet_file.metadata.num_rows == 0:
        return 0

    db_str = str(db_path)
    if db_str != ":memory:":
        Path(db_str).parent.mkdir(parents=True, exist_ok=True)

    engine = get_engine(db_str)
    init_db(engine)

    inserted = 0
    try:
        with Session(engine) as session:
            writer = SQLiteItemWriter(session, batch_size=batch_size)
            for batch in parquet_file.iter_batches(batch_size=batch_size):
                for raw in batch.to_pylist():
                    writer.add_item(_clean_dict(raw))
                    inserted += 1
            writer.flush()
    finally:
        engine.dispose()

    return inserted


def _find_latest_parquet(search_dir: Path = Path(".")) -> Path:
    """Return the most recently modified Parquet file in search_dir."""
    files = sorted(
        search_dir.glob("*.parquet"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not files:
        raise FileNotFoundError(
            f"No .parquet files found in {search_dir.resolve()}"
        )
    return files[0]


def main() -> None:
    """CLI entrypoint to load the latest Parquet file into SQLite3."""
    parser = argparse.ArgumentParser(
        description="Load scraped Parquet data into the 3NF SQLite3 database."
    )
    parser.add_argument(
        "--source",
        default=None,
        help="Path to the Parquet file (default: latest *.parquet)",
    )
    parser.add_argument(
        "--db",
        default="avb.db",
        help="Path to the SQLite3 database (default: avb.db)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=500,
        help="Commit batch size (default: 500)",
    )
    args = parser.parse_args()

    source = Path(args.source) if args.source else _find_latest_parquet()
    count = load_parquet_to_sqlite(
        parquet_path=source,
        db_path=args.db,
        batch_size=args.batch_size,
    )
    print(f"Loaded {count} rows from {source} into {args.db}.")


if __name__ == "__main__":
    main()
