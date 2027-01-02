SHELL := /bin/bash

# Capture TT_LIVE_API_TESTS before including .env so .env can never enable live
# API calls silently, while both `make test TT_LIVE_API_TESTS=1` and
# `TT_LIVE_API_TESTS=1 make test` still work.
_CLI_OR_ENV_LIVE_API := $(if $(filter environment% command%,$(origin TT_LIVE_API_TESTS)),$(TT_LIVE_API_TESTS))

# Load .env so POSTGRES_* are available to every recipe and exported to
# child processes (dbt reads them via env_var()).
ifneq (,$(wildcard ./.env))
    include .env
    export
endif

# Disable PostgreSQL LLVM JIT for dbt and CLI queries: stacked JSONB
# set-returning functions inflate planner cost estimates into millions and
# make LLVM compile hundreds of functions (~95s wasted per full dbt build).
export PGOPTIONS := $(if $(findstring jit=,$(PGOPTIONS)),$(PGOPTIONS),$(strip $(PGOPTIONS) -c jit=off))

COMPOSE := docker compose

# Optional filters, forwarded to the collectors as flags only when set.
YEARS ?=
SEASONS ?=
LIMIT ?=
EVENT_IDS ?=
EVENT_KEYS ?=
CHAMP_CODES ?=
SLUGS ?=
PLAYER_IDS ?=
PAGES ?=
INCLUDE_UNMATCHED ?=
FETCH_MISSING ?=
APPLY ?=
FORCE ?=
SELECT ?=
TEST_DATABASE_NAME ?= tt_stats_test
TT_LIVE_API_TESTS := $(or $(_CLI_OR_ENV_LIVE_API),0)

ARGS_years := $(if $(YEARS),--years $(YEARS))
ARGS_seasons := $(if $(SEASONS),--seasons $(SEASONS))
ARGS_limit := $(if $(LIMIT),--limit $(LIMIT))
ARGS_events := $(if $(EVENT_IDS),--event-ids $(EVENT_IDS))
ARGS_event_keys := $(if $(EVENT_KEYS),--event-keys $(EVENT_KEYS))
ARGS_champ_codes := $(if $(CHAMP_CODES),--champ-codes $(CHAMP_CODES))
ARGS_slugs := $(if $(SLUGS),--slugs $(SLUGS))
ARGS_players := $(if $(PLAYER_IDS),--player-ids $(PLAYER_IDS))
ARGS_pages := $(if $(PAGES),--pages $(PAGES))
ARGS_multisport_events := $(if $(EVENT_KEYS),--events $(EVENT_KEYS))
ARGS_usa_tournaments := $(if $(EVENT_IDS),--tournaments $(EVENT_IDS))
ARGS_select := $(if $(SELECT),--select $(SELECT))

# WTT/ITTF collectors, in dependency order: calendars first, then sponsors and
# match entries, then match details & commentary in parallel (both read
# match_entries_unpacked), then archived results backfill for 404 details, and
# players last (reads match_details_players_unpacked).
COLLECT_WTT_PRE := events-collect event-sponsors-collect matches-collect
COLLECT_WTT_PARALLEL := match-details-collect match-commentary-collect
COLLECT_WTT_POST := match-details-archived-collect player-details-collect player-directory-collect ittf-players-seed event-sponsors-refresh
COLLECT_SOURCES := collect-wtt collect-ttbl collect-ttbl-damen collect-tleague collect-ettu collect-pl-superliga collect-mltt collect-jtta collect-uk collect-china collect-sweden collect-results-ittf collect-utt collect-ukraine collect-russia collect-korea collect-spain collect-multisport collect-germany-dm collect-usa

# Abort a recipe whose required variable is empty, instead of running it with a
# blank argument. The value comes from .env or the command line.
define require
@test -n "$($(1))" || { printf '%s is empty; set it in .env or pass it on the command line\n' '$(1)' >&2; exit 1; }
endef

# Promote non-ITTF player_profile overrides onto newly resolved canonical keys;
# if any row was promoted, refresh the player identity/dimension marts and
# mart_metadata immediately with --no-write-json (preserving Pass 1's full
# run_results.json and manifest.json for health-report and review-ui).
define sync_profile_keys_and_refresh
	@uv run tt-corrections-sync-profile-keys --exit-code-promoted; sync_rc=$$?; \
	if [ "$$sync_rc" -eq 10 ]; then \
		uv run tt-dbt-run -- build --no-write-json --project-dir dbt --profiles-dir dbt --select "wtt__dim_players int_wtt_player_catalog int_player_identity *__dim_players dim_players mart_metadata" --indirect-selection=cautious; \
	elif [ "$$sync_rc" -ne 0 ]; then \
		exit "$$sync_rc"; \
	fi
endef

.DEFAULT_GOAL := help

# Collectors share one pending queue and one API; never run them side by side.
.NOTPARALLEL:

.PHONY: help setup db-up db-down db-reset db-logs db-psql db-test-psql db-check db-test-check db-migrate events-collect events-unpack events-unpack-preview matches-collect matches-unpack matches-unpack-preview match-details-collect match-details-archived-collect match-details-seed match-commentary-collect event-sponsors-collect event-sponsors-identify event-sponsors-refresh player-details-collect player-directory-collect collect-wtt collect-ttbl collect-all ttbl-discover ttbl-schedule-collect ttbl-matches-collect ttbl-players-collect ttbl-clicktt-fallback-collect ttbl-collect-all ttbl-damen-discover ttbl-damen-schedule-collect ttbl-damen-matches-collect collect-ttbl-damen ttbl-damen-collect-all tleague-discover tleague-schedule-collect tleague-matches-collect tleague-players-collect collect-tleague tleague-collect-all ettu-discover ettu-matches-collect ettu-participants-collect collect-ettu ettu-collect-all pl-superliga-discover pl-superliga-schedule-collect pl-superliga-matches-collect pl-superliga-teams-collect pl-superliga-players-collect collect-pl-superliga pl-superliga-collect-all mltt-discover mltt-schedule-collect mltt-matches-collect collect-mltt mltt-collect-all jtta-discover jtta-timetables-collect jtta-matches-collect collect-jtta jtta-collect-all uk-discover uk-divisions-collect uk-matches-collect uk-nationals-discover uk-nationals-events-collect uk-nationals-results-collect uk-nationals-matches-collect collect-uk uk-collect-all china-discover china-events-collect china-players-collect collect-china china-collect-all sweden-discover sweden-schedule-collect sweden-matches-collect sweden-players-collect sweden-sm-matches-collect sweden-sm-participants-collect collect-sweden sweden-collect-all results-ittf-discover results-ittf-matches-collect collect-results-ittf results-ittf-collect-all utt-discover utt-schedule-collect utt-matches-collect collect-utt utt-collect-all ukraine-discover ukraine-tournaments-collect ukraine-players-collect collect-ukraine ukraine-collect-all russia-discover russia-plnt-collect russia-fntr-details-collect russia-fntr-participants-collect russia-fntr-schedules-collect russia-fntr-game-pages-collect russia-fntr-meetings-collect russia-fntr-players-collect collect-russia russia-collect-all korea-discover korea-ksoc-divisions-collect korea-ksoc-schedules-collect korea-ksoc-matches-collect korea-ksoc-rosters-collect korea-kttp-results-collect korea-kttp-players-collect collect-korea korea-collect-all spain-discover spain-jornadas-collect spain-teams-collect spain-rankings-collect spain-listapar-collect spain-player-histories-collect collect-spain spain-collect-all multisport-discover multisport-pages-collect multisport-reparse collect-multisport multisport-collect-all germany-dm-discover germany-dm-starters-collect germany-dm-schedules-collect germany-dm-draws-collect collect-germany-dm germany-dm-collect-all usa-discover usa-summaries-collect usa-rosters-collect usa-draws-collect collect-usa usa-collect-all ittf-players-seed player-identity-review player-identity-apply corrections-export corrections-restore corrections-guard corrections-import-seeds corrections-sync-profile-keys review-ui update-summary health-report repo-status glicko-run app-refresh app-run web-data web-run web-check rebuild-all refresh-all notebook test test-cov test-integration api-smoke-test dbt-debug dbt-build dbt-run dbt-wtt dbt-ttbl dbt-ttbl-damen dbt-tleague dbt-ettu dbt-pl-superliga dbt-mltt dbt-jtta dbt-uk dbt-china dbt-sweden dbt-results-ittf dbt-utt dbt-ukraine dbt-russia dbt-korea dbt-spain dbt-multisport dbt-germany-dm dbt-usa dbt-test dbt-docs-serve dbt-clean lint lint-sql format typecheck check hooks-install hooks-run

