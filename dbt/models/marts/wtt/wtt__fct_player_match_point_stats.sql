{{ config(
    alias='fct_player_match_point_stats',
    materialized='incremental',
    incremental_strategy='delete+insert',
    unique_key='match_sk',
    on_schema_change='fail',
    post_hook=[
        "delete from {{ this }} as t where not exists ("
        ~ " select 1 from {{ ref('wtt__fct_senior_singles_matches') }} as m"
        ~ " where m.match_sk = t.match_sk and m.has_result"
        ~ " and not m.is_default_result and m.result_type = 'played'"
        ~ " and m.p1_player_sk is not null and m.p2_player_sk is not null)",
        "create unique index if not exists wtt_fct_pmps_match_player_uidx"
        ~ " on {{ this }} (match_sk, player_sk)",
        "create index if not exists wtt_fct_pmps_player_idx"
        ~ " on {{ this }} (player_sk)",
        "analyze {{ this }}",
    ],
) }}

-- Per-player, per-match serve and receive point totals for played WTT senior
-- singles matches with commentary (2 rows per tracked match).
-- Incremental at match grain using source_ingested_at, plus automatic diffing
-- against match_players (so score/format corrections and undos propagate on a
-- normal build) and post_hook deletion of matches that become ineligible.
-- The rules of serving give the server of every point once it is known who served
-- first in the match. The log only decides that one question: it names the wrong
-- server on the first two points of about one game in four.
-- The log does not say which point an umpire took back, but the score in the next
-- lines does.
with alias_fg_names as (
    select
        {{ player_sk('wa.canonical_ittf_id') }} as player_sk,
        array_agg(
            distinct upper(
                btrim(ap.player_family_name || ' ' || ap.player_given_name)
            )
        ) filter (
            where
            nullif(btrim(ap.player_family_name || ' ' || ap.player_given_name), '')
            is not null
        ) as fg_names
    from {{ ref('wtt_player_alias_overrides') }} as wa
    inner join {{ ref('int_wtt_player_catalog') }} as ap
        on wa.alias_ittf_id::text = ap.ittf_id
    group by wa.canonical_ittf_id
),

match_players as materialized (
    select
        m.match_sk,
        m.event_sk,
        m.p1_player_sk,
        m.p2_player_sk,
        m.gender_category,
        m.best_of,
        m.is_rating_eligible,
        m.points_won_p1,
        m.points_won_p2,
        m.sudden_death_point,
        m.advantage_per_game,
        array_remove(
            array[upper(btrim(p1.player_family_name || ' ' || p1.player_given_name))]
            || coalesce(a1.fg_names, array[]::text[]),
            null
        ) as p1_fg_names,
        array_remove(
            array[upper(btrim(p2.player_family_name || ' ' || p2.player_given_name))]
            || coalesce(a2.fg_names, array[]::text[]),
            null
        ) as p2_fg_names
    from {{ ref('wtt__fct_senior_singles_matches') }} as m
    inner join {{ ref('wtt__dim_players') }} as p1
        on m.p1_player_sk = p1.player_sk
    inner join {{ ref('wtt__dim_players') }} as p2
        on m.p2_player_sk = p2.player_sk
    left join alias_fg_names as a1
        on m.p1_player_sk = a1.player_sk
    left join alias_fg_names as a2
        on m.p2_player_sk = a2.player_sk
    where
        m.has_result
        and not m.is_default_result
        and m.result_type = 'played'
        and m.p1_player_sk is not null
        and m.p2_player_sk is not null
),

