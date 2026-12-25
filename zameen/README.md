# AVB Spider - Optimized for All Locations

This spider has been optimized to:
1. Scrape all locations instead of just California
2. Run with higher concurrency (up to 6 requests simultaneously)
3. Include referer headers from previous requests
4. Implement anti-blocking measures
5. Run at 2 PM Pakistani time and complete naturally

## Key Optimizations

### 1. Location Scrape
- Removed California-only filter to scrape all locations
- Now scrapes all states and locations available on avaloncommunities.com

### 2. Performance Improvements
- Increased concurrency to 6 requests per domain (was 1)
- Reduced download delay to 0.5 seconds (was 2 seconds)
- Implemented AutoThrottle with aggressive settings
- Added retry mechanism for better resilience

### 3. Anti-Blocking Measures
- Random user agent rotation
- Referer headers from previous requests
- Anti-blocking middleware with additional headers
- More robust retry logic

### 4. GitHub Actions Configuration
- Scheduled to run at 2 PM Pakistani time (UTC+5:00)
- Runs until completion naturally (no automatic stopping)
- 3-hour timeout to ensure processing completes

## Configuration Details

### Settings Applied:
- `CONCURRENT_REQUESTS = 6`
- `CONCURRENT_REQUESTS_PER_DOMAIN = 6` 
- `DOWNLOAD_DELAY = 0.5`
- `AUTOTHROTTLE_START_DELAY = 0.5`
- `AUTOTHROTTLE_MAX_DELAY = 5`
- `AUTOTHROTTLE_TARGET_CONCURRENCY = 6.0`
- `RETRY_TIMES = 5`
- `RETRY_HTTP_CODES = [429, 500, 502, 503, 504, 522, 524, 408, 403]`

## Running the Spider

To run locally:
```bash
scrapy crawl avb
```

The spider will automatically use the optimized settings from `avb/settings.py` and will run until it has processed all locations and requests.

## Monitoring

The spider will output detailed logging including:
- Summary statistics at completion
- Response times and status codes
- Number of communities and units scraped
- Performance metrics

The spider will automatically stop when there are no more requests to process, regardless of how long it takes.