help: ## Show available commands
	@grep -hE '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-30s\033[0m %s\n", $$1, $$2}'

setup: ## Create .env if missing and install dependencies
	@test -f .env || cp .env.example .env
	uv sync

db-up: ## Start PostgreSQL in the background
	$(COMPOSE) up -d

db-down: ## Stop PostgreSQL, keeping data
	$(COMPOSE) down

db-reset: ## Destroy the volume and recreate the database
	$(COMPOSE) down -v
	$(COMPOSE) up -d

db-logs: ## Tail PostgreSQL logs
	$(COMPOSE) logs -f postgres

db-psql: ## Open a psql shell against the warehouse
	$(call require,POSTGRES_DB)
	$(COMPOSE) exec postgres psql -U $(POSTGRES_USER) -d $(POSTGRES_DB)

db-test-psql: ## Open a psql shell against the integration-test database
	$(call require,POSTGRES_DB)
	$(COMPOSE) exec postgres psql -U $(POSTGRES_USER) -d $(TEST_DATABASE_NAME)

db-check: ## Verify the Python to PostgreSQL connection
	uv run tt-db-check

db-test-check: ## Verify the test database exists, is migrated and how many fixture rows it holds
	@$(COMPOSE) exec -T postgres psql -U $(POSTGRES_USER) -d postgres -tAc \
		"SELECT 1 FROM pg_database WHERE datname = '$(TEST_DATABASE_NAME)'" \
		| grep -qx 1 \
		|| { echo "missing database $(TEST_DATABASE_NAME); see db/init/000_create_test_db.sql"; exit 1; }
	@$(COMPOSE) exec -T postgres psql -U $(POSTGRES_USER) -d $(TEST_DATABASE_NAME) -tAc \
		"SELECT format('migrations=%s events_raw=%s events_unpacked=%s match_raw=%s match_unpacked=%s runs=%s', \
			(SELECT count(*) FROM public.schema_version), \
			(SELECT count(*) FROM ingest_wtt.events_by_year_raw), \
			(SELECT count(*) FROM ingest_wtt.events_unpacked), \
			(SELECT count(*) FROM ingest_wtt.match_entries_payloads_raw), \
			(SELECT count(*) FROM ingest_wtt.match_entries_unpacked), \
			(SELECT count(*) FROM ingest_wtt.ingest_runs));"

db-migrate: ## Apply db/migrations to the warehouse
	uv run tt-db-migrate

events-collect: ## Collect the pending calendar years into ingest_wtt.events_by_year_raw
	uv run tt-events-collect $(strip $(ARGS_years) $(ARGS_limit))

events-unpack: ## Backfill-unpack landed calendars into ingest_wtt.events_unpacked
	uv run tt-events-unpack $(ARGS_years)

events-unpack-preview: ## Run the unpack for one year, then roll it back
	uv run tt-events-unpack --years $(or $(YEARS),2023) --dry-run

matches-collect: ## Collect match lists for pending events into ingest_wtt.match_entries_payloads_raw
	uv run tt-matches-collect $(strip $(ARGS_events) $(ARGS_limit))

matches-unpack: ## Backfill-unpack landed match lists into ingest_wtt.match_entries_unpacked
	uv run tt-matches-unpack $(ARGS_events)

matches-unpack-preview: ## Run the match unpack with EVENT_IDS, then roll it back
	$(call require,EVENT_IDS)
	uv run tt-matches-unpack --event-ids $(EVENT_IDS) --dry-run

match-details-collect: ## Collect matchcentre details for pending matches into ingest_wtt.match_details_raw
	uv run tt-match-details-collect $(strip $(ARGS_events) $(ARGS_limit))

match-details-archived-collect: ## Collect archived officialresult.json payloads for pending events into ingest_wtt.match_details_raw
	uv run tt-match-details-archived-collect $(strip $(ARGS_events) $(ARGS_limit))

match-details-seed: ## Seed ingest_wtt.match_details_raw from data/raw/match_details_backup
	uv run tt-match-details-seed

match-commentary-collect: ## Collect match commentary for pending matches into ingest_wtt.match_commentary_raw
	uv run tt-match-commentary-collect $(strip $(ARGS_events) $(ARGS_limit))

event-sponsors-collect: ## Collect sponsor details for pending events into ingest_wtt.event_sponsors_raw
	uv run tt-event-sponsors-collect $(strip $(ARGS_events) $(ARGS_limit))

player-details-collect: ## Collect player details for pending players into ingest_wtt.player_details_raw
	uv run tt-player-details-collect $(strip $(ARGS_players) $(ARGS_limit))

player-directory-collect: ## Collect full WTT player directory into ingest_wtt.player_directory_raw (weekly Monday reset; FORCE=1 to run now)
	uv run tt-player-directory-collect $(strip $(ARGS_pages) $(ARGS_limit) $(if $(filter 1 true yes,$(FORCE)),--force))