{% if is_incremental() %}
    watermark as (
        select coalesce(max(source_ingested_at), '1970-01-01'::timestamptz) as max_ingested_at
        from {{ this }}
    ),

    changed_matches as materialized (
        select distinct e.match_sk
        from {{ this }} as e
        inner join match_players as mp
            on e.match_sk = mp.match_sk
        where
            e.event_sk is distinct from mp.event_sk
            or e.player_sk not in (mp.p1_player_sk, mp.p2_player_sk)
            or e.gender_category is distinct from mp.gender_category
            or e.best_of is distinct from mp.best_of
            or e.is_rating_eligible is distinct from mp.is_rating_eligible
            or e.has_sudden_death_11_10 is distinct from (
                coalesce(mp.sudden_death_point, 99) = 11
                and coalesce(mp.advantage_per_game, 2) = 1
            )
            or e.is_point_log_complete is distinct from (
                mp.points_won_p1 is not null
                and mp.points_won_p2 is not null
                and e.points_played = (mp.points_won_p1 + mp.points_won_p2)
            )
            or (
                e.player_side = 1
                and (
                    e.player_sk is distinct from mp.p1_player_sk
                    or e.opponent_player_sk is distinct from mp.p2_player_sk
                )
            )
            or (
                e.player_side = 2
                and (
                    e.player_sk is distinct from mp.p2_player_sk
                    or e.opponent_player_sk is distinct from mp.p1_player_sk
                )
            )
    ),
{% endif %}

parsed as materialized (
    select
        c.match_sk,
        c.sequence_number,
        c.action_type,
        c.source_ingested_at,
        mp.p1_fg_names,
        mp.p2_fg_names,
        -- "Game 3, Game Score 2-1", and in older logs
        -- "Game G3, Game Scores 11-9,6-11,2-1".
        case
            when c.action_type = 'PT'
                then substring(c.commentary_text from 'Game G?([0-9]+), Game Score')::integer
        end as game_number,
        case
            when c.action_type = 'PT'
                then coalesce(
                    substring(c.commentary_text from 'Game Score ([0-9]+-[0-9]+)'),
                    split_part(
                        substring(c.commentary_text from 'Game Scores ([0-9,-]+)'),
                        ',',
                        substring(c.commentary_text from 'Game G([0-9]+), Game Scores')::integer
                    )
                )
        end as game_score,
        case
            when
                c.action_type = 'PT'
                and c.commentary_text like 'Point won by %'
                and position(',' in substring(c.commentary_text from 14)) > 1
                then
                    upper(
                        btrim(
                            split_part(substring(c.commentary_text from 14), ',', 1)
                        )
                    )
            when
                c.action_type = 'SSR'
                and c.commentary_text like 'Service change: % to serve'
                and length(c.commentary_text) > 25
                then
                    upper(
                        btrim(
                            left(
                                substring(c.commentary_text from 17),
                                length(c.commentary_text) - 25
                            )
                        )
                    )
        end as actor_name
    from {{ ref('wtt__fct_match_commentary') }} as c
    inner join match_players as mp
        on c.match_sk = mp.match_sk
    where
        c.action_type in ('PT', 'SSR', 'EXPD')
        {% if is_incremental() %}
            and (
                c.source_ingested_at > (select w.max_ingested_at from watermark as w)
                or c.match_sk in (select cm.match_sk from changed_matches as cm)
                or not exists (
                    select 1
                    from {{ this }} as existing
                    where existing.match_sk = c.match_sk
                )
            )
        {% endif %}
),

tagged as materialized (
    select
        match_sk,
        sequence_number,
        action_type,
        source_ingested_at,
        game_number,
        split_part(game_score, '-', 1)::integer as p1_score,
        split_part(game_score, '-', 2)::integer as p2_score,
        case
            when actor_name is null then null::smallint
            when actor_name = 'UNKNOWN PLAYER' then 0::smallint
            when
                actor_name = any(p1_fg_names)
                and actor_name = any(p2_fg_names)
                then (-1)::smallint
            when actor_name = any(p1_fg_names) then 1::smallint
            when actor_name = any(p2_fg_names) then 2::smallint
            else (-1)::smallint
        end as raw_side
    from parsed
),

match_flags as materialized (
    select
        match_sk,
        max(source_ingested_at) as source_ingested_at,
        bool_or(raw_side = 1) as has_p1,
        bool_or(raw_side = 2) as has_p2,
        bool_or(raw_side is null and action_type = 'PT') as has_null_pt,
        bool_or(action_type = 'EXPD') as has_expedite
    from tagged
    group by match_sk
),

resolved_actor as materialized (
    select
        t.match_sk,
        t.sequence_number,
        t.action_type,
        t.game_number,
        t.p1_score,
        t.p2_score,
        mf.source_ingested_at,
        mf.has_expedite,
        case
            when t.raw_side in (0, 1, 2) then t.raw_side
            when t.raw_side = -1 and mf.has_p1 and not mf.has_p2 then 2::smallint
            when t.raw_side = -1 and mf.has_p2 and not mf.has_p1 then 1::smallint
            else t.raw_side
        end as actor_side
    from tagged as t
    inner join match_flags as mf
        on t.match_sk = mf.match_sk
    where not mf.has_null_pt
),

