# 0017. German Women's Bundesliga (`ttbl_damen`) integration

## Status

Accepted (December 2026). Extends ADR 0012, ADR 0013, ADR 0014, and ADR 0016. Extended by ADR 0018; per-league `int_ttbl_damen_player_identity` superseded by ADR 0019 (`intermediate.int_player_identity`). Addendum (2027-01-02): migration `064` moves schedule and match-report collection from `mytischtennis.de` to `dttb.click-tt.de` HTML while preserving historical raw tables.

## Context

Women's senior singles ratings relied solely on WTT international events, while German Men's 1. Bundesliga (`ttbl`) already added domestic league coverage for men (ADR 0016). Adding the German Women's 1. Bundesliga (`1. Bundesliga Damen` and `Play-Off`) and the German Women's Cup (`DTTB-Pokal Damen`: `Qualifikationsturnier` and `Final Four`) brings matching domestic depth to the women's rating pool.

Unlike Men's TTBL (`ttbl.de` Next.js JSON), women's German league results are published across two sites with different constraints:

1. **Split discovery and data endpoints:** `dttb.click-tt.de` lists championship seasons and group links in HTML, while `mytischtennis.de` serves group schedules and tie match reports as Remix `_data` JSON routes (with a `360-in-30min` rate limit).
2. **No birth dates on player records:** Click-TT provides permanent `person_id`s (`NU...`), names, nationality, club, and Q-TTR ratings, but no date of birth and no ITTF ID. Automatic matching by name and country would risk false merges.
3. **Two competitions per season:** League (`ligen`) and Cup (`pokalspiele`) assign different `team_id`s to the same club and use different match formats (10-rubber Bundessystem vs. 5-rubber cup system).

## Decision

1. **Dedicated `ttbl_damen` vertical slice (`level_source`):**
   - Migration `027_ingest_ttbl_damen.sql` creates `ingest_ttbl_damen` (`group_targets`, `groups_raw`, `matches_raw`, `ingest_runs`, `ingest_run_cooldowns`, `groups_pending`, `matches_pending`), followed by `staging_ttbl_damen`, `intermediate_ttbl_damen`, and `marts_ttbl_damen`.
   - Collectors (`tt-ttbl-damen-discover`, `tt-ttbl-damen-schedule-collect`, `tt-ttbl-damen-matches-collect`) cap concurrency at `TTBL_DAMEN_MAX_CONCURRENT_REQUESTS=3` and support `--limit` for multi-pass backfills within the `360-in-30min` window.
   - Rollout completed in two passes: Pass 1 collected and modeled league competitions (`ligen`, `2021-2022` through `2026-2027`), and Pass 2 enabled cup competitions (`pokalspiele`, `2021-2022` through `2026-2027`) reusing the same raw tables, keys, and dbt models.
2. **Dual-event natural key (`source_event_id`):**
   - Every staging, intermediate, and mart model keys events on `source_event_id` (`season || ':league'` or `season || ':pokal'`), never bare `season`. `ttbl_damen__dim_events` requires `MIN(start_date_local) IS NOT NULL` so unscheduled future groups do not break `marts.dim_events.start_date`.
3. **Manual-only player reconciliation and WTT precedence:**
   - `int_ttbl_damen_player_identity` never matches players automatically. Links require explicit rows in `dbt/seeds/player_identity_overrides.csv` (`source_system = 'ttbl_damen'`), with `target_ittf_id = 'NONE'` acting as a `manual_block` sentinel that stays isolated from `player_sk()` and silences candidate warnings.
   - `warn_int_ttbl_damen_player_identity_unmatched_candidates` lists every female WTT name match for manual review.
   - Unified `marts.dim_players` uses a generalized multi-source merge keyed on `player_sk` (`wtt`, `ttbl`, `ttbl_damen`). WTT strictly wins for names, nationalities/organizations, and profile fields; league rows only backfill NULL attributes and attach `ttbl_team_name` and `ttbl_qttr_value`.