collect-wtt: ## Run all WTT and ITTF collectors (details + commentary in parallel); report failures at the end
	@failed=""; \
	for step in $(COLLECT_WTT_PRE); do \
		printf '\n==> %s\n' "$$step"; \
		if $(MAKE) --no-print-directory "$$step"; then \
			printf '    ok\n'; \
		else \
			printf '    failed: %s\n' "$$step" >&2; \
			failed="$$failed $$step"; \
		fi; \
	done; \
	printf '\n==> parallel: %s\n' "$(COLLECT_WTT_PARALLEL)"; \
	pids=""; \
	names=""; \
	for step in $(COLLECT_WTT_PARALLEL); do \
		$(MAKE) --no-print-directory "$$step" & \
		pids="$$pids $$!"; \
		names="$$names $$step"; \
	done; \
	set -- $$names; \
	for pid in $$pids; do \
		step="$$1"; shift; \
		if wait "$$pid"; then \
			printf '    ok: %s\n' "$$step"; \
		else \
			printf '    failed: %s\n' "$$step" >&2; \
			failed="$$failed $$step"; \
		fi; \
	done; \
	for step in $(COLLECT_WTT_POST); do \
		printf '\n==> %s\n' "$$step"; \
		if $(MAKE) --no-print-directory "$$step"; then \
			printf '    ok\n'; \
		else \
			printf '    failed: %s\n' "$$step" >&2; \
			failed="$$failed $$step"; \
		fi; \
	done; \
	if [ -n "$$failed" ]; then \
		printf '\nSome WTT collectors reported failures:%s (see logs/tt_stats.log)\n' "$$failed" >&2; \
		exit 1; \
	fi; \
	printf '\nAll WTT/ITTF collectors finished.\n'

ttbl-discover: ## Discover TTBL Bundesliga and Pokal seasons/gamedays into ingest_ttbl.gameday_targets
	uv run tt-ttbl-discover $(ARGS_seasons)

ttbl-schedule-collect: ## Collect pending TTBL Bundesliga and Pokal gameday schedules into ingest_ttbl.gamedays_raw
	uv run tt-ttbl-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))

ttbl-matches-collect: ## Collect pending finished TTBL Bundesliga and Pokal match payloads into ingest_ttbl.matches_raw
	uv run tt-ttbl-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))

ttbl-players-collect: ## Collect pending TTBL player profiles into ingest_ttbl.players_raw
	uv run tt-ttbl-players-collect $(strip $(ARGS_seasons) $(ARGS_limit))

ttbl-clicktt-fallback-collect: ## Fill empty finished TTBL ties from DTTB click-TT reports into ingest_ttbl.clicktt_matches_raw
	uv run tt-ttbl-clicktt-fallback-collect $(strip $(ARGS_seasons) $(ARGS_limit))

collect-ttbl: ## Run the full TTBL (Bundesliga + Pokal) ingestion pipeline (discover -> schedule -> matches -> click-TT fallback -> players)
	uv run tt-ttbl-discover $(ARGS_seasons)
	uv run tt-ttbl-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-ttbl-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-ttbl-clicktt-fallback-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-ttbl-players-collect $(strip $(ARGS_seasons) $(ARGS_limit))

ttbl-collect-all: collect-ttbl ## Alias for collect-ttbl

ttbl-damen-discover: ## Discover TTBL Damen league and cup groups into ingest_ttbl_damen.group_targets
	uv run tt-ttbl-damen-discover $(ARGS_seasons)

ttbl-damen-schedule-collect: ## Collect pending TTBL Damen league and cup schedules into ingest_ttbl_damen.clicktt_groups_raw
	uv run tt-ttbl-damen-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))

ttbl-damen-matches-collect: ## Collect pending finished TTBL Damen match reports into ingest_ttbl_damen.clicktt_matches_raw
	uv run tt-ttbl-damen-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))

collect-ttbl-damen: ## Run the TTBL Damen ingestion pipeline (discover -> schedule -> matches)
	uv run tt-ttbl-damen-discover $(ARGS_seasons)
	uv run tt-ttbl-damen-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-ttbl-damen-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))

ttbl-damen-collect-all: collect-ttbl-damen ## Alias for collect-ttbl-damen

tleague-discover: ## Discover Japan T.League seasons into ingest_tleague.season_targets
	uv run tt-tleague-discover $(ARGS_seasons)

tleague-schedule-collect: ## Collect pending Japan T.League schedules into ingest_tleague.schedules_raw
	uv run tt-tleague-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))

tleague-matches-collect: ## Collect pending finished Japan T.League tie details into ingest_tleague.matches_raw
	uv run tt-tleague-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))

tleague-players-collect: ## Collect pending Japan T.League player profiles into ingest_tleague.players_raw
	uv run tt-tleague-players-collect $(strip $(ARGS_seasons) $(ARGS_limit))

collect-tleague: ## Run the Japan T.League ingestion pipeline (discover -> schedule -> matches -> players)
	uv run tt-tleague-discover $(ARGS_seasons)
	uv run tt-tleague-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-tleague-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-tleague-players-collect $(strip $(ARGS_seasons) $(ARGS_limit))

tleague-collect-all: collect-tleague ## Alias for collect-tleague

ettu-discover: ## Discover in-scope senior ETTU events and categories into ingest_ettu
	uv run tt-ettu-discover $(ARGS_events)

ettu-matches-collect: ## Collect pending ETTU category matches into ingest_ettu.category_matches_raw
	uv run tt-ettu-matches-collect $(strip $(ARGS_events) $(ARGS_limit))

ettu-participants-collect: ## Collect pending ETTU event participant rosters into ingest_ettu.event_participants_raw
	uv run tt-ettu-participants-collect $(strip $(ARGS_events) $(ARGS_limit))

collect-ettu: ## Run the ETTU ingestion pipeline (discover -> matches -> participants)
	uv run tt-ettu-discover $(ARGS_events)
	uv run tt-ettu-matches-collect $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-ettu-participants-collect $(strip $(ARGS_events) $(ARGS_limit))

ettu-collect-all: collect-ettu ## Alias for collect-ettu

pl-superliga-discover: ## Discover Polish LOTTO Superliga Men and Ekstraklasa Women leagues into ingest_pl_superliga
	uv run tt-pl-superliga-discover $(ARGS_seasons)

pl-superliga-schedule-collect: ## Collect pending Polish league schedules into ingest_pl_superliga.schedules_raw
	uv run tt-pl-superliga-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))

pl-superliga-matches-collect: ## Collect pending Polish team-tie match protocols into ingest_pl_superliga.matches_raw
	uv run tt-pl-superliga-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))

pl-superliga-teams-collect: ## Collect pending Polish club equipment and rosters into ingest_pl_superliga.teams_raw
	uv run tt-pl-superliga-teams-collect $(strip $(ARGS_seasons) $(ARGS_limit))

