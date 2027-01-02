# VM Tests

Scripts for verifying upstream API and YouTube reachability from a remote VPS
without PostgreSQL or a local `.env` file.

## Usage

```bash
make api-smoke-test
```

This runs `vm_tests/api_smoke_test.py`, makes 68 polite read-only checks across
every scraped host (all 20 match sources, including all 4 WTT Azure Frontdoor
hosts, all 3 TTBL Damen endpoints on `dttb.click-tt.de`, and all 5 China hosts,
plus `yt-dlp` YouTube search, stream resolve, and stream range fetch for
event-sponsor lookup), prints a pass/fail table with HTTP status codes and
response sizes, and saves reports in `vm_tests/output/` (gitignored).
