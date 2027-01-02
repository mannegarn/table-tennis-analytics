# Chinese Domestic Data Coverage (`china`)

Snapshot date: **2027-01-02** (after migration `063_ingest_china_eleven.sql` and [ADR 0026](adr/0026-china-domestic-integration.md)).

- **In database today:** `15` events, `1,322` senior singles matches (`1,296` rated: `898` men, `398` women), `426` Tier A matches (`1,724` game rows), `896` Tier B matches (match score only), `428` team ties (`369` CTTSL + `59` 2026 All-China Team; `1,638` team rubbers), and `390` compiled players (`161` linked to WTT from Wave 1+2, plus `210` untriaged `elv:*` Wave 3 players queued for `make review-ui` before `make rebuild-all`).
- **Important note on sources:** China has no open official CTTA results API. All `5` active sources in PingPongStats are independent community or editorial table tennis archives. Every active source was cross-referenced against at least one other independent site (`99-100%` winner accuracy) before onboarding. Amateur leagues and single-player fan logs are kept out of the ratings.

---

## 1. What Chinese Data Is In PingPongStats Today

| Event | Gender | Status | Source Used | Source Type | Score Detail | Singles (Rated) | Games | Other Sources With Same Data |
| --- | --- | --- | --- | --- | --- | ---: | ---: | --- |
| **15th National Games (Nov 2025, Macau)** | Men | Complete (Singles) | `zh.wikipedia.org` | Community encyclopedia | Tier A (per-game points) | 34 (34) | 181 | `takkyu-topic.com` (32 singles); `f-zd.com` (Fan Zhendong only) |
| **15th National Games (Nov 2025, Macau)** | Women | Complete (Singles) | `zh.wikipedia.org` | Community encyclopedia | Tier A (per-game points) | 34 (34) | 175 | `takkyu-topic.com` (32 singles); `wangmanyu.top` (Wang Manyu only) |
| **2021 Chinese Super League (CTTSL)** | Men | Playoffs only (3 ties) | `tabletennis.media` | Editorial archive | Tier B (set score only) | 9 (9) | 0 | `f-zd.com` (Fan Zhendong matches, with game scores) |
| **2022 Chinese Super League (CTTSL)** | Men | Complete (39 ties) | `tabletennis.media` | Editorial archive | Tier B (set score only) | 118 (118) | 0 | `f-zd.com` (Fan Zhendong matches, with game scores) |
| **2023 Chinese Super League (CTTSL)** | Men | Complete (39 ties) | `tabletennis.media` | Editorial archive | Tier B (set score only) | 109 (109) | 0 | `takkyu-topic.com` (39 ties, 109 singles, 39 with game scores); `f-zd.com` |
| **2023 Chinese Super League (CTTSL)** | Women | Complete (18 ties) | `takkyu-topic.com` | Japanese editorial archive | Mixed: 31 Tier A, 18 Tier B | 49 (49) | 119 | `wangmanyu.top` (Wang Manyu matches; 100% exact cross-check) |
| **2024 Chinese Super League (CTTSL)** | Men | Complete (39 ties) | `tabletennis.media` | Editorial archive | Tier B (set score only) | 103 (103) | 0 | `takkyu-topic.com` (39 ties, 102 singles, 89 with game scores); `f-zd.com` |
| **2024 Chinese Super League (CTTSL)** | Women | Complete (18 ties) | `takkyu-topic.com` | Japanese editorial archive | Mixed: 46 Tier A, 4 Tier B | 50 (49, 1 INJ) | 174 | `wangmanyu.top` (Wang Manyu matches; 100% exact cross-check) |
| **2025 Chinese Super League (CTTSL)** | Men | Complete (75 ties) | `tabletennis.media` | Editorial archive | Tier A (212), Tier B (1) | 213 (212, 1 INJ) | 803 | `xaviru.com` (75 ties, 212/212 exact match, Tier B); `f-zd.com` |
| **2025 Chinese Super League (CTTSL)** | Women | Complete (33 ties) | `xaviru.com` | Japanese editorial archive | Tier B (set score only) | 93 (93) | 0 | `wangmanyu.top` (Wang Manyu matches; 7/7 exact cross-check) |
| **2026 Chinese Super League (CTTSL)** | Men | Complete (60 reg + 3 Finals ties) | `tabletennis.media` | Editorial archive | 7 Tier A (Finals), 143 Tier B (`fixed_3_games`) | 150 (135; 15 1-game R5s) | 19 | `xaviru.com` (60 reg ties, 142/143 exact); `eleventabletennis.com` (3 Finals ties, 100% exact) |
| **2026 Chinese Super League (CTTSL)** | Women | Regular season (39 ties, Jul-Aug) | `xaviru.com` | Japanese editorial archive | Tier B (`fixed_3_games`) | 91 (84; 7 1-game R5s) | 0 | None full-draw found |
| **2026 Chinese Super League Finals (CTTSL)** | Women | Complete Finals (3 ties, Dec 25-27) | `eleventabletennis.com` | Independent editorial archive | 5 Tier A, 2 Tier B (`fixed_3_games`) | 7 (6; 1 1-game R5) | 13 | None full-draw found |
| **2026 All-China Championships (Men's Singles)** | Men | R32 to Final (31 matches) | `tabletennis.media` | Editorial archive | 14 Tier A (R16-F), 17 Tier B (R32) | 31 (30, 1 `NO_SCORE`) | 67 | `eleventabletennis.com` (30/30 exact on valid matches + R128-R64) |
| **2026 All-China Championships (Women's Singles)** | Women | R128 to Final (48 played matches) | `eleventabletennis.com` | Independent editorial archive | 11 Tier A, 37 Tier B (`best_of_5`/`best_of_7`) | 48 (48) | 55 | None full-draw found |
| **2026 All-China Championships (Team)** | Men | Groups + KO (47 ties, 148 singles) | `eleventabletennis.com` | Independent editorial archive | 21 Tier A, 127 Tier B (`best_of_5`) | 148 (148) | 77 | None full-draw found |
| **2026 All-China Championships (Team)** | Women | Groups + KO (12 valid ties, 35 singles) | `eleventabletennis.com` | Independent editorial archive | 11 Tier A, 24 Tier B (`best_of_5`) | 35 (35) | 41 | 2 corrupted Group A ties upstream cleanly skipped |
| **Total (15 events)** | **M & W** | **2021 to 2026** | **5 active sources** | **Community / editorial** | **426 Tier A, 896 Tier B** | **1,322 (1,296 rated)** | **1,724** | **Multi-source verified across all 5 sources** |

Notes:
- **Tier A** matches enter Match, Sets, and Points Glicko-2 (plus deuce/game stats). **Tier B** matches have `points_won = NULL` and enter Match and Sets Glicko-2 only.
- In **2026 CTTSL** (`fixed_3_games`, first team to 8 games), 1-game tie-clinching rubbers (`1-0` / `0-1`) are stored with `is_rating_eligible = false` (`15` men + `7` women regular season + `1` women Final = `23` rows), matching ETTU and MLTT rules.
- **Player bios:** `tabletennis.media` also supplies `70` player bio pages (exact birth date for safe automatic WTT matching, height, hand/grip, nationality, and Simplified Chinese name). Exact birth dates never leave PostgreSQL.

---

## 2. What Chinese Data Is Missing (and Why)

| Missing Competition / Edition | Gender | Scope | Why It Is Missing | Any Partial Source Found? |
| --- | --- | --- | --- | --- |
| **2021 CTTSL Regular Season** | Men | Core | `tabletennis.media` published only the 3 playoff ties (`9` singles). No open full-season archive found. | Fan log only (`f-zd.com`, Fan Zhendong matches) |
| **2021 & 2022 CTTSL** | Women | Core | Neither `tabletennis.media`, `takkyu-topic.com`, `xaviru.com`, nor `eleventabletennis.com` has full 2021-2022 Women's CTTSL draws. | Fan log only (`wangmanyu.top`, Wang Manyu matches) |
| **15th National Games Team Event (Nov 2025)** | Men & Women | Core | `zh.wikipedia.org` lists team tie totals only (no individual rubbers). | Partial: `takkyu-topic.com` has 19 Men's ties (60 rubbers) and 17 Women's ties (64 rubbers); fan logs (`f-zd.com`, `wangmanyu.top`) |
| **14th National Games (Sep 2021, Shaanxi)** | Men & Women | Core | Official `wrs` site is gone; `zh.wikipedia.org` has no bracket article; Baidu Baike is CAPTCHA-blocked. | Fan logs only (`f-zd.com`, `wangmanyu.top`) |
| **2022, 2023 & 2024 All-China Championships** | Men & Women | Core | No open full-tournament site publishes structured brackets for these editions. | Fan logs only (`f-zd.com`, `wangmanyu.top`) |
| **2026 All-China Men's Singles R128-R64 & 2 Women's Group A ties** | Men & Women | Minor gap | `2026_all_china_men` stays on `tabletennis.media` (R32-F) to preserve 11 verified corrections; 2 Women's Group A ties on `eleventabletennis.com` have upstream cross-gender HTML corruption and are rejected by parser guards. | `eleventabletennis.com` has Men's R128-R64 |
| **China National Team Trials (`国乒队内选拔赛` / `直通赛`)** | Men & Women | Future phase | Probed Jan 2027: no Dec 2026 / Jan 2027 trial was held, and 2026 trials (Mar London WTTC, Jun Asian Games, Sep Asian Championships) only exist as JPEG bracket images on `takkyu-topic.com` and short prose recaps, not structured HTML/JSON. | Image brackets only (`takkyu-topic.com`) |
| **Chinese League A (`甲A`) & Excellent Athletes Selection** | Men & Women | Future phase | Second-tier / selection events; deferred for a later phase. | Not yet probed |
| **National Games U18 & Mass/Amateur Divisions** | Men & Women | Out of scope | Intentionally excluded to keep ratings strictly senior professional. | N/A |

---

## 3. Source Directory (Official vs Editorial vs Fan / Amateur vs Blocked)

| Source | Category | Status in Project | What It Covers | Accuracy & Notes |
| --- | --- | --- | --- | --- |
| **`zh.wikipedia.org`** | Community encyclopedia (open MediaWiki API) | **Active** | 15th National Games (2025) Adult M&W Singles (`68` matches, Tier A) | Clean MediaWiki wikitext; Traditional Chinese folded to Simplified; `0` score errors. |
| **`tabletennis.media`** | Independent editorial archive (English WordPress) | **Active** | Men's CTTSL 2021-2026 (including 2026 Finals `tt-team-game` cards), 2026 All-China Men's Singles, `70` player bios with DOB | Cross-checked against `takkyu-topic.com`, `xaviru.com`, `eleventabletennis.com`, and `f-zd.com`. `1` mislinked bio (`ttm:wang-yang` -> SVK) caught and blocked. |
| **`takkyu-topic.com`** | Independent Japanese editorial archive | **Active** | Women's CTTSL 2023-2024 (mostly Tier A); also has Men's CTTSL 2023-2024 and partial 15th National Games | Cross-checked on 2023-2024 Men CTTSL (`99-100%` winner, `96-98%` score) and `14/14` exact vs `wangmanyu.top`. `2` score typos fixed via Review UI. |
| **`xaviru.com`** | Independent Japanese results archive | **Active** | Women's CTTSL 2025-2026 regular season (Tier B); also has Men's CTTSL 2025-2026 | Cross-checked on 2025 Men CTTSL (`212/212`, `100%`), 2026 Men CTTSL (`142/143` matched, `100%`), and `7/7` vs `wangmanyu.top`. |
| **`eleventabletennis.com`** | Independent editorial archive (English SSR HTML) | **Active** | 2026 All-China Women's Singles (`48` singles), 2026 All-China Team (`59` ties, `183` singles), 2026 Women's CTTSL Finals (`3` ties, `13` rubbers) | `robots.txt` `Allow: /`. Cross-checked `30/30` (`100%`) on 2026 All-China Men's Singles vs `tabletennis.media` and `100%` exact (including per-game points) on 2026 Men's CTTSL Finals. Parser rejects 2 corrupted upstream Women's Group A ties (`data-g` + tie-score guards). |
| **`www.f-zd.com`** | Single-player fan site (unofficial, open JSON API) | **Deferred (fairness)** | Fan Zhendong career log (`45` uncollected domestic matches + `~30` Tier B CTTSL game scores) | Very accurate (`99.5%` recall, `100%` winner, `99.4%` exact games, `0` dropped losses). Not ingested as partial draws so ratings stay fair across players. |
| **`fzd-fans.com`** | Single-player fan site (unofficial) | **Deferred (superseded)** | Fan Zhendong career log | `98.2%` exact game scores; strictly dominated by `f-zd.com`. |
| **`wangmanyu.top`** | Single-player fan site (unofficial SSR HTML) | **Deferred (fairness)** | Wang Manyu career log (Women's CTTSL, 2021 National Games, All-China, 2025 National Games Team) | Very accurate (`99.1%` recall, `100%` winner, `93.9%` exact games, `0` dropped losses). Used to cross-check `takkyu-topic.com` and `xaviru.com`. |
| **`40plus.cn`** | Amateur / hobby club rating site | **Excluded (amateur)** | Chinese amateur recreational leagues and club ladders | Not professional CTTA senior data; excluded from PingPongStats. |
| **`ctta.cn`** | Official CTTA website | **Unusable (blocked)** | Official Chinese federation announcements | Connection resets / no structured public results API. |
| **`cttamsc.cn`** | Official / member portal | **Unusable (login)** | Member and competition portal | Login-gated; cannot be collected cleanly. |
| **`wrs.baygames.cn`** | Official 15th National Games results portal | **Unusable (offline)** | Official Nov 2025 National Games scoreboards | Taken offline after the tournament ended. |
| **`pingchao.org.cn`** | Unofficial / placeholder domain | **Unusable (fake/empty)** | Claims to be Super League site | Static placeholder page with no real match results. |
| **`miguvideo.com`** | Official broadcast / streaming site | **Unusable (video only)** | Live stream and replay rooms | Broadcast metadata only; no structured match scores. |
| **`aiscore.com`**, **`sofascore.com`**, **`flashscore.com`**, **`baike.baidu.com`**, **`kaiqiu.cc`** | Commercial sports aggregators & Chinese wiki | **Unusable (blocked/policy)** | Partial scores or prose summaries | Cloudflare 403, CAPTCHA, `robots.txt` `Disallow: /`, or broken SSL. |

---

## 4. Multi-Source Overlap (Events Available in 2+ Sources)

| Event | Primary Source (Ingested) | Secondary Source(s) | What the Extra Source Adds |
| --- | --- | --- | --- |
| **2023 Men's CTTSL** | `tabletennis.media` (Tier B, 109 singles) | `takkyu-topic.com` (109 singles, 39 with game scores), `f-zd.com` | Independent cross-check (`100%` winner) plus optional Tier A game-score backfill on 39 matches. |
| **2024 Men's CTTSL** | `tabletennis.media` (Tier B, 103 singles) | `takkyu-topic.com` (102 singles, 89 with game scores), `f-zd.com` | Independent cross-check (`99%` winner) plus optional Tier A game-score backfill on 89 matches. |
| **2025 Men's CTTSL** | `tabletennis.media` (Tier A, 213 singles) | `xaviru.com` (Tier B, 212 matched), `f-zd.com` | Independent cross-check (`212/212`, `100%` winner and set score). |
| **2026 Men's CTTSL** | `tabletennis.media` (60 reg Tier B + 3 Finals Tier A, 150 singles) | `xaviru.com` (60 reg ties, 142 matched), `eleventabletennis.com` (3 Finals ties, Tier A) | Independent cross-check (`142/142` reg rubbers + `100%` exact Finals rubbers and per-game points). |
| **2026 All-China Men's Singles** | `tabletennis.media` (R32-F, 31 singles) | `eleventabletennis.com` (R128-F) | Independent cross-check (`30/30` exact on valid matches; confirmed upstream error on correction 114). |
| **2023-2024 Women's CTTSL** | `takkyu-topic.com` (Mixed Tier A/B, 99 singles) | `wangmanyu.top` (Wang Manyu matches) | Independent cross-check (`14/14` exact winner/score, `11/11` exact games). |
| **2025 Women's CTTSL** | `xaviru.com` (Tier B, 93 singles) | `wangmanyu.top` (Wang Manyu matches) | Independent cross-check (`7/7` exact match). |
| **2025 15th National Games Singles** | `zh.wikipedia.org` (Tier A, 68 singles) | `takkyu-topic.com` (64 singles), `f-zd.com`, `wangmanyu.top` | Independent cross-check; `takkyu-topic.com` also has partial Team rubbers (`124` rubbers across `36` ties). |