pl-superliga-players-collect: ## Collect pending Polish player profiles into ingest_pl_superliga.players_raw
	uv run tt-pl-superliga-players-collect $(strip $(ARGS_seasons) $(ARGS_limit))

collect-pl-superliga: ## Run the Polish Superliga/Ekstraklasa ingestion pipeline (discover -> schedule -> matches -> teams -> players)
	uv run tt-pl-superliga-discover $(ARGS_seasons)
	uv run tt-pl-superliga-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-pl-superliga-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-pl-superliga-teams-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-pl-superliga-players-collect $(strip $(ARGS_seasons) $(ARGS_limit))

pl-superliga-collect-all: collect-pl-superliga ## Alias for collect-pl-superliga

mltt-discover: ## Discover in-scope MLTT seasons and weekend schedules into ingest_mltt
	uv run tt-mltt-discover $(ARGS_seasons)

mltt-schedule-collect: ## Collect pending MLTT weekend tie schedules into ingest_mltt.schedule_matches_raw
	uv run tt-mltt-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))

mltt-matches-collect: ## Collect pending MLTT team tie box scores into ingest_mltt.matches_raw
	uv run tt-mltt-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))

collect-mltt: ## Run the MLTT ingestion pipeline (discover -> schedule -> matches)
	uv run tt-mltt-discover $(ARGS_seasons)
	uv run tt-mltt-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-mltt-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))

mltt-collect-all: collect-mltt ## Alias for collect-mltt

jtta-discover: ## Discover All-Japan Championships editions and timetables into ingest_jtta
	uv run tt-jtta-discover $(ARGS_years)

jtta-timetables-collect: ## Collect pending All-Japan daily timetables into ingest_jtta.timetables_raw
	uv run tt-jtta-timetables-collect $(strip $(ARGS_years) $(ARGS_limit))

jtta-matches-collect: ## Collect pending All-Japan MS/WS match sheets into ingest_jtta.matches_raw
	uv run tt-jtta-matches-collect $(strip $(ARGS_years) $(ARGS_limit))

collect-jtta: ## Run the JTTA All-Japan ingestion pipeline (discover -> timetables -> matches)
	uv run tt-jtta-discover $(ARGS_years)
	uv run tt-jtta-timetables-collect $(strip $(ARGS_years) $(ARGS_limit))
	uv run tt-jtta-matches-collect $(strip $(ARGS_years) $(ARGS_limit))

jtta-collect-all: collect-jtta ## Alias for collect-jtta

uk-discover: ## Discover British League Premier divisions into ingest_uk.division_targets
	uv run tt-uk-discover $(ARGS_seasons)

uk-divisions-collect: ## Collect pending British League Premier division fixtures into ingest_uk.division_matches_raw
	uv run tt-uk-divisions-collect $(strip $(ARGS_seasons) $(ARGS_limit))

uk-matches-collect: ## Collect pending British League Premier match cards into ingest_uk.matches_raw
	uv run tt-uk-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))

uk-nationals-discover: ## Register curated English Senior National Championships editions into ingest_uk.nationals_event_targets
	uv run tt-uk-nationals-discover $(strip $(ARGS_events) $(ARGS_years))

uk-nationals-events-collect: ## Collect pending English Senior National Championships event names into ingest_uk.nationals_events_raw
	uv run tt-uk-nationals-events-collect $(strip $(ARGS_events) $(ARGS_limit))

uk-nationals-results-collect: ## Collect pending English Senior National Championships official result lists into ingest_uk.nationals_official_results_raw
	uv run tt-uk-nationals-results-collect $(strip $(ARGS_events) $(ARGS_limit))

uk-nationals-matches-collect: ## Collect pending English Senior National Championships match cards into ingest_uk.nationals_match_cards_raw
	uv run tt-uk-nationals-matches-collect $(strip $(ARGS_events) $(ARGS_limit))

collect-uk: ## Run the UK ingestion pipeline (British League Premier + English Senior National Championships)
	uv run tt-uk-discover $(ARGS_seasons)
	uv run tt-uk-divisions-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-uk-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-uk-nationals-discover $(strip $(ARGS_events) $(ARGS_years))
	uv run tt-uk-nationals-events-collect $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-uk-nationals-results-collect $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-uk-nationals-matches-collect $(strip $(ARGS_events) $(ARGS_limit))

uk-collect-all: collect-uk ## Alias for collect-uk

china-discover: ## Register curated Chinese domestic event targets into ingest_china
	uv run tt-china-discover $(ARGS_event_keys)

china-events-collect: ## Collect pending Chinese domestic event pages into ingest_china.events_raw
	uv run tt-china-events-collect $(strip $(ARGS_event_keys) $(ARGS_limit))

china-players-collect: ## Collect pending tabletennis.media player profiles into ingest_china.players_raw
	uv run tt-china-players-collect $(ARGS_limit)

collect-china: ## Run the China domestic ingestion pipeline (discover -> events -> players)
	uv run tt-china-discover
	uv run tt-china-events-collect $(ARGS_limit)
	uv run tt-china-players-collect $(ARGS_limit)

china-collect-all: collect-china ## Alias for collect-china

sweden-discover: ## Discover Pingisligan seasons (ttstat.se) and Bordtennis-SM (SBTF Stupa) into ingest_sweden
	uv run tt-sweden-discover $(ARGS_seasons)

sweden-schedule-collect: ## Collect pending Pingisligan season schedules into ingest_sweden.ttstat_schedules_raw
	uv run tt-sweden-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))

sweden-matches-collect: ## Collect pending Pingisligan tie scorecards into ingest_sweden.ttstat_matches_raw
	uv run tt-sweden-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))

sweden-players-collect: ## Collect pending Pingisligan player profiles into ingest_sweden.ttstat_players_raw
	uv run tt-sweden-players-collect $(strip $(ARGS_players) $(ARGS_limit))

sweden-sm-matches-collect: ## Collect pending Bordtennis-SM senior singles matches into ingest_sweden.sbtf_category_matches_raw
	uv run tt-sweden-sm-matches-collect $(strip $(ARGS_events) $(ARGS_limit))

sweden-sm-participants-collect: ## Collect pending Bordtennis-SM participant rosters into ingest_sweden.sbtf_event_participants_raw
	uv run tt-sweden-sm-participants-collect $(strip $(ARGS_events) $(ARGS_limit))

collect-sweden: ## Run the Swedish Pingisligan + Bordtennis-SM ingestion pipeline
	uv run tt-sweden-discover $(ARGS_seasons)
	uv run tt-sweden-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-sweden-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-sweden-players-collect $(strip $(ARGS_players) $(ARGS_limit))
	uv run tt-sweden-sm-matches-collect $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-sweden-sm-participants-collect $(strip $(ARGS_events) $(ARGS_limit))

sweden-collect-all: collect-sweden ## Alias for collect-sweden

