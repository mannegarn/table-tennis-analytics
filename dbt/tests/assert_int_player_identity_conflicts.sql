{{ config(meta={'review_ui_fix': {
    'kind': 'correction',
    'table': 'player_identity',
    'hint': (
        'Rows that should be one player disagree (gender, ITTF ID, or a Not in '
        'WTT block). Usually one saved player link is wrong: look up the IDs in '
        'the rows, then edit or undo that link.'
    )
}}) }}

-- Assert cluster consistency and zero WTT/cross-league identity conflicts in
-- intermediate.int_player_identity:
--   1. Every cross-league-linked row's anchor is itself self-anchored, strictly
--      higher priority, same non-null gender, and shares identical player_sk and
--      ittf_id.
--   2. No two players of different genders ever share the same player_sk (even
--      via a NULL-gender WTT stub).
--   3. No WTT-blocked row or cluster ('NONE') ever inherits a non-null ittf_id.
--   4. No cross-league-linked secondary row matched a WTT ittf_id directly/auto
--      that disagrees with its anchor's ittf_id (unless the cluster carries an
--      explicit manual_block 'NONE' suppressing the false auto-match).
--   5. No unambiguous exact cross-league (gender, sorted_tokens, IOC country,
--      DOB) pair silently split onto different player_sk / ittf_id values
--      (skipping keys proven ambiguous by 2+ WTT matches, 2+ rows in any single
--      league, a cross-league NONE/NONE block, a WTT NONE block on a WTT-present
--      key, or explicitly disambiguated manual/direct IDs; keys where an explicit
--      ittf_id disagrees with a WTT exact-key match intentionally still fail until
--      the remaining unlinked league row is triaged).
with identity as (
    select
        source_system,
        source_priority,
        canonical_source_player_id,
        player_sk,
        ittf_id,
        own_ittf_id,
        own_is_wtt_blocked,
        anchor_source_system,
        anchor_source_player_id,
        match_method,
        is_wtt_blocked,
        is_cross_league_blocked,
        is_cross_league_linked,
        gender,
        source_dob,
        source_country_code_ioc,
        sorted_tokens
    from {{ ref('int_player_identity') }}
),

anchor_checks as (
    select
        c.source_system,
        c.canonical_source_player_id,
        c.anchor_source_system,
        c.anchor_source_player_id,
        case
            when a.canonical_source_player_id is null
                then 'missing_anchor_row'
            when
                a.is_cross_league_linked
                or a.anchor_source_system <> a.source_system
                or a.anchor_source_player_id <> a.canonical_source_player_id
                then 'anchor_not_self_anchored'
            when
                c.is_cross_league_linked
                and a.source_priority >= c.source_priority
                then 'anchor_priority_violation'
            when
                not c.is_cross_league_linked
                and (
                    c.anchor_source_system <> c.source_system
                    or c.anchor_source_player_id <> c.canonical_source_player_id
                )
                then 'unlinked_row_not_self_anchored'
            when
                c.gender is null
                or a.gender is null
                or c.gender <> a.gender
                then 'anchor_gender_mismatch'
            when c.player_sk <> a.player_sk
                then 'player_sk_mismatch_with_anchor'
            when coalesce(c.ittf_id, '') <> coalesce(a.ittf_id, '')
                then 'ittf_id_mismatch_with_anchor'
            when
                c.is_wtt_blocked
                and c.ittf_id is not null
                then 'wtt_blocked_row_inherited_ittf_id'
            when
                c.is_cross_league_linked
                and c.own_ittf_id is not null
                and (
                    (c.ittf_id is null and not a.is_wtt_blocked)
                    or (c.ittf_id is not null and c.own_ittf_id <> c.ittf_id)
                )
                then 'secondary_wtt_conflict_with_anchor'
        end as violation
    from identity as c
    left join identity as a
        on
            c.anchor_source_system = a.source_system
            and c.anchor_source_player_id = a.canonical_source_player_id
),

shared_player_sk_gender_conflicts as (
    select
        min(source_system) as source_system,
        min(canonical_source_player_id) as canonical_source_player_id,
        max(source_system) as anchor_source_system,
        max(canonical_source_player_id) as anchor_source_player_id,
        'shared_player_sk_gender_mismatch'::text as violation
    from identity
    group by player_sk
    having count(distinct gender) > 1
),

