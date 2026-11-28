import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import scrapy
from scrapy import signals


class ApartmentSpider(scrapy.Spider):
    """Spider to scrape Avalon Communities apartments and pricing."""

    name = "avb"
    allowed_domains = ["avaloncommunities.com"]
    start_urls = ["https://www.avaloncommunities.com/apartment-locations/"]

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._latency_sum = 0.0
        self._latency_count = 0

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

    def parse(self, response):
        """Step 1: Scrape State Links (California only)"""
        for anchor in response.css("section ul h3 a"):
            href = anchor.attrib.get("href", "")
            label = anchor.css("::text").get("")
            if (
                "california" in href.lower()
                or "california" in label.lower()
            ):
                yield response.follow(href, callback=self.parse_state)

    def parse_state(self, response):
        """Step 2: Scrape Communities from State Page JSON"""
        script_text = response.xpath(
            "//script[@id='fusion-metadata' and "
            "@type='application/javascript']/text()"
        ).get()
        if not script_text:
            return

        pattern = r"Fusion\.globalContent=(.*?);Fusion\.globalContentConfig"
        match = re.search(pattern, script_text)
        if not match:
            return

        data = json.loads(match.group(1))
        communities = (
            data.get("communityResults", {})
            .get("communities", {})
            .get("items", [])
        )

        for comm in communities:
            comm_url = comm.get("url")
            if not comm_url:
                continue

            absolute_url = response.urljoin(comm_url)
            if not absolute_url.endswith("/"):
                absolute_url += "/"

            if "avaloncommunities.com" in absolute_url:
                if hasattr(self, "crawler"):
                    self.crawler.stats.inc_value("avb/communities_requested")
                address_info = comm.get("address") or {}
                yield scrapy.Request(
                    absolute_url,
                    callback=self.parse_community,
                    meta={
                        "communityName": comm.get("name"),
                        "city": address_info.get("city"),
                        "state": address_info.get("state"),
                        "zipCode": address_info.get("zip"),
                    },
                )
            else:
                print(f"External link dropped: {absolute_url}")

    def parse_community(self, response):
        """Step 3: Scrape Apartment Units from Community Page JSON"""
        meta = response.meta
        script = response.xpath(
            "//script[@id='fusion-metadata' and "
            "@type='application/javascript']/text()"
        ).get()
        if not script:
            return

        pattern = r"Fusion\.globalContent=(.*?);Fusion\.globalContentConfig"
        match = re.search(pattern, script)
        if not match:
            return

        data = json.loads(match.group(1))
        if hasattr(self, "crawler"):
            self.crawler.stats.inc_value("avb/communities_parsed")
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
            [
                f.get("name")
                for f in (data.get("features") or [])
                if f.get("name")
            ]
        )
        pet_policy = (data.get("policies") or {}).get("petPolicy")

        for unit in units:
            unit_url = unit.get("url")
            if not unit_url:
                continue

            absolute_url = response.urljoin(unit_url)
            if not absolute_url.endswith("/"):
                absolute_url += "/"

            if "avaloncommunities.com" in absolute_url:
                if hasattr(self, "crawler"):
                    self.crawler.stats.inc_value("avb/units_requested")
                yield scrapy.Request(
                    absolute_url,
                    callback=self.parse_apartment,
                    meta={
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
                        "externalUnitId": unit.get("unitId"),
                        "apartmentNumber": unit.get("unitName")
                        or unit.get("name"),
                        "floorNumber": unit.get("floorNumber"),
                        "floorPlanName": (unit.get("floorPlan") or {}).get(
                            "name"
                        ),
                        "unitStatus": unit.get("unitStatus"),
                        "furnishStatus": unit.get("furnishStatus"),
                        "availableDate": unit.get("availableDateUnfurnished"),
                        "virtualTourUrl": (unit.get("virtualTour") or {}).get(
                            "space"
                        ),
                        "bedrooms": unit.get("bedroomNumber"),
                        "bathrooms": unit.get("bathroomNumber"),
                        "squareFeet": unit.get("squareFeet"),
                    },
                )
            else:
                print(f"External unit dropped: {absolute_url}")

    def parse_apartment(self, response):
        """Step 4: Unpack Pricing Matrix and Unit Details"""
        meta = response.meta
        script = response.xpath(
            "//script[@id='fusion-metadata' and "
            "@type='application/javascript']/text()"
        ).get()
        if not script:
            return

        pattern = r"Fusion\.globalContent=(.*?);Fusion\.globalContentConfig"
        match = re.search(pattern, script)
        if not match:
            return

        data = json.loads(match.group(1))

        unit_features = data.get("unitFeatures", [])
        amenities = ", ".join(
            [f.get("name") for f in unit_features if f.get("name")]
        )

        promotions = data.get("promotions", [])
        promo_text = (
            ", ".join(
                [
                    p.get("promotionTitle")
                    for p in promotions
                    if p.get("promotionTitle")
                ]
            )
            if promotions
            else "None"
        )

        unit_data = data.get("unit", {})
        pricing_matrix = unit_data.get("unitRentPrice", {}).get(
            "pricesPerMoveinDate", []
        )

        for date_entry in pricing_matrix:
            move_in_date = date_entry.get("moveInDate")
            terms_dict = date_entry.get("pricesPerTerms", {})

            for term_months, price_details in terms_dict.items():
                base_price = price_details.get("price")
                net_price = price_details.get("netEffectivePrice")
                total_price = price_details.get("totalPrice")
                furnished_price = price_details.get("furnishedPrice")

                discount = 0
                if base_price and net_price and base_price > net_price:
                    discount = base_price - net_price

                yield {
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
                    "moveInDate": move_in_date,
                    "leaseTermMonths": int(term_months),
                    "baseRent": base_price,
                    "discountAmount": discount,
                    "netEffectiveRent": net_price,
                    "totalMonthlyPrice": total_price,
                    "furnishedRent": furnished_price,
                    "isFurnishedAvailable": bool(furnished_price),
                    "activePromotions": promo_text,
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
