# Define your item pipelines here
#
# Don't forget to add your pipeline to the ITEM_PIPELINES setting
# See: https://docs.scrapy.org/en/latest/topics/item-pipeline.html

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


class ParquetPipeline:
    """Write scraped items to a Zstandard (level 9) compressed Parquet file."""

    def __init__(self, output_path: str = "apartments.parquet") -> None:
        self.output_path = Path(output_path)
        self.items: list[dict] = []

    @classmethod
    def from_crawler(cls, crawler):
        """Instantiate pipeline from Scrapy crawler settings."""
        output_path = crawler.settings.get(
            "PARQUET_OUTPUT_PATH", "apartments.parquet"
        )
        return cls(output_path=output_path)

    def open_spider(self) -> None:
        """Initialize item buffer and ensure output directory exists."""
        self.items = []
        self.output_path.parent.mkdir(parents=True, exist_ok=True)

    def process_item(self, item):
        """Buffer each scraped item as a dictionary."""
        self.items.append(ItemAdapter(item).asdict())
        return item

    def close_spider(self) -> None:
        """Flush buffered items to a Zstandard-compressed Parquet file."""
        if not self.items:
            return

        table = pa.Table.from_pylist(self.items)
        pq.write_table(
            table,
            self.output_path,
            compression="zstd",
            compression_level=9,
        )


class SQLitePipeline:
    """Persist scraped items into the 3NF SQLite3 database."""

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