wtt_players as materialized (
    select
        coalesce(wa.canonical_ittf_id::text, w.ittf_id) as ittf_id,
        w.gender,
        w.dob,
        w.country_code,
        w.organization_code,
        nullif({{ normalize_player_name_tokens('w.player_name') }}, '')
            as sorted_tokens_name,
        case
            when
                nullif(btrim(w.player_given_name), '') is not null
                and nullif(btrim(w.player_family_name), '') is not null
                then
                    nullif(
                        {{ normalize_player_name_tokens(
                            "w.player_given_name || ' ' || w.player_family_name"
                        ) }},
                        ''
                    )
        end as sorted_tokens_gf
    from {{ ref('int_wtt_player_catalog') }} as w
    left join {{ ref('wtt_player_alias_overrides') }} as wa
        on w.ittf_id = wa.alias_ittf_id::text
    where
        w.gender in ('M', 'F')
        and w.dob is not null
),

wtt_exact_keys as materialized (
    select
        ittf_id,
        gender,
        dob,
        country_code as match_country_code,
        sorted_tokens_name as sorted_tokens
    from wtt_players
    where
        country_code is not null
        and sorted_tokens_name is not null

    union

    select
        ittf_id,
        gender,
        dob,
        organization_code as match_country_code,
        sorted_tokens_name as sorted_tokens
    from wtt_players
    where
        organization_code is not null
        and sorted_tokens_name is not null

    union

    select
        ittf_id,
        gender,
        dob,
        country_code as match_country_code,
        sorted_tokens_gf as sorted_tokens
    from wtt_players
    where
        country_code is not null
        and sorted_tokens_gf is not null

    union

    select
        ittf_id,
        gender,
        dob,
        organization_code as match_country_code,
        sorted_tokens_gf as sorted_tokens
    from wtt_players
    where
        organization_code is not null
        and sorted_tokens_gf is not null
),

wtt_key_counts as materialized (
    select
        gender,
        sorted_tokens,
        match_country_code,
        dob,
        count(distinct ittf_id) as wtt_ittf_count
    from wtt_exact_keys
    group by
        gender,
        sorted_tokens,
        match_country_code,
        dob
),

exact_key_per_league as (
    select
        source_system,
        gender,
        sorted_tokens,
        source_country_code_ioc,
        source_dob,
        count(*) as league_row_count
    from identity
    where
        sorted_tokens is not null
        and source_country_code_ioc is not null
        and source_dob is not null
    group by
        source_system,
        gender,
        sorted_tokens,
        source_country_code_ioc,
        source_dob
),

exact_key_manual_summary as (
    select
        i.gender,
        i.sorted_tokens,
        i.source_country_code_ioc,
        i.source_dob,
        bool_or(i.is_cross_league_blocked) as any_cross_league_blocked,
        bool_or(i.is_wtt_blocked) as any_wtt_blocked,
        bool_or(
            i.match_method in (
                'manual_override',
                'manual_block',
                'manual_cross_league',
                'manual_cross_league_block'
            )
        ) as has_any_manual_decision,
        count(distinct i.player_sk) filter (
            where i.match_method in (
                'manual_override',
                'manual_block',
                'manual_cross_league',
                'manual_cross_league_block',
                'ittf_id'
            )
        ) as distinct_grounded_player_sk_count,
        bool_or(
            i.match_method = 'manual_cross_league'
            and exists (
                select 1
                from identity as same_key_row
                where
                    same_key_row.gender = i.gender
                    and same_key_row.sorted_tokens = i.sorted_tokens
                    and same_key_row.source_country_code_ioc = i.source_country_code_ioc
                    and same_key_row.source_dob = i.source_dob
                    and (
                        same_key_row.source_system <> i.source_system
                        or same_key_row.canonical_source_player_id
                        <> i.canonical_source_player_id
                    )
                    and (
                        same_key_row.source_system <> i.anchor_source_system
                        or same_key_row.canonical_source_player_id
                        <> i.anchor_source_player_id
                    )
                    and (
                        same_key_row.source_priority <= anchor.source_priority
                        or (
                            (
                                anchor.gender is distinct from i.gender
                                or anchor.sorted_tokens is distinct from i.sorted_tokens
                                or anchor.source_country_code_ioc
                                is distinct from i.source_country_code_ioc
                                or anchor.source_dob is distinct from i.source_dob
                            )
                            and same_key_row.player_sk <> i.player_sk
                        )
                    )
            )
        ) as any_conflicting_manual_anchor
    from identity as i
    left join identity as anchor
        on
            i.anchor_source_system = anchor.source_system
            and i.anchor_source_player_id = anchor.canonical_source_player_id
    where
        i.sorted_tokens is not null
        and i.source_country_code_ioc is not null
        and i.source_dob is not null
    group by
        i.gender,
        i.sorted_tokens,
        i.source_country_code_ioc,
        i.source_dob
),

