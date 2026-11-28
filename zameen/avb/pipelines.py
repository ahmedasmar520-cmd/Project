# Define your item pipelines here
#
# Don't forget to add your pipeline to the ITEM_PIPELINES setting
# See: https://docs.scrapy.org/en/latest/topics/item-pipeline.html

import atexit
import os
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from itemadapter import ItemAdapter
from sqlalchemy.orm import Session

from avb.models import SQLiteItemWriter, get_engine, init_db
from avb.to_sql import load_parquet_to_sqlite

AVB_PARQUET_SCHEMA = pa.schema(
    [
        ("externalCommunityId", pa.string()),
        ("communityName", pa.string()),
        ("address", pa.string()),
        ("city", pa.string()),
        ("state", pa.string()),
        ("zipCode", pa.string()),
        ("latitude", pa.float64()),
        ("longitude", pa.float64()),
        ("phone", pa.string()),
        ("email", pa.string()),
        ("rating", pa.float64()),
        ("totalReviews", pa.int64()),
        ("communityFeatures", pa.string()),
        ("petPolicy", pa.string()),
        ("totalApartments", pa.int64()),
        ("externalUnitId", pa.string()),
        ("apartmentNumber", pa.string()),
        ("floorNumber", pa.string()),
        ("floorPlanName", pa.string()),
        ("unitStatus", pa.string()),
        ("furnishStatus", pa.string()),
        ("availableDate", pa.string()),
        ("virtualTourUrl", pa.string()),
        ("bedrooms", pa.int64()),
        ("bathrooms", pa.float64()),
        ("squareFeet", pa.int64()),
        ("amenities", pa.string()),
        ("apartmentUrl", pa.string()),
        ("moveInDate", pa.string()),
        ("leaseTermMonths", pa.int64()),
        ("baseRent", pa.float64()),
        ("discountAmount", pa.float64()),
        ("netEffectiveRent", pa.float64()),
        ("totalMonthlyPrice", pa.float64()),
        ("furnishedRent", pa.float64()),
        ("isFurnishedAvailable", pa.bool_()),
        ("activePromotions", pa.string()),
    ]
)
_AVB_FIELD_NAMES = frozenset(AVB_PARQUET_SCHEMA.names)


class ParquetPipeline:
    """Stream items to Zstd-9 Parquet and optionally export to SQLite3."""

    def __init__(
        self,
        output_path: str | None = None,
        output_dir: str = ".",
        db_path: str = "avb.db",
        batch_size: int = 500,
        auto_export_sqlite: bool = True,
        crawler=None,
    ) -> None:
        self._explicit_output_path = output_path
        self.output_dir = Path(output_dir)
        self.output_path = Path(output_path) if output_path else Path(".")
        self.db_path = db_path
        self.batch_size = max(1, batch_size)
        self.auto_export_sqlite = auto_export_sqlite
        self.crawler = crawler
        self.items: list[dict[str, Any]] = []
        self._tmp_path: Path | None = None
        self._writer: pq.ParquetWriter | None = None
        self._schema: pa.Schema | None = None
        self._finalized = False
        self._exported = False

    @classmethod
    def from_crawler(cls, crawler):
        """Instantiate pipeline from Scrapy crawler settings."""
        return cls(
            output_path=crawler.settings.get("PARQUET_OUTPUT_PATH"),
            output_dir=crawler.settings.get("PARQUET_OUTPUT_DIR", "."),
            db_path=crawler.settings.get("SQLITE_DB_PATH", "avb.db"),
            batch_size=crawler.settings.getint("PARQUET_BATCH_SIZE", 500),
            auto_export_sqlite=crawler.settings.getbool(
                "AUTO_EXPORT_SQLITE", True
            ),
            crawler=crawler,
        )

    def open_spider(self) -> None:
        """Initialize timestamped Parquet path and register exit fallback."""
        self.items = []
        self._writer = None
        self._schema = None
        self._finalized = False
        self._exported = False
        if self._explicit_output_path:
            self.output_path = Path(self._explicit_output_path)
        else:
            spider_name = (
                self.crawler.spider.name
                if self.crawler and self.crawler.spider
                else "avb"
            )
            timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
            self.output_path = (
                self.output_dir / f"{spider_name}_{timestamp}.parquet"
            )
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        self._tmp_path = self.output_path.with_suffix(".parquet.tmp")
        atexit.register(self._finalize_on_exit)

    def _flush_batch(self) -> None:
        """Write buffered items as a Parquet row group and free memory."""
        if not self.items or self._tmp_path is None:
            return

        if self._schema is None:
            if set(self.items[0].keys()).issubset(_AVB_FIELD_NAMES):
                self._schema = AVB_PARQUET_SCHEMA
            else:
                self._schema = pa.Table.from_pylist(self.items).schema

        table = pa.Table.from_pylist(self.items, schema=self._schema)
        if self._writer is None:
            self._writer = pq.ParquetWriter(
                self._tmp_path,
                self._schema,
                compression="zstd",
                compression_level=9,
            )
        self._writer.write_table(table)
        self.items.clear()

    def _finalize_on_exit(self) -> None:
        """Flush buffered rows, close ParquetWriter atomically, and export."""
        if self._finalized:
            return
        self._finalized = True

        try:
            self._flush_batch()
        finally:
            if self._writer is not None:
                self._writer.close()
                self._writer = None

        if self._tmp_path is not None and self._tmp_path.exists():
            os.replace(self._tmp_path, self.output_path)

        if (
            self.auto_export_sqlite
            and not self._exported
            and self.output_path.exists()
        ):
            load_parquet_to_sqlite(
                parquet_path=self.output_path,
                db_path=self.db_path,
            )
            self._exported = True

    def process_item(self, item):
        """Buffer each item and stream a Parquet row group at batch_size."""
        self.items.append(ItemAdapter(item).asdict())
        if len(self.items) >= self.batch_size:
            self._flush_batch()
        return item

    def close_spider(self) -> None:
        """Flush remaining items and export Parquet data to SQLite3."""
        self._finalize_on_exit()
        atexit.unregister(self._finalize_on_exit)


class SQLitePipeline:
    """Persist scraped items directly into the 3NF SQLite3 database."""

    def __init__(self, db_path: str = "avb.db", batch_size: int = 100) -> None:
        self.db_path = db_path
        self.batch_size = max(1, batch_size)
        self.engine = None
        self.session: Session | None = None
        self.writer: SQLiteItemWriter | None = None

    @classmethod
    def from_crawler(cls, crawler):
        """Instantiate pipeline from Scrapy crawler settings."""
        db_path = crawler.settings.get("SQLITE_DB_PATH", "avb.db")
        return cls(db_path=db_path)

    def open_spider(self) -> None:
        """Create SQLite3 tables/indexes and open a session."""
        if self.db_path != ":memory:":
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        self.engine = get_engine(self.db_path)
        init_db(self.engine)
        self.session = Session(self.engine)
        self.writer = SQLiteItemWriter(
            self.session, batch_size=self.batch_size
        )

    def process_item(self, item):
        """Upsert community and apartment, and buffer price snapshot."""
        if self.writer is None:
            raise RuntimeError("SQLitePipeline is not initialized.")
        self.writer.add_item(ItemAdapter(item).asdict())
        return item

    def close_spider(self) -> None:
        """Flush remaining transactions and dispose engine."""
        if self.writer is not None:
            self.writer.flush()
            self.writer = None
        if self.session is not None:
            self.session.close()
            self.session = None
        if self.engine is not None:
            self.engine.dispose()
            self.engine = None
