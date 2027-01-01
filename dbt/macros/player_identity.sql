-- File role:
--   Single source of truth for all non-WTT match sources, their cross-league
--   anchor priority order, and how each source's compiled player table
--   (`int_<source>_players`) maps into `intermediate.int_player_identity`.
--
-- Why this lives in one macro file:
--   WTT sits implicitly at priority 0. Every non-WTT league gets a fixed rank
--   (1..N) from its position in `player_identity_sources()`. Whenever a player
--   appears in two or more non-WTT leagues without an ITTF ID, lower-priority
--   rows link upward to the highest-priority league ("anchor"), preventing
--   cycles without recursive SQL. Unified marts (`unified_mart_sources.sql`),
--   `marts.dim_players`, and `assert_int_player_overrides_valid` all read this
--   same list so source order never drifts.
--
-- How to add a new league:
--   1. Append its slug to `player_identity_sources()`.
--   2. Add its column mapping entry (or `{}`) to `player_identity_source_specs()`.

-- Ordered list of non-WTT match sources from highest anchor priority (1) to
-- lowest. Keep existing order stable so non-WTT `player_sk` anchors do not
-- shift unnecessarily across builds.
{% macro player_identity_sources() -%}
    {{
        return([
            'ttbl', 'ttbl_damen', 'tleague', 'ettu',
            'pl_superliga', 'mltt', 'jtta', 'uk', 'china', 'sweden',
            'results_ittf', 'utt', 'ukraine', 'russia', 'korea', 'spain',
            'multisport', 'germany_dm', 'usa',
        ])
    }}
{%- endmacro %}

-- Per-source column overrides for `league_players_raw` in
-- `int_player_identity.sql`. Validated at compile time so typos fail fast.
-- Defaults when omitted:
--   match_name    = 'p.full_name'    (Latin name for token matching; 'null::text'
--                                     for kanji-only JTTA so it never auto-matches)
--   name_ja       = 'null::text'     (Japanese kanji name for warn-only checks)
--   dob           = 'null::date'     (exact birth date; required for auto-match)
--   birth_year    = 'null::smallint' (Review UI badge only; never auto-matched)
--   country       = 'ioc'            ('ioc' -> p.country_code; 'iso3' ->
--                                     p.nationality via iso3_to_ioc_country_codes;
--                                     'none' -> null)
--   direct_wtt_id = 'null::text'     (upstream WTT/ITTF ID column when trusted)
{% macro player_identity_source_specs() -%}
    {%- set specs = {
        'ttbl': {
            'dob': 'p.dob',
            'birth_year': 'extract(year from p.dob)::smallint',
            'country': 'iso3',
            'direct_wtt_id': 'p.wtt_id',
        },
        'ttbl_damen': {'country': 'iso3'},
        'tleague': {
            'match_name': 'p.name_en',
            'name_ja': 'p.name_ja',
            'dob': 'p.dob',
            'birth_year': 'extract(year from p.dob)::smallint',
        },
        'ettu': {'direct_wtt_id': 'p.ittf_id'},
        'pl_superliga': {'birth_year': 'p.birth_year'},
        'mltt': {},
        'jtta': {
            'match_name': 'null::text',
            'name_ja': 'p.name_ja',
            'country': 'none',
        },
        'uk': {'country': 'none'},
        'china': {
            'match_name': 'p.name_en',
            'dob': 'p.dob',
            'birth_year': 'extract(year from p.dob)::smallint',
        },
        'sweden': {
            'dob': 'p.dob',
            'birth_year': 'extract(year from p.dob)::smallint',
        },
        'results_ittf': {'direct_wtt_id': 'p.ittf_id'},
        'utt': {'country': 'none'},
        'ukraine': {
            'birth_year': 'p.birth_year',
            'country': 'none',
            'direct_wtt_id': 'p.ittf_id',
        },
        'russia': {
            'dob': 'p.dob',
            'birth_year': 'extract(year from p.dob)::smallint',
        },
        'korea': {
            'dob': 'p.dob',
            'birth_year': 'p.birth_year',
        },
        'spain': {},
        'multisport': {},
        'germany_dm': {'country': 'none'},
        'usa': {'country': 'none'},
    } -%}
    {%- set allowed_keys = [
        'match_name',
        'name_ja',
        'dob',
        'birth_year',
        'country',
        'direct_wtt_id',
    ] -%}
    {%- for src, spec in specs.items() -%}
        {%- for key in spec.keys() -%}
            {%- if key not in allowed_keys -%}
                {{
                    exceptions.raise_compiler_error(
                        'Unknown player_identity_source_specs key for '
                        ~ src ~ ': ' ~ key
                    )
                }}
            {%- endif -%}
        {%- endfor -%}
        {%- if spec.get('country', 'ioc') not in ['ioc', 'iso3', 'none'] -%}
            {{
                exceptions.raise_compiler_error(
                    'Invalid country mode for ' ~ src ~ ': ' ~ spec.get('country')
                )
            }}
        {%- endif -%}
    {%- endfor -%}
    {{ return(specs) }}
{%- endmacro %}

-- Emit `(source_system, source_priority)` SQL rows (`1..N`) matching
-- `player_identity_sources()` for joins in `int_player_identity` and tests.
{% macro player_identity_source_ranks() %}
    {% set sources = player_identity_sources() %}
    {% for src in sources %}
        select
            '{{ src }}'::text as source_system,
            {{ loop.index }}::smallint as source_priority
        {% if not loop.last %}
        union all
        {% endif %}
    {% endfor %}
{% endmacro %}