results-ittf-discover: ## Discover in-scope senior ITTF-hosted Bornan events from results.ittf.com into ingest_results_ittf
	uv run tt-results-ittf-discover $(strip $(ARGS_years) $(ARGS_champ_codes))

results-ittf-matches-collect: ## Collect pending results.ittf.com daily match JSON files into ingest_results_ittf.day_matches_raw
	uv run tt-results-ittf-matches-collect $(strip $(ARGS_champ_codes) $(ARGS_limit))

collect-results-ittf: ## Run the results.ittf.com ingestion pipeline (discover -> day matches)
	uv run tt-results-ittf-discover $(strip $(ARGS_years) $(ARGS_champ_codes))
	uv run tt-results-ittf-matches-collect $(strip $(ARGS_champ_codes) $(ARGS_limit))

results-ittf-collect-all: collect-results-ittf ## Alias for collect-results-ittf

utt-discover: ## Discover in-scope India UTT seasons into ingest_utt.season_targets
	uv run tt-utt-discover $(ARGS_seasons)

utt-schedule-collect: ## Collect pending India UTT season fixtures into ingest_utt.fixtures_raw
	uv run tt-utt-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))

utt-matches-collect: ## Collect pending India UTT match-center tie payloads into ingest_utt.matches_raw
	uv run tt-utt-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))

collect-utt: ## Run the India UTT ingestion pipeline (discover -> schedule -> matches)
	uv run tt-utt-discover $(ARGS_seasons)
	uv run tt-utt-schedule-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-utt-matches-collect $(strip $(ARGS_seasons) $(ARGS_limit))

utt-collect-all: collect-utt ## Alias for collect-utt

ukraine-discover: ## Discover candidate Ukrainian senior tournament slugs into ingest_ukraine.tournament_targets
	uv run tt-ukraine-discover $(ARGS_slugs)

ukraine-tournaments-collect: ## Collect pending Ukrainian tournament JSON payloads into ingest_ukraine.tournaments_raw
	uv run tt-ukraine-tournaments-collect $(strip $(ARGS_slugs) $(ARGS_limit))

ukraine-players-collect: ## Collect pending Ukrainian player overview JSON payloads into ingest_ukraine.players_raw
	uv run tt-ukraine-players-collect $(strip $(ARGS_players) $(ARGS_limit))

collect-ukraine: ## Run the Ukraine ingestion pipeline (discover -> tournaments -> players)
	uv run tt-ukraine-discover $(ARGS_slugs)
	uv run tt-ukraine-tournaments-collect $(strip $(ARGS_slugs) $(ARGS_limit))
	uv run tt-ukraine-players-collect $(strip $(ARGS_players) $(ARGS_limit))

ukraine-collect-all: collect-ukraine ## Alias for collect-ukraine

russia-discover: ## Discover PLNT league targets and FNTR senior flagships into ingest_russia
	uv run tt-russia-discover $(strip $(ARGS_seasons) $(ARGS_events))

russia-plnt-collect: ## Collect pending PLNT Premier & Super League results into ingest_russia.plnt_results_raw
	uv run tt-russia-plnt-collect $(strip $(ARGS_seasons) $(ARGS_limit))

russia-fntr-details-collect: ## Collect pending FNTR championship details and discipline targets into ingest_russia
	uv run tt-russia-fntr-details-collect $(strip $(ARGS_events) $(ARGS_limit))

russia-fntr-participants-collect: ## Collect pending FNTR discipline participant rosters into ingest_russia.fntr_participants_raw
	uv run tt-russia-fntr-participants-collect $(strip $(ARGS_events) $(ARGS_limit))

russia-fntr-schedules-collect: ## Collect pending FNTR group and final stage schedules into ingest_russia.fntr_schedules_raw
	uv run tt-russia-fntr-schedules-collect $(strip $(ARGS_events) $(ARGS_limit))

russia-fntr-game-pages-collect: ## Collect pending stage=final FNTR game pages into ingest_russia.fntr_game_pages_raw
	uv run tt-russia-fntr-game-pages-collect $(strip $(ARGS_events) $(ARGS_limit))

russia-fntr-meetings-collect: ## Collect pending FNTR player yearly meetings into ingest_russia.fntr_player_meetings_raw
	uv run tt-russia-fntr-meetings-collect $(strip $(ARGS_players) $(ARGS_limit))

russia-fntr-players-collect: ## Collect pending global FNTR player profiles into ingest_russia.fntr_players_raw
	uv run tt-russia-fntr-players-collect $(strip $(ARGS_players) $(ARGS_limit))

collect-russia: ## Run the Russia (PLNT + FNTR) ingestion pipeline in dependency order
	uv run tt-russia-discover $(strip $(ARGS_seasons) $(ARGS_events))
	uv run tt-russia-plnt-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-russia-fntr-details-collect $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-russia-fntr-participants-collect $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-russia-fntr-schedules-collect $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-russia-fntr-game-pages-collect $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-russia-fntr-meetings-collect $(strip $(ARGS_players) $(ARGS_limit))
	uv run tt-russia-fntr-players-collect $(strip $(ARGS_players) $(ARGS_limit))

russia-collect-all: collect-russia ## Alias for collect-russia

korea-discover: ## Discover KSOC tournaments, KTTP competitions, and KTTP team rosters into ingest_korea
	uv run tt-korea-discover $(strip $(ARGS_events) $(ARGS_years))

korea-ksoc-divisions-collect: ## Collect pending KSOC tournament divisions into ingest_korea.ksoc_division_targets
	uv run tt-korea-ksoc-divisions-collect $(strip $(ARGS_events) $(ARGS_limit))

korea-ksoc-schedules-collect: ## Collect pending KSOC senior singles schedules into ingest_korea.ksoc_schedules_raw
	uv run tt-korea-ksoc-schedules-collect $(strip $(ARGS_events) $(ARGS_limit))

korea-ksoc-matches-collect: ## Collect pending KSOC match scorecards into ingest_korea.ksoc_matches_raw
	uv run tt-korea-ksoc-matches-collect $(strip $(ARGS_events) $(ARGS_limit))

korea-ksoc-rosters-collect: ## Collect pending KSOC full-tournament rosters into ingest_korea.ksoc_rosters_raw
	uv run tt-korea-ksoc-rosters-collect $(strip $(ARGS_events) $(ARGS_limit))

korea-kttp-results-collect: ## Collect pending KTTP competition results into ingest_korea.kttp_results_raw
	uv run tt-korea-kttp-results-collect $(strip $(ARGS_event_keys) $(ARGS_limit))

korea-kttp-players-collect: ## Collect pending KTTP athlete profiles into ingest_korea.kttp_players_raw
	uv run tt-korea-kttp-players-collect $(strip $(ARGS_players) $(ARGS_limit))