ssr_only as (
    select
        match_sk,
        sequence_number,
        actor_side,
        count(*) filter (
            where actor_side not in (1, 2) or actor_side is null
        ) over (
            partition by match_sk
            order by sequence_number
            rows between unbounded preceding and 1 preceding
        ) as unknown_before
    from resolved_actor
    where action_type = 'SSR'
),

named_ssr as (
    select
        match_sk,
        actor_side,
        unknown_before,
        row_number() over (
            partition by match_sk
            order by sequence_number
        ) as rn
    from ssr_only
    where actor_side in (1, 2)
),

opening_server as (
    select
        match_sk,
        case
            when (coalesce(unknown_before, 0) % 2) = 0 then (3 - actor_side)::smallint
            else actor_side
        end as open_server
    from named_ssr
    where rn = 1
),

with_epochs as (
    select
        r.match_sk,
        r.sequence_number,
        r.action_type,
        r.actor_side,
        r.game_number,
        r.p1_score,
        r.p2_score,
        r.source_ingested_at,
        r.has_expedite,
        os.open_server,
        count(*) filter (
            where r.action_type = 'SSR' and r.actor_side in (1, 2)
        ) over (
            partition by r.match_sk
            order by r.sequence_number
        ) as named_epoch
    from resolved_actor as r
    inner join opening_server as os
        on r.match_sk = os.match_sk
),

with_server as (
    select
        match_sk,
        sequence_number,
        action_type,
        actor_side,
        game_number,
        p1_score,
        p2_score,
        source_ingested_at,
        has_expedite,
        case
            when
                (
                    count(*) filter (
                        where
                        action_type = 'SSR'
                        and (actor_side not in (1, 2) or actor_side is null)
                    ) over (
                        partition by match_sk, named_epoch
                        order by sequence_number
                    ) % 2
                ) = 0
                then
                    coalesce(
                        max(
                            case
                                when action_type = 'SSR' and actor_side in (1, 2)
                                    then actor_side
                            end
                        ) over (partition by match_sk, named_epoch),
                        open_server
                    )
            else
                (
                    3 - coalesce(
                        max(
                            case
                                when action_type = 'SSR' and actor_side in (1, 2)
                                    then actor_side
                            end
                        ) over (partition by match_sk, named_epoch),
                        open_server
                    )
                )::smallint
        end as logged_server
    from with_epochs
),

points_with_next_scores as (
    select
        match_sk,
        sequence_number,
        actor_side,
        logged_server,
        game_number,
        source_ingested_at,
        has_expedite,
        case when actor_side = 1 then p1_score else p2_score end as own_score,
        -- The lowest score that each player still had before a later point.
        case
            when actor_side = 1
                then min(p1_score - (actor_side = 1)::integer) over later_points
            else min(p2_score - (actor_side = 2)::integer) over later_points
        end as own_score_later
    from with_server
    where
        action_type = 'PT'
        and actor_side in (1, 2)
    window later_points as (
        partition by match_sk, game_number
        order by sequence_number
        rows between 1 following and unbounded following
    )
),

numbered_points as (
    select
        match_sk,
        actor_side,
        logged_server,
        game_number,
        source_ingested_at,
        has_expedite,
        row_number() over (
            partition by match_sk, game_number
            order by sequence_number
        ) - 1 as points_before
    from points_with_next_scores
    -- A point was taken back if its winner had a lower score later.
    where
        own_score_later is null
        or own_score <= own_score_later
),

-- Two serves each in turn, one each from 10-10, and the other player starts the
-- next game.
kept_points as (
    select
        match_sk,
        actor_side,
        logged_server,
        points_before,
        source_ingested_at,
        has_expedite,
        case
            when
                (
                    game_number - 1
                    + case
                        when points_before < 20 then points_before / 2
                        else points_before - 10
                    end
                ) % 2 = 0
                then 1::smallint
            else 2::smallint
        end as server_if_p1_opens
    from numbered_points
),