4. **Match defaults and score overrides:**
   - Unassigned-player walkovers (`person_id IS NULL`) remain in `dim_matches` and are excluded from `fct_senior_singles_matches`.
   - Two-player defaults (`WO`, `RET`, `DSQ`), including unlabelled `11-0`/`0-11` walkovers and injury retirements, are tracked in `dbt/seeds/ttbl_damen_match_score_overrides.csv` (`is_rating_eligible = false`), guarded by `warn_int_ttbl_damen_senior_singles_suspected_defaults`.
5. **Warehouse utilities and snapshots:**
   - `summary.py`, `health_report.py`, `export_app_data.py`, and `profile_overrides_sync.py` include `*_ttbl_damen` schemas alongside `wtt` and `ttbl`.

## Consequences

**Positive**

- Pass 1 + Pass 2 add `11` events (`6` league events `2021-2022` to `2026-2027` plus `5` completed Pokal events `2021-2022` to `2025-2026`), `391` finished team ties (`320` league + `71` cup), `3,555` catalog rubbers, `2,350` senior singles matches (`2,311` rating-eligible), `8,943` games, and `188` players (`88` linked to WTT, `100` source-only) into unified `marts.*` with zero regressions on existing WTT and Men's TTBL rows.
- Generalized `marts.dim_players` supports adding more national leagues cleanly without chaining `FULL OUTER JOIN`s.
- Manual-only matching prevents silent false merges when upstream data has no birth dates.

**Negative & Known Gaps**

- **Finished ties are downloaded once:** `ingest_ttbl_damen.matches_pending` excludes any `meeting_id` already landed in `matches_raw`. If Click-TT edits a match report after it is marked finished (for example, a late administrative penalty or score correction), the collector will not re-download it automatically; fixes must be applied in `dbt/seeds/ttbl_damen_match_score_overrides.csv` or by manually refreshing that tie.
- **Manual review overhead:** New women appearing in future seasons must be reviewed against WTT candidates and added to `player_identity_overrides.csv` by hand.
- **Rate-limit window:** Full historical backfills require splitting requests across `360-in-30min` windows (`LIMIT=300`), though incremental season updates need only a handful of requests.

## Addendum (2027-01-02): Migration from `mytischtennis.de` to `dttb.click-tt.de` (Migration `064`)

### Context

Cloud probes from GCP `europe-west2` showed that `www.mytischtennis.de` returns HTTP `429` on Remix `_data` routes, blocking cloud-hosted collection. In contrast, `dttb.click-tt.de` returns HTTP `200` for group schedules (`groupPage?displayTyp=gesamt`) and tie sheets (`groupMeetingReport`) when fetched with the default `python-httpx` user-agent (`user_agent=None`; Akamai returns HTTP `403` for spoofed Chrome user-agents over HTTP/1.1).

Two upstream limits shape the design on `dttb.click-tt.de`:

1. **2-season GDPR archive gate:** Anonymous requests return full `groupMeetingReport` rubber tables only for the current (`2026-2027`) and immediately prior (`2025-2026`) seasons. Older seasons (`2024-2025` and earlier) return login-gated header pages only.
2. **Different player IDs and sparser attributes:** `dttb.click-tt.de` exposes permanent numeric `person=<id>` and `club=<id>` parameters, but no `NU...` IDs, nationalities, or birth dates. Q-TTR `groupPools` collection is skipped, so `qttr_value` stays `NULL` on click-TT-only rows.

### Decision

