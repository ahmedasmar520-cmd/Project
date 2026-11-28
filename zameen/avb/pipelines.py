# Define your item pipelines here
#
# Don't forget to add your pipeline to the ITEM_PIPELINES setting
# See: https://docs.scrapy.org/en/latest/topics/item-pipeline.html

import atexit
import os
from datetime import datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from itemadapter import ItemAdapter
from sqlalchemy.orm import Session

from avb.models import (
    get_engine,
    init_db,
    insert_apartment_price,
    upsert_apartment,
    upsert_community,
)
from avb.to_sql import load_parquet_to_sqlite


class ParquetPipeline:
    """Write scraped items to Zstd-9 Parquet and export to SQLite3 on stop."""

    def __init__(
        self,
        output_path: str | None = None,
        output_dir: str = ".",
        db_path: str = "avb.db",
        batch_size: int = 50,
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
        self.items: list[dict] = []
        self._flushed_count = 0
        self._exported = False

    @classmethod
    def from_crawler(cls, crawler):
        """Instantiate pipeline from Scrapy crawler settings."""
        return cls(
            output_path=crawler.settings.get("PARQUET_OUTPUT_PATH"),
            output_dir=crawler.settings.get("PARQUET_OUTPUT_DIR", "."),
            db_path=crawler.settings.get("SQLITE_DB_PATH", "avb.db"),
            batch_size=crawler.settings.getint("PARQUET_BATCH_SIZE", 50),
            auto_export_sqlite=crawler.settings.getbool(
                "AUTO_EXPORT_SQLITE", True
            ),
            crawler=crawler,
        )

    def open_spider(self) -> None:
        """Initialize timestamped Parquet path and register exit fallback."""
        self.items = []
        self._flushed_count = 0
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
        atexit.register(self._finalize_on_exit)

    def _flush(self) -> None:
        """Atomically write buffered items to a valid Parquet file."""
        if not self.items or len(self.items) == self._flushed_count:
            return

        tmp_path = self.output_path.with_suffix(".parquet.tmp")
        table = pa.Table.from_pylist(self.items)
        pq.write_table(
            table,
            tmp_path,
            compression="zstd",
            compression_level=9,
        )
        os.replace(tmp_path, self.output_path)
        self._flushed_count = len(self.items)

    def _finalize_on_exit(self) -> None:
        """Flush Parquet and load into SQLite3 if stopped unexpectedly."""
        self._flush()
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
        """Buffer each item and flush periodically for crash safety."""
        self.items.append(ItemAdapter(item).asdict())
        self._exported = False
        if len(self.items) - self._flushed_count >= self.batch_size:
            self._flush()
        return item

    def close_spider(self) -> None:
        """Flush remaining items and export Parquet data to SQLite3."""
        self._finalize_on_exit()
        atexit.unregister(self._finalize_on_exit)


class SQLitePipeline:
    """Persist scraped items directly into the 3NF SQLite3 database."""

    def __init__(self, db_path: str = "avb.db") -> None:
        self.db_path = db_path
        self.engine = None
        self.session: Session | None = None
        self._pending = 0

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
        self._pending = 0

    def process_item(self, item):
        """Upsert community and apartment, and insert price snapshot."""
        data = ItemAdapter(item).asdict()
        assert self.session is not None

        community_id = upsert_community(
            self.session,
            {
                "externalCommunityId": data.get("externalCommunityId"),
                "communityName": data.get("communityName"),
                "address": data.get("address"),
                "city": data.get("city"),
                "state": data.get("state"),
                "zipCode": data.get("zipCode"),
                "latitude": data.get("latitude"),
                "longitude": data.get("longitude"),
                "phone": data.get("phone"),
                "email": data.get("email"),
                "rating": data.get("rating"),
                "totalReviews": data.get("totalReviews"),
                "communityFeatures": data.get("communityFeatures"),
                "petPolicy": data.get("petPolicy"),
                "totalApartments": data.get("totalApartments"),
            },
        )

        apartment_id = upsert_apartment(
            self.session,
            {
                "communityId": community_id,
                "externalUnitId": data.get("externalUnitId"),
                "apartmentNumber": data.get("apartmentNumber"),
                "floorNumber": data.get("floorNumber"),
                "floorPlanName": data.get("floorPlanName"),
                "unitStatus": data.get("unitStatus"),
                "furnishStatus": data.get("furnishStatus"),
                "availableDate": data.get("availableDate"),
                "virtualTourUrl": data.get("virtualTourUrl"),
                "bedrooms": data.get("bedrooms"),
                "bathrooms": data.get("bathrooms"),
                "squareFeet": data.get("squareFeet"),
                "amenities": data.get("amenities"),
                "apartmentUrl": data.get("apartmentUrl"),
            },
        )

        insert_apartment_price(
            self.session,
            {
                "apartmentId": apartment_id,
                "moveInDate": data.get("moveInDate"),
                "leaseTermMonths": data.get("leaseTermMonths"),
                "baseRent": data.get("baseRent"),
                "discountAmount": data.get("discountAmount"),
                "netEffectiveRent": data.get("netEffectiveRent"),
                "totalMonthlyPrice": data.get("totalMonthlyPrice"),
                "furnishedRent": data.get("furnishedRent"),
                "isFurnishedAvailable": bool(
                    data.get("isFurnishedAvailable", False)
                ),
                "activePromotions": data.get("activePromotions"),
            },
        )

        self._pending += 1
        if self._pending >= 100:
            self.session.commit()
            self._pending = 0

        return item

    def close_spider(self) -> None:
        """Commit remaining transactions and dispose engine."""
        if self.session is not None:
            self.session.commit()
            self.session.close()
        if self.engine is not None:
            self.engine.dispose()


class AvbPipeline:
    """Default pass-through pipeline."""

    def process_item(self, item):
        return item
