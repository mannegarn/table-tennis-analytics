# VM Tests

Scripts for verifying upstream API reachability from a remote VPS without
PostgreSQL or a local `.env` file.

## Usage

```bash
make api-smoke-test
```

This runs `vm_tests/api_smoke_test.py`, makes 3 polite read-only requests to
each of the 4 sources (WTT, TTBL, TTBL Damen across `dttb.click-tt.de` and
`mytischtennis.de`, and T.League), prints a pass/fail table with HTTP status
codes and response sizes, and saves reports in `vm_tests/output/` (gitignored).