1. **Additive sibling raw tables and pending views (Migration `064_ingest_ttbl_damen_clicktt.sql`):**
   - Adds `ingest_ttbl_damen.clicktt_groups_raw` and `ingest_ttbl_damen.clicktt_matches_raw` storing parsed JSONB `payload` plus TOASTed `raw_html`, guarded against empty-payload overwrites.
   - Adds raw-only views `ingest_ttbl_damen.clicktt_groups_pending` (`reason` in `'current'`, `'new'`, `'bridge_backfill'`) and `ingest_ttbl_damen.clicktt_matches_pending` (`reason` in `'new'`, `'overlap'`), backed by `ingest_runs` endpoints `ttbl_damen_clicktt_group` and `ttbl_damen_clicktt_match`.
   - Leaves legacy `groups_raw`, `matches_raw`, `groups_pending`, `matches_pending`, and `TtblDamenClient.fetch_group_schedule` / `fetch_match_report` untouched so `2021-2022` through `2024-2025` archive rows and Men's `src/tt_stats/ttbl/clicktt_fallback.py` keep working.
2. **HTML parsers (BeautifulSoup), collectors, and smoke tests:**
   - `src/tt_stats/core/clients/ttbl_damen_clicktt_parser.py` parses `groupPage?displayTyp=gesamt` and `groupMeetingReport` HTML (covering RegularSeason, PlayOff, PokalQuali, PokalFinalFour, neutral venues, carried-forward dates, doubles/singles `nicht anwesend` slots, stubs, and login-gated responses).
   - `tt-ttbl-damen-schedule-collect` reads `clicktt_groups_pending` and lands `clicktt_groups_raw`. `tt-ttbl-damen-matches-collect` reads `clicktt_matches_pending` (`reason = 'new'` by default; `--backfill-bridge` includes `reason = 'overlap'`), rejects login-gated, unplayed-stub, and 0-rubber responses before landing, and keeps concurrency capped at `3`.
   - `vm_tests/api_smoke_test.py` (`run_ttbl_damen_checks`) checks `dttb.click-tt.de` for home, schedule, and match report.
3. **Dual-source dbt staging and deterministic 1:1 player bridge:**
   - `stg_ttbl_damen__clicktt_player_bridge` maps `clicktt:<person_id> -> NU...` strictly from overlapping Finished singles slots `(meeting_id, rubber_index, side)` across `matches_raw` and `clicktt_matches_raw`, requiring folded sorted-token name equality (`normalize_player_name_tokens`) and strict 1:1 cardinality enforced by `assert_stg_ttbl_damen_clicktt_player_bridge_valid`.
   - `stg_ttbl_damen__ties`, `stg_ttbl_damen__rubbers`, `stg_ttbl_damen__teams`, and `stg_ttbl_damen__players` combine legacy `matches_raw` (preferred on overlap for richer attributes) with non-overlapping valid `clicktt_matches_raw` rows (retaining `'clicktt:<person_id>'` IDs in staging).
   - `int_ttbl_damen_player_id_map` applies a 2-stage composition (`clicktt_overlap_bridge` -> `NU...`, then manual `player_identity_overrides`), leaving unbridged debutants as `clicktt:<person_id>` for manual triage in `corrections.player_identity`, while `int_ttbl_damen_players` preserves historical non-null `nationality`, `fed_rank`, `like_native`, and `foreigner_type` when compiling across both sources. All data in `marts_ttbl_damen` is preserved; normalization stays in unified marts.

### Current Status

Live click-TT collection completed on `2027-01-02`: `clicktt_groups_raw` holds `13` groups (`119` ties across `2025-2026` and `2026-2027`: `8` groups with ties and `5` unscheduled `2026-2027` Pokal shells publishing `12` new Pokal Quali team entries), and `clicktt_matches_raw` holds all `91/91` overlapping ties (`835` rubbers with `0` score or set parity mismatches against `matches_raw`, `0` pending, and `0` active failed fetches). `stg_ttbl_damen__clicktt_player_bridge` bridges `82/82` (`100%`) of active `2025-2026` and `2026-2027` `NU...` players across `1,082` Finished singles slots (`50/50` in `2026-2027`), and `make dbt-ttbl-damen` passes (`PASS=2763 WARN=1 ERROR=0`, `0` `ttbl_damen` warnings).