collect-korea: ## Run the Korea (KSOC + KTTP) ingestion pipeline in dependency order
	uv run tt-korea-discover $(strip $(ARGS_events) $(ARGS_years))
	uv run tt-korea-ksoc-divisions-collect $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-korea-ksoc-schedules-collect $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-korea-ksoc-matches-collect $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-korea-ksoc-rosters-collect $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-korea-kttp-results-collect $(strip $(ARGS_event_keys) $(ARGS_limit))
	uv run tt-korea-kttp-players-collect $(strip $(ARGS_players) $(ARGS_limit))

korea-collect-all: collect-korea ## Alias for collect-korea

spain-discover: ## Discover Spanish RFETM Superdivision seasons, divisions, clubs, and listapar weeks into ingest_spain (skips settled historical seasons; FORCE=1 to refresh all)
	uv run tt-spain-discover $(strip $(ARGS_seasons) $(if $(filter 1 true yes,$(FORCE)),--force))

spain-jornadas-collect: ## Collect pending Spanish RFETM jornada match sheets into ingest_spain.jornadas_raw
	uv run tt-spain-jornadas-collect $(strip $(ARGS_seasons) $(ARGS_limit))

spain-teams-collect: ## Collect pending Spanish RFETM club equipment and rosters into ingest_spain.teams_raw
	uv run tt-spain-teams-collect $(strip $(ARGS_seasons) $(ARGS_limit))

spain-rankings-collect: ## Collect pending Spanish RFETM op=rk rankings for player_reconstruct divisions into ingest_spain.rankings_raw
	uv run tt-spain-rankings-collect $(strip $(ARGS_seasons) $(ARGS_limit))

spain-listapar-collect: ## Collect pending Spanish RFETM listapar=par weekly SUM/SUF schedules into ingest_spain.listapar_weeks_raw
	uv run tt-spain-listapar-collect $(strip $(ARGS_seasons) $(ARGS_limit))

spain-player-histories-collect: ## Collect pending Spanish RFETM jugador= singles histories into ingest_spain.player_histories_raw
	uv run tt-spain-player-histories-collect $(strip $(ARGS_seasons) $(ARGS_limit))

collect-spain: ## Run the Spain RFETM Superdivision ingestion pipeline in dependency order
	uv run tt-spain-discover $(strip $(ARGS_seasons) $(if $(filter 1 true yes,$(FORCE)),--force))
	uv run tt-spain-jornadas-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-spain-teams-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-spain-rankings-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-spain-listapar-collect $(strip $(ARGS_seasons) $(ARGS_limit))
	uv run tt-spain-player-histories-collect $(strip $(ARGS_seasons) $(ARGS_limit))

spain-collect-all: collect-spain ## Alias for collect-spain

multisport-discover: ## Seed curated Multisport Games Wikipedia targets into ingest_multisport.event_targets
	uv run tt-multisport-discover $(strip $(ARGS_multisport_events) $(ARGS_pages))

multisport-pages-collect: ## Collect pending Multisport Games Wikipedia pages into ingest_multisport.pages_raw
	uv run tt-multisport-pages-collect $(strip $(ARGS_multisport_events) $(ARGS_pages) $(ARGS_limit) $(if $(filter 1 true yes,$(FORCE)),--force))

multisport-reparse: ## Offline reparse landed Multisport Wikipedia pages from stored raw_wikitext (zero network calls)
	uv run tt-multisport-reparse $(strip $(ARGS_multisport_events) $(ARGS_pages) $(ARGS_limit))

collect-multisport: ## Run the Multisport Games Wikipedia ingestion pipeline (discover -> pages)
	uv run tt-multisport-discover $(strip $(ARGS_multisport_events) $(ARGS_pages))
	uv run tt-multisport-pages-collect $(strip $(ARGS_multisport_events) $(ARGS_pages) $(ARGS_limit) $(if $(filter 1 true yes,$(FORCE)),--force))

multisport-collect-all: collect-multisport ## Alias for collect-multisport

germany-dm-discover: ## Discover German National Championships editions and singles draw files into ingest_germany_dm
	uv run tt-germany-dm-discover $(ARGS_years)

germany-dm-starters-collect: ## Collect pending German National Championships starters.html rosters into ingest_germany_dm.starters_raw
	uv run tt-germany-dm-starters-collect $(strip $(ARGS_years) $(ARGS_limit))

germany-dm-schedules-collect: ## Collect pending German National Championships zeitplan.html schedules into ingest_germany_dm.schedules_raw
	uv run tt-germany-dm-schedules-collect $(strip $(ARGS_years) $(ARGS_limit))

germany-dm-draws-collect: ## Collect pending German National Championships KO and group draw pages into ingest_germany_dm.draws_raw
	uv run tt-germany-dm-draws-collect $(strip $(ARGS_years) $(ARGS_limit))

collect-germany-dm: ## Run the German National Championships ingestion pipeline (discover -> starters -> schedules -> draws)
	uv run tt-germany-dm-discover $(ARGS_years)
	uv run tt-germany-dm-starters-collect $(strip $(ARGS_years) $(ARGS_limit))
	uv run tt-germany-dm-schedules-collect $(strip $(ARGS_years) $(ARGS_limit))
	uv run tt-germany-dm-draws-collect $(strip $(ARGS_years) $(ARGS_limit))

germany-dm-collect-all: collect-germany-dm ## Alias for collect-germany-dm

usa-discover: ## Discover USA National Championships & US Open editions from omnipong.com into ingest_usa.tournament_targets
	uv run tt-usa-discover $(ARGS_years)

usa-summaries-collect: ## Collect pending Omnipong t=103 summaries into ingest_usa.summaries_raw and seed draw_targets
	uv run tt-usa-summaries-collect $(strip $(ARGS_usa_tournaments) $(ARGS_limit))

usa-rosters-collect: ## Collect pending Omnipong t=100 player rosters into ingest_usa.rosters_raw
	uv run tt-usa-rosters-collect $(strip $(ARGS_usa_tournaments) $(ARGS_limit))

usa-draws-collect: ## Collect pending Omnipong t=112 senior singles draws (RR and KO) into ingest_usa.draws_raw
	uv run tt-usa-draws-collect $(strip $(ARGS_usa_tournaments) $(ARGS_limit))

collect-usa: ## Run the USA Omnipong ingestion pipeline (discover -> summaries -> rosters -> draws)
	uv run tt-usa-discover $(ARGS_years)
	uv run tt-usa-summaries-collect $(strip $(ARGS_usa_tournaments) $(ARGS_limit))
	uv run tt-usa-rosters-collect $(strip $(ARGS_usa_tournaments) $(ARGS_limit))
	uv run tt-usa-draws-collect $(strip $(ARGS_usa_tournaments) $(ARGS_limit))

usa-collect-all: collect-usa ## Alias for collect-usa