-- The share of the log that fits player 1 serving first. The first two points of a
-- game do not count, as the log is often late there.
with_opener_fit as (
    select
        match_sk,
        actor_side,
        logged_server,
        source_ingested_at,
        server_if_p1_opens,
        avg((logged_server = server_if_p1_opens)::integer)
        filter (where points_before >= 2)
            over (partition by match_sk) as p1_share,
        -- With the expedite rule the serve changes after every point.
        case when has_expedite then 0.95 else 0.75 end as least_share
    from kept_points
),

served_points as (
    select
        match_sk,
        actor_side,
        source_ingested_at,
        case
            when p1_share >= least_share then server_if_p1_opens
            when p1_share <= 1 - least_share then (3 - server_if_p1_opens)::smallint
            -- Not clear who served first: all there is, is the log.
            else logged_server
        end as server_side
    from with_opener_fit
),

point_totals as materialized (
    select
        match_sk,
        max(source_ingested_at) as source_ingested_at,
        count(*)::smallint as total_points,
        count(*) filter (where actor_side = 1)::smallint as p1_won,
        count(*) filter (where actor_side = 2)::smallint as p2_won,
        count(*) filter (where server_side = 1)::smallint as p1_serve_points,
        count(*) filter (where server_side = 1 and actor_side = 1)::smallint as p1_serve_won,
        count(*) filter (where server_side = 2)::smallint as p2_serve_points,
        count(*) filter (where server_side = 2 and actor_side = 2)::smallint as p2_serve_won
    from served_points
    group by match_sk
    having count(*) > 0
),

match_agg as materialized (
    select
        mp.match_sk,
        mp.event_sk,
        mp.p1_player_sk,
        mp.p2_player_sk,
        mp.gender_category,
        mp.best_of,
        mp.is_rating_eligible,
        mp.points_won_p1,
        mp.points_won_p2,
        (
            coalesce(mp.sudden_death_point, 99) = 11
            and coalesce(mp.advantage_per_game, 2) = 1
        ) as has_sudden_death_11_10,
        pt.source_ingested_at,
        pt.total_points,
        pt.p1_won,
        pt.p2_won,
        pt.p1_serve_points,
        pt.p1_serve_won,
        pt.p2_serve_points,
        pt.p2_serve_won
    from point_totals as pt
    inner join match_players as mp
        on pt.match_sk = mp.match_sk
)

select
    match_sk,
    event_sk,
    p1_player_sk as player_sk,
    p2_player_sk as opponent_player_sk,
    1::smallint as player_side,
    'wtt'::text as source_system,
    gender_category,
    best_of,
    is_rating_eligible,
    false as has_6_6_decider,
    has_sudden_death_11_10,
    (
        points_won_p1 is not null
        and points_won_p2 is not null
        and total_points = (points_won_p1 + points_won_p2)
    ) as is_point_log_complete,
    total_points as points_played,
    p1_won as points_won,
    p2_won as points_lost,
    p1_serve_points as serve_points,
    p1_serve_won as serve_won,
    (p1_serve_points - p1_serve_won)::smallint as serve_lost,
    p2_serve_points as receive_points,
    (p2_serve_points - p2_serve_won)::smallint as receive_won,
    p2_serve_won as receive_lost,
    source_ingested_at
from match_agg

union all

select
    match_sk,
    event_sk,
    p2_player_sk as player_sk,
    p1_player_sk as opponent_player_sk,
    2::smallint as player_side,
    'wtt'::text as source_system,
    gender_category,
    best_of,
    is_rating_eligible,
    false as has_6_6_decider,
    has_sudden_death_11_10,
    (
        points_won_p1 is not null
        and points_won_p2 is not null
        and total_points = (points_won_p1 + points_won_p2)
    ) as is_point_log_complete,
    total_points as points_played,
    p2_won as points_won,
    p1_won as points_lost,
    p2_serve_points as serve_points,
    p2_serve_won as serve_won,
    (p2_serve_points - p2_serve_won)::smallint as serve_lost,
    p1_serve_points as receive_points,
    (p1_serve_points - p1_serve_won)::smallint as receive_won,
    p1_serve_won as receive_lost,
    source_ingested_at
from match_agg