exact_key_stats as (
    select
        pl.gender,
        pl.sorted_tokens,
        pl.source_country_code_ioc,
        pl.source_dob,
        max(pl.league_row_count) as max_players_in_any_league,
        coalesce(wk.wtt_ittf_count, 0) as wtt_ittf_count,
        (
            coalesce(mh.any_cross_league_blocked, false)
            or coalesce(mh.any_conflicting_manual_anchor, false)
            or (
                coalesce(mh.has_any_manual_decision, false)
                and coalesce(mh.distinct_grounded_player_sk_count, 0) > 1
            )
            or (
                coalesce(wk.wtt_ittf_count, 0) >= 1
                and coalesce(mh.any_wtt_blocked, false)
            )
        ) as is_manual_proven_homonym
    from exact_key_per_league as pl
    left join exact_key_manual_summary as mh
        on
            pl.gender = mh.gender
            and pl.sorted_tokens = mh.sorted_tokens
            and pl.source_country_code_ioc = mh.source_country_code_ioc
            and pl.source_dob = mh.source_dob
    left join wtt_key_counts as wk
        on
            pl.gender = wk.gender
            and pl.sorted_tokens = wk.sorted_tokens
            and pl.source_country_code_ioc = wk.match_country_code
            and pl.source_dob = wk.dob
    group by
        pl.gender,
        pl.sorted_tokens,
        pl.source_country_code_ioc,
        pl.source_dob,
        wk.wtt_ittf_count,
        mh.any_cross_league_blocked,
        mh.any_conflicting_manual_anchor,
        mh.has_any_manual_decision,
        mh.distinct_grounded_player_sk_count,
        mh.any_wtt_blocked
),

exact_cross_league_splits as (
    select
        lo.source_system,
        lo.canonical_source_player_id,
        hi.source_system as anchor_source_system,
        hi.canonical_source_player_id as anchor_source_player_id,
        case
            when
                hi.ittf_id is not null
                and lo.ittf_id is not null
                and hi.ittf_id <> lo.ittf_id
                then 'exact_cross_league_conflicting_ittf_ids'
            when
                hi.ittf_id is not null
                and lo.ittf_id is null
                then 'exact_cross_league_lower_missing_wtt_link'
            when
                hi.ittf_id is null
                and lo.ittf_id is not null
                then 'exact_cross_league_higher_missing_wtt_link'
            when
                hi.player_sk <> lo.player_sk
                then 'exact_cross_league_split_player_sk'
        end as violation
    from identity as lo
    inner join exact_key_stats as ek
        on
            lo.gender = ek.gender
            and lo.sorted_tokens = ek.sorted_tokens
            and lo.source_country_code_ioc = ek.source_country_code_ioc
            and lo.source_dob = ek.source_dob
    inner join identity as hi
        on
            lo.source_priority > hi.source_priority
            and lo.gender = hi.gender
            and lo.sorted_tokens = hi.sorted_tokens
            and lo.source_country_code_ioc = hi.source_country_code_ioc
            and lo.source_dob = hi.source_dob
    where
        ek.max_players_in_any_league = 1
        and ek.wtt_ittf_count <= 1
        and not ek.is_manual_proven_homonym
)

select
    source_system,
    canonical_source_player_id,
    anchor_source_system,
    anchor_source_player_id,
    violation
from anchor_checks
where violation is not null

union all

select
    source_system,
    canonical_source_player_id,
    anchor_source_system,
    anchor_source_player_id,
    violation
from shared_player_sk_gender_conflicts

union all

select
    source_system,
    canonical_source_player_id,
    anchor_source_system,
    anchor_source_player_id,
    violation
from exact_cross_league_splits
where violation is not null