collect-all: ## Run collectors for all sources (WTT/ITTF + TTBL + TTBL Damen + T.League + ETTU + PL Superliga + MLTT + JTTA + UK + China + Sweden + results.ittf.com + UTT + Ukraine + Russia + Korea + Spain + Multisport + Germany DM + USA); report failures at the end
	@failed=""; \
	for source in $(COLLECT_SOURCES); do \
		printf '\n================ %s ================\n' "$$source"; \
		if $(MAKE) --no-print-directory "$$source"; then \
			printf '==> %s ok\n' "$$source"; \
		else \
			printf '==> %s failed\n' "$$source" >&2; \
			failed="$$failed $$source"; \
		fi; \
	done; \
	$(MAKE) --no-print-directory health-report || printf 'Warning: failed to refresh logs/health-report.md\n' >&2; \
	if [ -n "$$failed" ]; then \
		printf '\nSome source pipelines reported failures:%s (see logs/tt_stats.log and logs/health-report.md)\n' "$$failed" >&2; \
		exit 1; \
	fi; \
	printf '\nAll source collectors finished.\n'

ittf-players-seed: ## Seed ingest_ittf.ittf_player_profiles from data/20260615_master_players.csv
	uv run tt-ittf-players-seed

player-identity-review: ## Write flagged player pairs (set INCLUDE_UNMATCHED=1 for all unmatched anchors) to logs/player_identity_review.csv
	uv run tt-player-identity-review $(if $(filter 1 true yes,$(INCLUDE_UNMATCHED)),--include-unmatched)

player-identity-apply: ## Apply decisions/manual_ittf_id from review CSV into overrides (set FETCH_MISSING=1 to fetch missing WTT IDs)
	uv run tt-player-identity-apply $(if $(filter 1 true yes,$(FETCH_MISSING)),--fetch-missing)

corrections-export: ## Export corrections.* tables and change_log to data/corrections/snapshot.json
	uv run tt-corrections-export $(if $(filter 1 true yes,$(FORCE)),--force)

corrections-restore: ## Restore corrections.* tables from data/corrections/snapshot.json (FORCE=1 to replace non-empty tables)
	uv run tt-corrections-restore $(if $(filter 1 true yes,$(FORCE)),--force)

corrections-guard: ## Verify corrections.* is not empty/behind when data/corrections/snapshot.json has rows
	uv run tt-corrections-guard

corrections-import-seeds: ## Import the 8 override CSVs into corrections.* (dry-run by default; set APPLY=1 to write)
	uv run tt-corrections-import-seeds $(if $(filter 1 true yes,$(APPLY)),--apply)

corrections-sync-profile-keys: ## Promote active non-ITTF corrections.player_profile rows onto resolved canonical keys
	uv run tt-corrections-sync-profile-keys

review-ui: ## Start the local-only corrections UI at http://127.0.0.1:8505
	uv run tt-review-ui

update-summary: ## Generate docs/data-summary.md from the PostgreSQL database
	uv run tt-update-summary

health-report: ## Generate a readable failure and warning report in logs/health-report.md
	uv run tt-health-report
	@printf 'Health report written to logs/health-report.md\n'

repo-status: ## Generate a static HTML repo status report in docs/repo-status.html
	uv run tt-repo-status

notebook: ## Start JupyterLab in the browser (workspace venv as the kernel)
	uv run jupyter lab --notebook-dir notebooks

test: ## Run the test suite (optional: TT_LIVE_API_TESTS=1 for live WTT and TTBL API tests)
	TT_LIVE_API_TESTS=$(TT_LIVE_API_TESTS) uv run pytest

test-cov: ## Run the test suite with branch coverage report (optional: TT_LIVE_API_TESTS=1)
	TT_LIVE_API_TESTS=$(TT_LIVE_API_TESTS) uv run pytest --cov --cov-report=term-missing

test-integration: ## Run only integration tests (optional: TT_LIVE_API_TESTS=1)
	TT_LIVE_API_TESTS=$(TT_LIVE_API_TESTS) uv run pytest -m integration

api-smoke-test: ## Run read-only API and YouTube smoke tests (68 checks across all 20 sources + YouTube, no Postgres required)
	uv run python vm_tests/api_smoke_test.py

dbt-debug: ## Verify dbt can reach the warehouse
	uv run dbt debug --project-dir dbt --profiles-dir dbt

event-sponsors-identify: ## Identify missing table_sponsor values via YouTube + Gemini Vision (optional: EVENT_IDS="1 2" LIMIT=N)
	uv run tt-event-sponsors-identify $(strip $(ARGS_events) $(ARGS_limit))

event-sponsors-refresh: ## Refresh event models and identify missing table sponsors into corrections.event_sponsor
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "+wtt__dim_events stg_match_details"
	uv run tt-event-sponsors-identify $(strip $(ARGS_events) $(ARGS_limit))
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "int_event_equipment_sponsors wtt__dim_events" --indirect-selection=cautious

dbt-build: ## Seed, build and test ALL dbt models across all sources into unified marts (optional: SELECT=model+)
	uv run tt-corrections-guard
	@rc=0; \
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt $(ARGS_select) || rc=$$?; \
	if [ "$$rc" -eq 0 ] && [ -z "$(SELECT)" ]; then \
		uv run tt-corrections-sync-profile-keys --exit-code-promoted; sync_rc=$$?; \
		if [ "$$sync_rc" -eq 10 ]; then \
			uv run tt-dbt-run -- build --no-write-json --project-dir dbt --profiles-dir dbt --select "wtt__dim_players int_wtt_player_catalog int_player_identity *__dim_players dim_players mart_metadata" --indirect-selection=cautious || rc=$$?; \
		elif [ "$$sync_rc" -ne 0 ]; then \
			rc=$$sync_rc; \
		fi; \
		if [ "$$rc" -eq 0 ]; then \
			uv run tt-player-identity-review --include-unmatched || printf 'Warning: failed to refresh logs/player_identity_review.csv\n' >&2; \
		fi; \
	fi; \
	if [ "$$rc" -ne 75 ] && { [ -z "$(SELECT)" ] || [ "$$rc" -ne 0 ]; }; then \
		uv run tt-health-report || printf 'Warning: failed to refresh logs/health-report.md\n' >&2; \
	fi; \
	exit "$$rc"

dbt-run: dbt-build ## Alias for dbt-build

dbt-wtt: ## Seed, build and test WTT/ITTF models, shared player identity, and downstream league/unified marts
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections +path:models/marts/wtt +path:models/marts/ittf +int_wtt_player_catalog int_player_identity+ path:models/marts/core"
	$(sync_profile_keys_and_refresh)

dbt-ttbl: ## Seed, build and test TTBL models, shared player identity, and downstream league/unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/ttbl+"
	$(sync_profile_keys_and_refresh)

