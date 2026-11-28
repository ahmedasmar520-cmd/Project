# AVB Apartment Scraping Practice Project

## Disclaimer & Intended Use
- **Educational & Practice Purpose Only:** This project is built strictly for personal learning and practicing Python, Scrapy, data normalization (3NF), Parquet compression, and SQLite3 database pipelines.
- **No Commercial Use or Data Selling:** None of the collected data is sold, redistributed, or used for any commercial purpose.
- **Polite & Limited Runs:** The spider obeys `robots.txt` (`ROBOTSTXT_OBEY = True`), uses a 1-second download delay (`CONCURRENT_REQUESTS_PER_DOMAIN = 1`), and is never run for more than 5 minutes during practice sessions.

---

## What This Project Does (In Simple Language)
1. **Collects Apartment Data (`avb` spider):**
   - Visits apartment location pages, extracts community details (name, address, coordinates, rating, pet policy, features), unit details (unit number, floor, bedrooms, bathrooms, square feet, availability), and lease pricing options.
2. **Saves Compressed Data (`ParquetPipeline`):**
   - Stores scraped records into a compact `apartments.parquet` file using Zstandard (`zstd`) compression level 9.
3. **Stores Normalized Data in SQLite3 (`SQLitePipeline` & `models.py`):**
   - Organizes the data into three linked tables (Third Normal Form / 3NF) in `avb.db`:
     - **`communities`**: Stores community info (updates existing records on conflict, tracks `createdDate` and `updatedDate`).
     - **`apartments`**: Stores unit info linked to a community via foreign key (updates existing records on conflict, tracks `createdDate` and `updatedDate`).
     - **`apartment_prices`**: Stores price snapshots linked to an apartment via foreign key (insert-only history with `createdDate`).

---

## What We Are Thinking of Adding Next
- Basic data analysis and price-trend exploration using `pandas` / `duckdb` on the Parquet and SQLite3 outputs.
- Automated unit tests with mock HTML responses to verify spider parsing without hitting live pages.
- Clean CLI/logging summaries after short practice runs.
