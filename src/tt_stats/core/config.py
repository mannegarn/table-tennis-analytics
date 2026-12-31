"""Application settings loaded from the environment and a local .env file."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from tt_stats.core.clients.china_routes import DEFAULT_CHINA_USER_AGENT
from tt_stats.core.clients.ettu_routes import DEFAULT_ETTU_USER_AGENT
from tt_stats.core.clients.germany_dm_routes import DEFAULT_GERMANY_DM_USER_AGENT
from tt_stats.core.clients.jtta_routes import DEFAULT_JTTA_USER_AGENT
from tt_stats.core.clients.korea_routes import DEFAULT_KOREA_USER_AGENT
from tt_stats.core.clients.mltt_routes import DEFAULT_MLTT_USER_AGENT
from tt_stats.core.clients.multisport_routes import DEFAULT_MULTISPORT_USER_AGENT
from tt_stats.core.clients.pl_superliga_routes import DEFAULT_PL_SUPERLIGA_USER_AGENT
from tt_stats.core.clients.results_ittf_routes import DEFAULT_RESULTS_ITTF_USER_AGENT
from tt_stats.core.clients.russia_routes import DEFAULT_RUSSIA_USER_AGENT
from tt_stats.core.clients.spain_routes import DEFAULT_SPAIN_USER_AGENT
from tt_stats.core.clients.sweden_routes import DEFAULT_SWEDEN_USER_AGENT
from tt_stats.core.clients.tleague_routes import DEFAULT_TLEAGUE_USER_AGENT
from tt_stats.core.clients.ttbl_damen_routes import DEFAULT_TTBL_DAMEN_USER_AGENT
from tt_stats.core.clients.ttbl_routes import DEFAULT_TTBL_USER_AGENT
from tt_stats.core.clients.uk_routes import (
    DEFAULT_UK_NATIONALS_MAX_CONCURRENT_REQUESTS,
    DEFAULT_UK_NATIONALS_MIN_REQUEST_INTERVAL_SECONDS,
    DEFAULT_UK_USER_AGENT,
    UK_NATIONALS_BASE_URL,
    UK_NATIONALS_ORIGIN,
    UK_NATIONALS_REFERER,
)
from tt_stats.core.clients.ukraine_routes import DEFAULT_UKRAINE_USER_AGENT
from tt_stats.core.clients.usa_routes import DEFAULT_USA_USER_AGENT
from tt_stats.core.clients.utt_routes import DEFAULT_UTT_USER_AGENT
from tt_stats.core.clients.wtt_routes import (
    DEFAULT_WTT_API_KEY,
    DEFAULT_WTT_TTU_API_KEY,
    DEFAULT_WTT_USER_AGENT,
)


def project_root() -> Path:
    """Return the repository root for a source or editable checkout.

    This file lives at ``<root>/src/tt_stats/core/config.py``, so three parents
    up from it is the checkout root. That assumption does not hold for a wheel
    install, which is why every setting derived from this path can also be set
    explicitly through the environment.
    """
    return Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    """Runtime configuration for the pipeline.

    Field names map to upper-case environment variables automatically, so
    ``postgres_host`` reads ``POSTGRES_HOST``. Values come from the process
    environment first, then from ``.env``.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Postgres connection parts.
    postgres_user: str = "tt"
    # Required: no default credential is shipped in the repository.
    postgres_password: str
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    postgres_db: str = "tt_stats"

    # Optional full DSN. When set it wins over the individual parts above,
    # which is handy for deployed environments that inject a single URL.
    database_url: str | None = None

    # Integration-test database. Kept separate from the parts above so a test
    # run can never resolve to the collected application database. Both are
    # overridable through TEST_DATABASE_NAME / TEST_DATABASE_URL.
    test_database_name: str = "tt_stats_test"
    test_database_url: str | None = None

    # Ingestion knobs shared by the collectors. WTT and TTBL default to 20
    # concurrent requests, ETTU and results.ittf.com default to 5, TTBL Damen /
    # T.League / Polish Superliga / MLTT / China / UTT / Ukraine / Russia /
    # Korea KSOC / Spain default to 3 (Russia paces at 0.7s across plnt.ttfr.ru
    # and ttfr.ru; KSOC paces at 0.25s; Spain paces at 0.3s), JTTA / UK default
    # to 2, and Sweden / Korea KTTP default to 1 (ttstat.se stalls on concurrent
    # requests; kttp.kr paces at 2.0s), each bounded via the client's asyncio
    # semaphore.
    #
    # ``chunk_size`` is how many units of work (years, events, or matches) are
    # fetched in one batch. It controls commit granularity and progress
    # reporting, not concurrency: ``wtt_max_concurrent_requests`` /
    # ``ttbl_max_concurrent_requests`` bound in-flight requests, while the chunk
    # bounds how much unlanded work one crash can lose and how often the run
    # reports progress.
    wtt_max_concurrent_requests: int = 20
    ttbl_max_concurrent_requests: int = 20
    ttbl_damen_max_concurrent_requests: int = 3
    tleague_max_concurrent_requests: int = 3
    ettu_max_concurrent_requests: int = 5
    pl_superliga_max_concurrent_requests: int = 3
    mltt_max_concurrent_requests: int = 3
    jtta_max_concurrent_requests: int = 2
    uk_max_concurrent_requests: int = 2
    uk_min_request_interval_seconds: float = 0.6
    uk_nationals_max_concurrent_requests: int = (
        DEFAULT_UK_NATIONALS_MAX_CONCURRENT_REQUESTS
    )
    uk_nationals_min_request_interval_seconds: float = (
        DEFAULT_UK_NATIONALS_MIN_REQUEST_INTERVAL_SECONDS
    )
    china_max_concurrent_requests: int = 3
    sweden_max_concurrent_requests: int = 1
    sweden_min_request_interval_seconds: float = 0.2
    results_ittf_max_concurrent_requests: int = 5
    utt_max_concurrent_requests: int = 3
    ukraine_max_concurrent_requests: int = 3
    russia_max_concurrent_requests: int = 3
    russia_min_request_interval_seconds: float = 0.7
    korea_ksoc_max_concurrent_requests: int = 3
    korea_ksoc_min_request_interval_seconds: float = 0.25
    korea_kttp_max_concurrent_requests: int = 1
    korea_kttp_min_request_interval_seconds: float = 2.0
    spain_max_concurrent_requests: int = 3
    spain_min_request_interval_seconds: float = 0.3
    multisport_max_concurrent_requests: int = Field(default=1, ge=1, le=2)
    multisport_min_request_interval_seconds: float = Field(default=0.7, ge=0.5, le=10.0)
    germany_dm_max_concurrent_requests: int = 1
    germany_dm_min_request_interval_seconds: float = 0.5
    usa_max_concurrent_requests: int = 2
    usa_min_request_interval_seconds: float = 0.5
    request_timeout_seconds: float = 40.0
    chunk_size: int = 50
    max_retry_attempts: int = 6
    retry_wait_min_seconds: float = 2.0
    retry_wait_max_seconds: float = 16.0
    request_jitter_seconds: float = 0.01

    # Earliest calendar year the collector considers. The API's first year with
    # any tournaments is 1926 (measured), so this is the floor of a full
    # backfill rather than an arbitrary cut-off. Years already landed below the
    # current year are never fetched again, so this only affects a cold start.
    events_start_year: int = 1926
    ttbl_damen_start_season: int = 2021
    tleague_start_season: int = 2021
    pl_superliga_start_season: int = 2021
    # First MLTT season number collected (Season 1 has no digital schedule/results).
    mltt_start_season: int = 2
    # First JTTA All-Japan archive fiscal year collected (result2020 = Jan 2021).
    jtta_start_fiscal_year: int = 2020
    # First season start year for British Clubs League Premier Division (UK).
    uk_start_season: int = 2021
    # First season start year for Swedish Pingisligan (2021-2022 onward).
    sweden_start_season: int = 2021
    # First calendar year for ITTF-hosted Bornan results (results.ittf.com).
    results_ittf_start_year: int = 2021
    # First India UTT season number collected (Seasons 4-5 have CMS/ID defects).
    utt_start_season: int = 6
    # First calendar start year for Ukrainian competitions (ua-tabletennis.com).
    ukraine_start_year: int = 2021
    # First season/calendar start year for Russian competitions (PLNT & FNTR).
    russia_start_year: int = 2021
    # Comma-separated PLNT league IDs to collect (1=Premier League, 2=Super League).
    russia_plnt_league_ids: str = "1,2"
    # First calendar start year for South Korean competitions (KSOC + KTTP).
    korea_start_year: int = 2021
    # Whether to include KTTP (www.kttp.kr) alongside KSOC during discovery/collection.
    korea_include_kttp: bool = True
    # First season start year for Spanish RFETM Superdivision (2021-2022 onward).
    spain_start_season: int = 2021
    # First calendar year for German National Championships (MKTT archive).
    germany_dm_start_year: int = 2021
    # First calendar year for USA National Championships & US Open (Omnipong).
    usa_start_year: int = 2021

    # Upstream HTTP client defaults. ``user_agent`` overrides all sources when
    # explicitly set; otherwise each client uses its own upstream default.
    wtt_api_key: str = DEFAULT_WTT_API_KEY
    wtt_ttu_api_key: str = DEFAULT_WTT_TTU_API_KEY
    wtt_user_agent: str = DEFAULT_WTT_USER_AGENT
    ttbl_user_agent: str = DEFAULT_TTBL_USER_AGENT
    ttbl_damen_user_agent: str = DEFAULT_TTBL_DAMEN_USER_AGENT
    tleague_user_agent: str = DEFAULT_TLEAGUE_USER_AGENT
    ettu_user_agent: str = DEFAULT_ETTU_USER_AGENT
    pl_superliga_user_agent: str = DEFAULT_PL_SUPERLIGA_USER_AGENT
    mltt_user_agent: str = DEFAULT_MLTT_USER_AGENT
    jtta_user_agent: str = DEFAULT_JTTA_USER_AGENT
    uk_user_agent: str = DEFAULT_UK_USER_AGENT
    uk_nationals_base_url: str = UK_NATIONALS_BASE_URL
    uk_nationals_origin: str = UK_NATIONALS_ORIGIN
    uk_nationals_referer: str = UK_NATIONALS_REFERER
    china_user_agent: str = DEFAULT_CHINA_USER_AGENT
    sweden_user_agent: str = DEFAULT_SWEDEN_USER_AGENT
    results_ittf_user_agent: str = DEFAULT_RESULTS_ITTF_USER_AGENT
    utt_user_agent: str = DEFAULT_UTT_USER_AGENT
    ukraine_user_agent: str = DEFAULT_UKRAINE_USER_AGENT
    russia_user_agent: str = DEFAULT_RUSSIA_USER_AGENT
    korea_user_agent: str = DEFAULT_KOREA_USER_AGENT
    spain_user_agent: str = DEFAULT_SPAIN_USER_AGENT
    multisport_user_agent: str = DEFAULT_MULTISPORT_USER_AGENT
    germany_dm_user_agent: str = DEFAULT_GERMANY_DM_USER_AGENT
    usa_user_agent: str = DEFAULT_USA_USER_AGENT
    user_agent: str | None = None
    verify_ssl: bool = True

    # Gemini Vision API (optional; required only by tt-event-sponsors-identify).
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-3.8-flash"

    # Glicko-2 rating engine defaults (used by tt-glicko-build / make glicko-run).
    # ``glicko_rd_decay_days`` defaults to 30.0 (one monthly rating period per
    # 30 inactive days, growing RD toward initial_rd via Glicko-2 Step 6; set
    # to None or pass --rd-decay-days 0 to disable inactivity decay).
    glicko_initial_rating: float = 1500.0
    glicko_initial_rd: float = 350.0
    glicko_initial_vol: float = 0.06
    glicko_tau: float = 0.5
    glicko_rd_decay_days: float | None = 30.0
    glicko_update_mode: Literal["match", "event", "week"] = "match"
    glicko_separate_gender_pools: bool = True

    # Local-only corrections UI (used by tt-review-ui / make review-ui).
    # Bound strictly to loopback; non-loopback hosts are refused at startup.
    review_ui_host: str = "127.0.0.1"
    review_ui_port: int = 8505

    # Local scratch area for captures, logs and notebooks. Defaults to the
    # repository's ``data/`` directory rather than the current working
    # directory, so running a command from elsewhere cannot scatter files.
    data_dir: Path = Field(default_factory=lambda: project_root() / "data")

    # Numbered SQL migrations. Left unset by default so pure discovery does not
    # require a fully populated Settings object; ``migrations.resolve_migrations_dir``
    # falls back to the repository's ``db/migrations``.
    migrations_dir: Path | None = None

    # Logging. Read by configure_logging() at process entry points.
    # ``log_level`` is the file handler level: the audit trail records
    # everything. ``log_console_level`` keeps routine progress off the
    # terminal, so it cannot collide with the progress bar.
    log_level: str = "INFO"
    log_console_level: str = "WARNING"
    log_json: bool = False

    # Durable log file. Console output always happens; the file handler is the
    # record that survives a closed terminal. It defaults to the repository's
    # ``logs/`` directory for the same reason ``data_dir`` does. Rotation is
    # size based so an unattended backfill cannot fill the disk.
    log_to_file: bool = True
    logs_dir: Path = Field(default_factory=lambda: project_root() / "logs")
    log_file_max_bytes: int = 5_000_000
    log_file_backup_count: int = 3

    def _dsn_for(self, database: str) -> str:
        """Build a connection string from the individual connection parts."""
        return (
            f"postgresql://{self.postgres_user}:{self.postgres_password}"
            f"@{self.postgres_host}:{self.postgres_port}/{database}"
        )

    @property
    def dsn(self) -> str:
        """Return the PostgreSQL connection string for the application database."""
        if self.database_url:
            return self.database_url
        return self._dsn_for(self.postgres_db)

    @property
    def test_dsn(self) -> str:
        """Return the connection string for the isolated integration-test database.

        ``database_url`` is intentionally ignored here: that variable describes
        a deployed application database, and letting it win would silently undo
        the isolation this property exists to provide. Use ``TEST_DATABASE_URL``
        when a single URL must be injected.
        """
        if self.test_database_url:
            return self.test_database_url
        return self._dsn_for(self.test_database_name)


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance.

    Cached so repeated calls do not re-read the environment, and so tests can
    clear the cache when they patch the environment.

    Fields come from the process environment and ``.env``, which is why no
    arguments are passed. The pydantic mypy plugin understands this; pyright
    does not, hence the targeted ignore below.
    """
    return Settings()  # pyright: ignore[reportCallIssue]
