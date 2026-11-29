# AVB Apartment Scraping Practice Project

## Disclaimer & Intended Use
- **Educational & Practice Purpose Only:** This project is built strictly for personal learning and practicing Python, Scrapy, data normalization (3NF), Parquet compression, and SQLite3 database pipelines.
- **No Commercial Use or Data Selling:** None of the collected data is sold, redistributed, or used for any commercial purpose.
- **Polite Scraping:** The spider obeys `robots.txt` (`ROBOTSTXT_OBEY = True`), limits domain concurrency to `1`, uses a randomized `2s` download delay with AutoThrottle (`2s`–`30s`), and retries politely on transient HTTP errors.

---

## Project Architecture
1. **California Spider ([avb.py](zameen/avb/spiders/avb.py)):**
   - Filters location pages for California communities, extracts community metadata, unit specs, and lease pricing matrices from embedded Fusion JSON, and logs an end-of-crawl summary (`AVB CRAWL SUMMARY`).
2. **Streaming Zstd-9 Parquet Pipeline ([pipelines.py](zameen/avb/pipelines.py)):**
   - Streams scraped rows in batches using `ParquetWriter` with Zstandard (`zstd`) compression level 9 into timestamped `avb_YYYYMMDDHHMMSS.parquet` files.
3. **3NF SQLite3 Models & Loader ([models.py](zameen/avb/models.py), [to_sql.py](zameen/avb/to_sql.py)):**
   - Organizes data into three normalized tables in `avb.db`:
     - **`communities`**: Community details (upserted on location conflict, tracks `createdDate` and `updatedDate`).
     - **`apartments`**: Unit details linked to `communities` via foreign key (upserted on conflict, tracks `createdDate` and `updatedDate`).
     - **`apartment_prices`**: Insert-only lease pricing snapshots linked to `apartments` via foreign key (`createdDate`).
4. **Automated GitHub Actions Workflow ([daily_scrape.yml](.github/workflows/daily_scrape.yml)):**
   - Runs daily on schedule (`23 8 * * *` UTC — 12:23 AM PST / 1:23 AM PDT in California, 1:23 PM PKT), uploads the Parquet file as a 90-day workflow artifact backup, and commits/pushes it to the `data` branch.
