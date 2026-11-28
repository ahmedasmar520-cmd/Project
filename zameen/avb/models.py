from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Engine,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    func,
    insert,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
)


class Base(DeclarativeBase):
    """Base class for all ORM models."""


class Community(Base):
    """3NF table for apartment communities (SQLite ON CONFLICT DO UPDATE)."""

    __tablename__ = "communities"
    __table_args__ = (
        UniqueConstraint(
            "communityName",
            "city",
            "state",
            "zipCode",
            name="uq_community_location",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    externalCommunityId: Mapped[str | None] = mapped_column(
        String(100), nullable=True, index=True
    )
    communityName: Mapped[str] = mapped_column(String(255), nullable=False)
    address: Mapped[str | None] = mapped_column(String(255), nullable=True)
    city: Mapped[str] = mapped_column(
        String(120), nullable=False, default="", server_default=""
    )
    state: Mapped[str] = mapped_column(
        String(50), nullable=False, default="", server_default=""
    )
    zipCode: Mapped[str] = mapped_column(
        String(20), nullable=False, default="", server_default=""
    )
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    totalReviews: Mapped[int | None] = mapped_column(Integer, nullable=True)
    communityFeatures: Mapped[str | None] = mapped_column(Text, nullable=True)
    petPolicy: Mapped[str | None] = mapped_column(Text, nullable=True)
    totalApartments: Mapped[int | None] = mapped_column(Integer, nullable=True)
    createdDate: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    updatedDate: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        index=True,
    )

    apartments: Mapped[list[Apartment]] = relationship(
        back_populates="community",
        cascade="all, delete-orphan",
    )


class Apartment(Base):
    """3NF table for apartment units (SQLite ON CONFLICT DO UPDATE)."""

    __tablename__ = "apartments"
    __table_args__ = (
        UniqueConstraint(
            "communityId",
            "apartmentNumber",
            name="uq_community_apartment",
        ),
        UniqueConstraint(
            "apartmentUrl",
            name="uq_apartment_url",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    communityId: Mapped[int] = mapped_column(
        ForeignKey("communities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    externalUnitId: Mapped[str | None] = mapped_column(
        String(100), nullable=True, index=True
    )
    apartmentNumber: Mapped[str] = mapped_column(String(100), nullable=False)
    floorNumber: Mapped[int | None] = mapped_column(Integer, nullable=True)
    floorPlanName: Mapped[str | None] = mapped_column(
        String(120), nullable=True
    )
    unitStatus: Mapped[str | None] = mapped_column(String(80), nullable=True)
    furnishStatus: Mapped[str | None] = mapped_column(
        String(80), nullable=True
    )
    availableDate: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )
    virtualTourUrl: Mapped[str | None] = mapped_column(
        String(512), nullable=True
    )
    bedrooms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bathrooms: Mapped[float | None] = mapped_column(Float, nullable=True)
    squareFeet: Mapped[int | None] = mapped_column(Integer, nullable=True)
    amenities: Mapped[str | None] = mapped_column(Text, nullable=True)
    apartmentUrl: Mapped[str] = mapped_column(String(512), nullable=False)
    createdDate: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )
    updatedDate: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        index=True,
    )

    community: Mapped[Community] = relationship(back_populates="apartments")
    prices: Mapped[list[ApartmentPrice]] = relationship(
        back_populates="apartment",
        cascade="all, delete-orphan",
    )


class ApartmentPrice(Base):
    """3NF table for apartment pricing snapshots (insert-only, no updates)."""

    __tablename__ = "apartment_prices"

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    apartmentId: Mapped[int] = mapped_column(
        ForeignKey("apartments.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    moveInDate: Mapped[str | None] = mapped_column(String(50), nullable=True)
    leaseTermMonths: Mapped[int] = mapped_column(Integer, nullable=False)
    baseRent: Mapped[float | None] = mapped_column(
        Numeric(10, 2), nullable=True
    )
    discountAmount: Mapped[float | None] = mapped_column(
        Numeric(10, 2), nullable=True
    )
    netEffectiveRent: Mapped[float | None] = mapped_column(
        Numeric(10, 2), nullable=True
    )
    totalMonthlyPrice: Mapped[float | None] = mapped_column(
        Numeric(10, 2), nullable=True
    )
    furnishedRent: Mapped[float | None] = mapped_column(
        Numeric(10, 2), nullable=True
    )
    isFurnishedAvailable: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    activePromotions: Mapped[str | None] = mapped_column(Text, nullable=True)
    createdDate: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )

    apartment: Mapped[Apartment] = relationship(back_populates="prices")


def get_engine(db_path: str = "avb.db") -> Engine:
    """Create a SQLite3 engine with foreign key enforcement enabled."""
    engine = create_engine(f"sqlite:///{db_path}")

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine


def init_db(engine: Engine) -> None:
    """Create all 3NF tables and indexes if they do not exist."""
    Base.metadata.create_all(engine)


def upsert_community(session: Session, values: dict[str, Any]) -> int:
    """Insert a community or update it on conflict, returning its row ID."""
    clean_values = {
        **values,
        "city": values.get("city") or "",
        "state": values.get("state") or "",
        "zipCode": values.get("zipCode") or "",
    }
    stmt = sqlite_insert(Community).values(**clean_values)
    stmt = stmt.on_conflict_do_update(
        index_elements=["communityName", "city", "state", "zipCode"],
        set_={
            "externalCommunityId": stmt.excluded.externalCommunityId,
            "address": stmt.excluded.address,
            "latitude": stmt.excluded.latitude,
            "longitude": stmt.excluded.longitude,
            "phone": stmt.excluded.phone,
            "email": stmt.excluded.email,
            "rating": stmt.excluded.rating,
            "totalReviews": stmt.excluded.totalReviews,
            "communityFeatures": stmt.excluded.communityFeatures,
            "petPolicy": stmt.excluded.petPolicy,
            "totalApartments": stmt.excluded.totalApartments,
            "updatedDate": func.now(),
        },
    ).returning(Community.id)
    return session.execute(stmt).scalar_one()


def upsert_apartment(session: Session, values: dict[str, Any]) -> int:
    """Insert an apartment or update it on conflict, returning its row ID."""
    stmt = sqlite_insert(Apartment).values(**values)
    stmt = stmt.on_conflict_do_update(
        index_elements=["communityId", "apartmentNumber"],
        set_={
            "externalUnitId": stmt.excluded.externalUnitId,
            "floorNumber": stmt.excluded.floorNumber,
            "floorPlanName": stmt.excluded.floorPlanName,
            "unitStatus": stmt.excluded.unitStatus,
            "furnishStatus": stmt.excluded.furnishStatus,
            "availableDate": stmt.excluded.availableDate,
            "virtualTourUrl": stmt.excluded.virtualTourUrl,
            "bedrooms": stmt.excluded.bedrooms,
            "bathrooms": stmt.excluded.bathrooms,
            "squareFeet": stmt.excluded.squareFeet,
            "amenities": stmt.excluded.amenities,
            "apartmentUrl": stmt.excluded.apartmentUrl,
            "updatedDate": func.now(),
        },
    ).returning(Apartment.id)
    return session.execute(stmt).scalar_one()


def insert_apartment_price(session: Session, values: dict[str, Any]) -> None:
    """Insert a new apartment price record (insert-only, never updates)."""
    session.execute(insert(ApartmentPrice).values(**values))