dbt-ttbl-damen: ## Seed, build and test TTBL Damen models, shared player identity, and downstream league/unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/ttbl_damen+"
	$(sync_profile_keys_and_refresh)

dbt-tleague: ## Seed, build and test T.League models, shared player identity, and downstream league/unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/tleague+"
	$(sync_profile_keys_and_refresh)

dbt-ettu: ## Seed, build and test ETTU models, shared player identity, and downstream league/unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/ettu+"
	$(sync_profile_keys_and_refresh)

dbt-pl-superliga: ## Seed, build and test Polish Superliga/Ekstraklasa models, shared player identity, and downstream league/unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/pl_superliga+"
	$(sync_profile_keys_and_refresh)

dbt-mltt: ## Seed, build and test MLTT models, shared player identity, and downstream league/unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/mltt+"
	$(sync_profile_keys_and_refresh)

dbt-jtta: ## Seed, build and test JTTA All-Japan models, shared player identity, and downstream league/unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/jtta+"
	$(sync_profile_keys_and_refresh)

dbt-uk: ## Seed, build and test UK models (British League Premier + English Senior National Championships), shared player identity, and downstream league/unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/uk+"
	$(sync_profile_keys_and_refresh)

dbt-china: ## Seed, build and test China domestic models, shared player identity, and downstream league/unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/china+"
	$(sync_profile_keys_and_refresh)

dbt-sweden: ## Seed, build and test Sweden models, shared player identity, and downstream league/unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/sweden+"
	$(sync_profile_keys_and_refresh)

dbt-results-ittf: ## Seed, build and test results.ittf.com models, shared player identity, and downstream unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/results_ittf+"
	$(sync_profile_keys_and_refresh)

dbt-utt: ## Seed, build and test India UTT models, shared player identity, and downstream unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/utt+"
	$(sync_profile_keys_and_refresh)

dbt-ukraine: ## Seed, build and test Ukraine models, shared player identity, and downstream unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/ukraine+"
	$(sync_profile_keys_and_refresh)

dbt-russia: ## Seed, build and test Russia models, shared player identity, and downstream unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/russia+"
	$(sync_profile_keys_and_refresh)

dbt-korea: ## Seed, build and test Korea models, shared player identity, and downstream unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/korea+"
	$(sync_profile_keys_and_refresh)

dbt-spain: ## Seed, build and test Spain models, shared player identity, and downstream unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/spain+"
	$(sync_profile_keys_and_refresh)

dbt-multisport: ## Seed, build and test Multisport models, shared player identity, and downstream unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/multisport+"
	$(sync_profile_keys_and_refresh)

dbt-germany-dm: ## Seed, build and test Germany DM models, shared player identity, and downstream unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/germany_dm+"
	$(sync_profile_keys_and_refresh)

dbt-usa: ## Seed, build and test USA Omnipong models, shared player identity, and downstream unified marts (skips heavy WTT staging)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- build --project-dir dbt --profiles-dir dbt --select "path:seeds path:models/staging/corrections path:models/staging/usa+"
	$(sync_profile_keys_and_refresh)

dbt-test: ## Run dbt data tests (optional: SELECT=model+)
	uv run tt-corrections-guard
	uv run tt-dbt-run -- test --project-dir dbt --profiles-dir dbt $(ARGS_select)

dbt-clean: ## Remove dbt compiled artifacts and logs (dbt/target, dbt/logs)
	uv run tt-dbt-run -- clean --project-dir dbt --profiles-dir dbt

dbt-docs-serve: ## Generate and serve the dbt docs website locally (http://127.0.0.1:8080)
	uv run tt-dbt-run -- docs generate --project-dir dbt --profiles-dir dbt
	uv run dbt docs serve --project-dir dbt --profiles-dir dbt

lint: ## Lint with ruff
	uv run ruff check .

format: ## Format with ruff
	uv run ruff format .

typecheck: ## Type check src, tests, and the Streamlit app with mypy
	uv run mypy
	MYPYPATH=app uv run mypy --explicit-package-bases --no-warn-unused-configs app

lint-sql: ## Lint SQL with sqlfluff (dbt + db as jinja, src as psycopg placeholders)
	uv run sqlfluff lint dbt/models dbt/tests dbt/macros db
	uv run sqlfluff lint src --templater placeholder

check: ## Run lint and type checks (same tools as pre-commit)
	uv run ruff check .
	uv run ruff format --check .
	$(MAKE) --no-print-directory typecheck
	$(MAKE) --no-print-directory lint-sql

hooks-install: ## Install git hooks, then run them once (requires git init)
	uv run pre-commit install --install-hooks
	uv run pre-commit run --all-files

hooks-run: ## Run all pre-commit hooks against every file
	uv run pre-commit run --all-files

glicko-run: ## Apply migrations and recompute Glicko-2 ratings (match, table_type, sets, points, categories) into analytics.*
	uv run tt-db-migrate
	uv run tt-glicko-build

app-refresh: ## Refresh Parquet snapshots in app/data/ from the warehouse
	uv run tt-app-export

app-run: ## Run the Streamlit dashboard locally
	uv run streamlit run app/Home.py

web-data: ## Write web/public/data/ JSON for the web demo from app/data/
	uv run python app/export_web_data.py

web-run: ## Run the web demo locally (http://localhost:5173)
	@test -d web/node_modules || { echo "missing web/node_modules; run: cd web && npm install" >&2; exit 1; }
	@test -f web/public/data/leaderboard.json || { echo "missing web/public/data/; run: make web-data" >&2; exit 1; }
	cd web && npm run dev

web-check: ## Check the web demo: style, types, unit tests, build and browser tests
	@test -d web/node_modules || { echo "missing web/node_modules; run: cd web && npm install" >&2; exit 1; }
	@test -f web/public/data/leaderboard.json || { echo "missing web/public/data/; run: make web-data" >&2; exit 1; }
	cd web && npm run lint && npm test && npm run build && npm run test:browser

rebuild-all: dbt-build glicko-run app-refresh web-data ## Rebuild marts, ratings, and website data without running collectors

refresh-all: ## Run full data refresh (collect-all -> dbt-build -> glicko-run -> app-refresh -> web-data); continues past collector failures
	@collect_status=0; \
	$(MAKE) --no-print-directory collect-all || collect_status=$$?; \
	if [ "$$collect_status" -ne 0 ]; then \
		printf '\nWarning: collect-all reported failures (exit %s); continuing to rebuild-all with existing raw data.\n' "$$collect_status" >&2; \
	fi; \
	$(MAKE) --no-print-directory rebuild-all || exit $$?; \
	if [ "$$collect_status" -ne 0 ]; then \
		printf '\nrefresh-all finished rebuild-all, but collect-all had failures (see logs/tt_stats.log and logs/health-report.md).\n' >&2; \
		exit "$$collect_status"; \
	fi
