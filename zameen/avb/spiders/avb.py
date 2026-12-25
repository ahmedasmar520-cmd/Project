import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import scrapy
from scrapy import signals


class ApartmentSpider(scrapy.Spider):
    """Spider to scrape Avalon Communities apartments and pricing."""

    name = "avb"
    allowed_domains = ["avaloncommunities.com"]
    start_urls = ["https://www.avaloncommunities.com/apartment-locations/"]

    _FUSION_XPATH = (
        "//script[@id='fusion-metadata' and "
        "@type='application/javascript']/text()"
    )
    _FUSION_RE = re.compile(
        r"Fusion\.globalContent=(.*?);Fusion\.globalContentConfig"
    )

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._latency_sum = 0.0
        self._latency_count = 0
        # Remove the automatic stopping mechanism since we want it to run until completion
        # The spider will naturally stop when there are no more requests to process

    @classmethod
    def from_crawler(cls, crawler, *args, **kwargs):
        """Connect response and spider_closed signals for summary stats."""
        spider = super().from_crawler(crawler, *args, **kwargs)
        crawler.signals.connect(
            spider._on_response_received, signal=signals.response_received
        )
        crawler.signals.connect(
            spider._on_spider_closed, signal=signals.spider_closed
        )
        return spider

    def _inc_stat(self, key: str, count: int = 1) -> None:
        """Safely increment a crawler stat even in crawler-less unit tests."""
        crawler = getattr(self, "crawler", None)
        if crawler is not None:
            crawler.stats.inc_value(key, count)

    def _extract_fusion_data(self, response) -> dict[str, Any] | None:
        """Extract and decode Fusion.globalContent JSON from a response."""
        script_text = response.xpath(self._FUSION_XPATH).get()
        if not script_text:
            return None

        match = self._FUSION_RE.search(script_text)
        if not match:
            return None

        try:
            data = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            self.logger.warning(
                "Invalid Fusion JSON on %s: %s", response.url, exc
            )
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def _normalize_internal_url(
        response, raw_url: str | None
    ) -> tuple[str | None, str]:
        """Resolve a URL and verify it belongs to avaloncommunities.com."""
        absolute_url = response.urljoin(raw_url or "")
        if not absolute_url.endswith("/"):
            absolute_url += "/"
        host = (urlparse(absolute_url).hostname or "").lower()
        if host == "avaloncommunities.com" or host.endswith(
            ".avaloncommunities.com"
        ):
            return absolute_url, host
        return None, absolute_url

    def _on_response_received(self, response) -> None:
        """Track download latency for every received response."""
        latency = response.meta.get("download_latency")
        if latency is not None:
            self._latency_sum += float(latency)
            self._latency_count += 1

    def _on_spider_closed(self, reason: str) -> None:
        """Log a clean end-of-crawl summary at INFO level."""
        stats = self.crawler.stats.get_stats()
        start_time = stats.get("start_time")
        elapsed = stats.get("elapsed_time_seconds")
        if elapsed is None and start_time is not None:
            if start_time.tzinfo is None:
                start_time = start_time.replace(tzinfo=timezone.utc)
            elapsed = (
                datetime.now(timezone.utc) - start_time
            ).total_seconds()
        elapsed = float(elapsed or 0.0)
        mins, secs = divmod(int(elapsed), 60)
        hours, mins = divmod(mins, 60)

        avg_latency = (
            self._latency_sum / self._latency_count
            if self._latency_count
            else 0.0
        )

        status_prefix = "downloader/response_status_count/"
        status_counts = {
            key.removeprefix(status_prefix): val
            for key, val in sorted(stats.items())
            if key.startswith(status_prefix)
        }
        status_summary = ", ".join(
            f"{code}: {count}" for code, count in status_counts.items()
        ) or "none"

        req_count = stats.get("downloader/request_count", 0)
        resp_count = stats.get("downloader/response_count", 0)
        ok_200 = status_counts.get("200", 0)
        not_found_404 = status_counts.get("404", 0)
        exc_count = stats.get("downloader/exception_count", 0)
        comm_req = stats.get("avb/communities_requested", 0)
        comm_parsed = stats.get("avb/communities_parsed", 0)
        units_req = stats.get("avb/units_requested", 0)
        items_scraped = stats.get("item_scraped_count", 0)

        self.logger.info(
            "\n"
            "================ AVB CRAWL SUMMARY ================\n"
            "Finish reason        : %s\n"
            "Total runtime        : %02dh %02dm %02ds (%.1fs)\n"
            "Requests made        : %s\n"
            "Links crawled (resp) : %s\n"
            "Good responses (200) : %s\n"
            "Not existing (404)   : %s\n"
            "Failed / exceptions  : %s\n"
            "Status breakdown     : %s\n"
            "Avg response time    : %.3fs (%d responses)\n"
            "Communities requested: %s (parsed: %s)\n"
            "Units requested      : %s\n"
            "Items scraped        : %s\n"
            "===================================================",
            reason,
            hours,
            mins,
            secs,
            elapsed,
            req_count,
            resp_count,
            ok_200,
            not_found_404,
            exc_count,
            status_summary,
            avg_latency,
            self._latency_count,
            comm_req,
            comm_parsed,
            units_req,
            items_scraped,
        )

    def _should_stop(self) -> bool:
        """Check if spider should stop based on runtime limit."""
        elapsed = (datetime.now(timezone.utc) - self.start_time).total_seconds()
        return elapsed >= self.max_runtime_seconds

    def parse(self, response):
        """Step 1: Scrape ALL State Links (not just California)."""
        for anchor in response.css("section ul h3 a"):
            href = anchor.attrib.get("href", "")
            label = anchor.css("::text").get("")
            # Remove California filter to scrape all states
            yield response.follow(href, callback=self.parse_state, meta={'referrer': response.url})

    def parse_state(self, response):
        """Step 2: Scrape Communities from State Page JSON."""
        data = self._extract_fusion_data(response)
        if not data:
            return

        communities = (
            (data.get("communityResults") or {})
            .get("communities") or {}
        ).get("items") or []

        for comm in communities:
            comm_url = comm.get("url")
            if not comm_url:
                continue

            internal_url, dropped_url = self._normalize_internal_url(
                response, comm_url
            )
            if not internal_url:
                self.logger.warning("External link dropped: %s", dropped_url)
                continue

            self._inc_stat("avb/communities_requested")
            address_info = comm.get("address") or {}
            # Pass referrer information for better tracking
            yield scrapy.Request(
                internal_url,
                callback=self.parse_community,
                meta={
                    "communityName": comm.get("name"),
                    "city": address_info.get("city"),
                    "state": address_info.get("state"),
                    "zipCode": address_info.get("zip"),
                    "referrer": response.url,
                },
            )

    def parse_community(self, response):
        """Step 3: Scrape Apartment Units from Community Page JSON."""
        # Check if we should stop before processing
        if self._should_stop():
            self.logger.info("Stopping spider due to time limit reached")
            return

        data = self._extract_fusion_data(response)
        if not data:
            return

        meta = response.meta
        self._inc_stat("avb/communities_parsed")
        units = data.get("units") or []
        total_apartments = len(units)
        external_community_id = data.get("communityId")
        address = (data.get("address") or {}).get("addressLine1")
        coordinates = data.get("coordinates") or {}
        latitude = coordinates.get("latitude")
        longitude = coordinates.get("longitude")
        phone = data.get("phone")
        email = data.get("email")
        rating_info = data.get("rating") or {}
        rating = rating_info.get("averageRating")
        total_reviews = rating_info.get("totalReviews")
        community_features = ", ".join(
            f.get("name")
            for f in (data.get("features") or [])
            if f.get("name")
        )
        pet_policy = (data.get("policies") or {}).get("petPolicy")

        shared_community_meta = {
            "communityName": meta.get("communityName"),
            "city": meta.get("city"),
            "state": meta.get("state"),
            "zipCode": meta.get("zipCode"),
            "externalCommunityId": external_community_id,
            "address": address,
            "latitude": latitude,
            "longitude": longitude,
            "phone": phone,
            "email": email,
            "rating": rating,
            "totalReviews": total_reviews,
            "communityFeatures": community_features,
            "petPolicy": pet_policy,
            "totalApartments": total_apartments,
        }

        for unit in units:
            unit_url = unit.get("url")
            if not unit_url:
                continue

            internal_url, dropped_url = self._normalize_internal_url(
                response, unit_url
            )
            if not internal_url:
                self.logger.warning("External unit dropped: %s", dropped_url)
                continue

            self._inc_stat("avb/units_requested")
            floor_number = unit.get("floorNumber")
            # Pass referrer information for better tracking
            yield scrapy.Request(
                internal_url,
                callback=self.parse_apartment,
                meta={
                    **shared_community_meta,
                    "externalUnitId": unit.get("unitId"),
                    "apartmentNumber": unit.get("unitName")
                    or unit.get("name"),
                    "floorNumber": (
                        str(floor_number)
                        if floor_number is not None
                        else None
                    ),
                    "floorPlanName": (unit.get("floorPlan") or {}).get("name"),
                    "unitStatus": unit.get("unitStatus"),
                    "furnishStatus": unit.get("furnishStatus"),
                    "availableDate": unit.get("availableDateUnfurnished"),
                    "virtualTourUrl": (unit.get("virtualTour") or {}).get(
                        "space"
                    ),
                    "bedrooms": unit.get("bedroomNumber"),
                    "bathrooms": unit.get("bathroomNumber"),
                    "squareFeet": unit.get("squareFeet"),
                    "referrer": response.url,
                },
            )

    def parse_apartment(self, response):
        """Step 4: Unpack Pricing Matrix and Unit Details."""
        data = self._extract_fusion_data(response)
        if not data:
            return

        meta = response.meta
        unit_features = data.get("unitFeatures") or []
        amenities = ", ".join(
            f.get("name") for f in unit_features if f.get("name")
        )

        promotions = data.get("promotions") or []
        promo_text = (
            ", ".join(
                p.get("promotionTitle")
                for p in promotions
                if p.get("promotionTitle")
            )
            or "None"
        )

        base_item = {
            "externalCommunityId": meta.get("externalCommunityId"),
            "communityName": meta.get("communityName"),
            "address": meta.get("address"),
            "city": meta.get("city"),
            "state": meta.get("state"),
            "zipCode": meta.get("zipCode"),
            "latitude": meta.get("latitude"),
            "longitude": meta.get("longitude"),
            "phone": meta.get("phone"),
            "email": meta.get("email"),
            "rating": meta.get("rating"),
            "totalReviews": meta.get("totalReviews"),
            "communityFeatures": meta.get("communityFeatures"),
            "petPolicy": meta.get("petPolicy"),
            "totalApartments": meta.get("totalApartments"),
            "externalUnitId": meta.get("externalUnitId"),
            "apartmentNumber": meta.get("apartmentNumber"),
            "floorNumber": meta.get("floorNumber"),
            "floorPlanName": meta.get("floorPlanName"),
            "unitStatus": meta.get("unitStatus"),
            "furnishStatus": meta.get("furnishStatus"),
            "availableDate": meta.get("availableDate"),
            "virtualTourUrl": meta.get("virtualTourUrl"),
            "bedrooms": meta.get("bedrooms"),
            "bathrooms": meta.get("bathrooms"),
            "squareFeet": meta.get("squareFeet"),
            "amenities": amenities,
            "apartmentUrl": response.url,
            "activePromotions": promo_text,
        }

        unit_data = data.get("unit") or {}
        pricing_matrix = (
            unit_data.get("unitRentPrice") or {}
        ).get("pricesPerMoveinDate") or []

        for date_entry in pricing_matrix:
            move_in_date = date_entry.get("moveInDate")
            terms_dict = date_entry.get("pricesPerTerms") or {}

            for term_months, price_details in terms_dict.items():
                try:
                    lease_term = int(term_months)
                except (TypeError, ValueError):
                    continue

                base_price = price_details.get("price")
                net_price = price_details.get("netEffectivePrice")
                total_price = price_details.get("totalPrice")
                furnished_price = price_details.get("furnishedPrice")

                discount = 0
                if base_price and net_price and base_price > net_price:
                    discount = base_price - net_price

                yield {
                    **base_item,
                    "moveInDate": move_in_date,
                    "leaseTermMonths": lease_term,
                    "baseRent": base_price,
                    "discountAmount": discount,
                    "netEffectiveRent": net_price,
                    "totalMonthlyPrice": total_price,
                    "furnishedRent": furnished_price,
                    "isFurnishedAvailable": bool(furnished_price),
                }


if __name__ == "__main__":
    from scrapy.crawler import CrawlerProcess
    from scrapy.utils.project import get_project_settings

    project_root = Path(__file__).resolve().parents[2]
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    os.chdir(project_root)
    os.environ.setdefault("SCRAPY_SETTINGS_MODULE", "avb.settings")

    settings = get_project_settings()
    timeout = int(os.getenv("CLOSESPIDER_TIMEOUT", "0"))
    if timeout > 0:
        settings.set("CLOSESPIDER_TIMEOUT", timeout)
    process = CrawlerProcess(settings)
    process.crawl(ApartmentSpider)
    process.start()
