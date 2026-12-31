-- Unified players dimension deduplicated on player_sk across WTT, TTBL,
-- TTBL Damen, Japan T.League, ETTU, Polish Superliga/Ekstraklasa, MLTT,
-- JTTA All-Japan Championships, UK British League Premier, China domestic events,
-- Swedish competitions (Pingisligan & Bordtennis-SM), ITTF-hosted events
-- (results.ittf.com), India Ultimate Table Tennis (UTT), Ukrainian senior
-- competitions (ua-tabletennis.com), Russian competitions (PLNT & FNTR),
-- Korean competitions (KSOC & KTTP), Spanish leagues (Superdivisión),
-- Multi-Sport Games / European continental events (multisport), German
-- National Championships (germany_dm), and USA National Championships & US
-- Open (usa).
-- Reconciled players strictly preserve WTT canonical names and metadata
-- (required by WTT commentary attribution), backfill NULL bio/photo fields from
-- any active aliased WTT ITTF IDs (corrections.wtt_player_alias), and then let
-- league profiles backfill remaining NULL dob/hand/grip/style/head_shot and
-- attach physical, sponsor, club, and QTTR enrichment; league-only players
-- appear with their deterministic source player_sk and IOC country/organization
-- display names.
with all_keys as (
    select w.player_sk
    from {{ ref('wtt__dim_players') }} as w
    left join {{ ref('wtt_player_alias_overrides') }} as wa
        on w.ittf_id = wa.alias_ittf_id::text
    where wa.alias_ittf_id is null
    union
    select player_sk from {{ ref('ttbl__dim_players') }}
    union
    select player_sk from {{ ref('ttbl_damen__dim_players') }}
    union
    select player_sk from {{ ref('tleague__dim_players') }}
    union
    select player_sk from {{ ref('ettu__dim_players') }}
    union
    select player_sk from {{ ref('pl_superliga__dim_players') }}
    union
    select player_sk from {{ ref('mltt__dim_players') }}
    union
    select player_sk
    from {{ ref('jtta__dim_players') }}
    where not is_mart_excluded
    union
    select player_sk
    from {{ ref('uk__dim_players') }}
    where not is_mart_excluded
    union
    select player_sk from {{ ref('china__dim_players') }}
    union
    select player_sk from {{ ref('sweden__dim_players') }}
    union
    select player_sk from {{ ref('results_ittf__dim_players') }}
    union
    select player_sk from {{ ref('utt__dim_players') }}
    union
    select player_sk
    from {{ ref('ukraine__dim_players') }}
    where not is_mart_excluded
    union
    select player_sk
    from {{ ref('russia__dim_players') }}
    where not is_mart_excluded
    union
    select player_sk
    from {{ ref('korea__dim_players') }}
    where not is_mart_excluded
    union
    select player_sk from {{ ref('spain__dim_players') }}
    union
    select player_sk from {{ ref('multisport__dim_players') }}
    union
    select player_sk from {{ ref('germany_dm__dim_players') }}
    union
    select player_sk
    from {{ ref('usa__dim_players') }}
    where not is_mart_excluded
),

country_lookup as (
    select
        country_code,
        max(country_name) as country_name
    from {{ ref('int_wtt_player_catalog') }}
    where
        country_code is not null
        and country_name is not null
    group by country_code
),

org_lookup as (
    select
        organization_code,
        max(organization_name) as organization_name
    from {{ ref('int_wtt_player_catalog') }}
    where
        organization_code is not null
        and organization_name is not null
    group by organization_code
),

-- Backfill NULL WTT/ITTF profile fields on a canonical player from any of their
-- active aliased ITTF IDs (e.g. photo on one ID, hand/grip/style on the other).
wtt_alias_profiles as (
    select
        {{ player_sk('wa.canonical_ittf_id') }} as player_sk,
        (
            array_agg(
                a.player_given_name
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where nullif(btrim(a.player_given_name), '') is not null)
        )[1] as player_given_name,
        (
            array_agg(
                a.player_family_name
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where nullif(btrim(a.player_family_name), '') is not null)
        )[1] as player_family_name,
        (
            array_agg(
                a.country_code
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where nullif(btrim(a.country_code), '') is not null)
        )[1] as country_code,
        (
            array_agg(
                a.country_name
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where nullif(btrim(a.country_name), '') is not null)
        )[1] as country_name,
        (
            array_agg(
                a.organization_code
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where nullif(btrim(a.organization_code), '') is not null)
        )[1] as organization_code,
        (
            array_agg(
                a.organization_name
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where nullif(btrim(a.organization_name), '') is not null)
        )[1] as organization_name,
        (
            array_agg(
                a.dob
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where a.dob is not null)
        )[1] as dob,
        (
            array_agg(
                a.gender
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where a.gender in ('M', 'F'))
        )[1] as gender,
        (
            array_agg(
                a.hand
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where nullif(btrim(a.hand), '') is not null)
        )[1] as hand,
        (
            array_agg(
                a.grip
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where nullif(btrim(a.grip), '') is not null)
        )[1] as grip,
        (
            array_agg(
                a.style
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where nullif(btrim(a.style), '') is not null)
        )[1] as style,
        (
            array_agg(
                a.head_shot
                order by a.in_wtt_dim_players desc, a.ittf_id asc
            ) filter (where nullif(btrim(a.head_shot), '') is not null)
        )[1] as head_shot,
        bool_or(a.has_wtt_profile) as has_wtt_profile
    from {{ ref('wtt_player_alias_overrides') }} as wa
    inner join {{ ref('int_wtt_player_catalog') }} as a
        on wa.alias_ittf_id::text = a.ittf_id
    group by wa.canonical_ittf_id
),

jtta_players as (
    select *
    from {{ ref('jtta__dim_players') }}
    where not is_mart_excluded
),

uk_players as (
    select *
    from {{ ref('uk__dim_players') }}
    where not is_mart_excluded
),

ukraine_players as (
    select *
    from {{ ref('ukraine__dim_players') }}
    where not is_mart_excluded
),

russia_players as (
    select *
    from {{ ref('russia__dim_players') }}
    where not is_mart_excluded
),

korea_players as (
    select *
    from {{ ref('korea__dim_players') }}
    where not is_mart_excluded
),

usa_players as (
    select *
    from {{ ref('usa__dim_players') }}
    where not is_mart_excluded
),

merged as (
    select
        k.player_sk,
        coalesce(
            w.ittf_id,
            t.ittf_id,
            td.ittf_id,
            tl.ittf_id,
            e.ittf_id,
            pl.ittf_id,
            ml.ittf_id,
            jp.ittf_id,
            uk.ittf_id,
            ch.ittf_id,
            se.ittf_id,
            ri.ittf_id,
            ut.ittf_id,
            ua.ittf_id,
            ru.ittf_id,
            ko.ittf_id,
            es.ittf_id,
            ms.ittf_id,
            gdm.ittf_id,
            us.ittf_id
        ) as ittf_id,
        coalesce(
            w.player_name,
            t.player_name,
            td.player_name,
            tl.player_name,
            e.player_name,
            pl.player_name,
            ml.player_name,
            jp.player_name,
            uk.player_name,
            ch.player_name,
            se.player_name,
            ri.player_name,
            ut.player_name,
            ua.player_name,
            ru.player_name,
            ko.player_name,
            es.player_name,
            ms.player_name,
            gdm.player_name,
            us.player_name
        ) as player_name,
        coalesce(
            w.player_given_name,
            wa.player_given_name,
            t.player_given_name,
            td.player_given_name,
            tl.player_given_name,
            e.player_given_name,
            pl.player_given_name,
            ml.player_given_name,
            jp.player_given_name,
            uk.player_given_name,
            ch.player_given_name,
            se.player_given_name,
            ri.player_given_name,
            ut.player_given_name,
            ua.player_given_name,
            ru.player_given_name,
            ko.player_given_name,
            es.player_given_name,
            ms.player_given_name,
            gdm.player_given_name,
            us.player_given_name
        ) as player_given_name,
        coalesce(
            w.player_family_name,
            wa.player_family_name,
            t.player_family_name,
            td.player_family_name,
            tl.player_family_name,
            e.player_family_name,
            pl.player_family_name,
            ml.player_family_name,
            jp.player_family_name,
            uk.player_family_name,
            ch.player_family_name,
            se.player_family_name,
            ri.player_family_name,
            ut.player_family_name,
            ua.player_family_name,
            ru.player_family_name,
            ko.player_family_name,
            es.player_family_name,
            ms.player_family_name,
            gdm.player_family_name,
            us.player_family_name
        ) as player_family_name,
        coalesce(
            w.country_code,
            wa.country_code,
            t.country_code,
            td.country_code,
            tl.country_code,
            e.country_code,
            pl.country_code,
            ml.country_code,
            jp.country_code,
            uk.country_code,
            ch.country_code,
            se.country_code,
            ri.country_code,
            ut.country_code,
            ua.country_code,
            ru.country_code,
            ko.country_code,
            es.country_code,
            ms.country_code,
            gdm.country_code,
            us.country_code
        ) as country_code,
        coalesce(
            w.country_name,
            wa.country_name,
            t.country_name,
            td.country_name,
            tl.country_name,
            e.country_name,
            pl.country_name,
            ml.country_name,
            jp.country_name,
            uk.country_name,
            ch.country_name,
            se.country_name,
            ri.country_name,
            ut.country_name,
            ua.country_name,
            ru.country_name,
            ko.country_name,
            es.country_name,
            ms.country_name,
            gdm.country_name,
            us.country_name
        ) as raw_country_name,
        coalesce(
            w.organization_code,
            wa.organization_code,
            t.organization_code,
            td.organization_code,
            tl.organization_code,
            e.organization_code,
            pl.organization_code,
            ml.organization_code,
            jp.organization_code,
            uk.organization_code,
            ch.organization_code,
            se.organization_code,
            ri.organization_code,
            ut.organization_code,
            ua.organization_code,
            ru.organization_code,
            ko.organization_code,
            es.organization_code,
            ms.organization_code,
            gdm.organization_code,
            us.organization_code
        ) as organization_code,
        coalesce(
            w.organization_name,
            wa.organization_name,
            t.organization_name,
            td.organization_name,
            tl.organization_name,
            e.organization_name,
            pl.organization_name,
            ml.organization_name,
            jp.organization_name,
            uk.organization_name,
            ch.organization_name,
            se.organization_name,
            ri.organization_name,
            ut.organization_name,
            ua.organization_name,
            ru.organization_name,
            ko.organization_name,
            es.organization_name,
            ms.organization_name,
            gdm.organization_name,
            us.organization_name
        ) as raw_organization_name,
        coalesce(
            w.dob,
            wa.dob,
            t.dob,
            td.dob,
            tl.dob,
            e.dob,
            pl.dob,
            ml.dob,
            jp.dob,
            uk.dob,
            ch.dob,
            se.dob,
            ri.dob,
            ut.dob,
            ua.dob,
            ru.dob,
            ko.dob,
            es.dob,
            ms.dob,
            gdm.dob,
            us.dob
        ) as dob,
        coalesce(
            w.gender,
            wa.gender,
            t.gender,
            td.gender,
            tl.gender,
            e.gender,
            pl.gender,
            ml.gender,
            jp.gender,
            uk.gender,
            ch.gender,
            se.gender,
            ri.gender,
            ut.gender,
            ua.gender,
            ru.gender,
            ko.gender,
            es.gender,
            ms.gender,
            gdm.gender,
            us.gender
        ) as gender,
        coalesce(
            w.hand,
            wa.hand,
            t.hand,
            td.hand,
            tl.hand,
            e.hand,
            pl.hand,
            ml.hand,
            jp.hand,
            uk.hand,
            ch.hand,
            se.hand,
            ri.hand,
            ut.hand,
            ua.hand,
            ru.hand,
            ko.hand,
            es.hand,
            ms.hand,
            gdm.hand,
            us.hand
        ) as hand,
        coalesce(
            w.grip,
            wa.grip,
            t.grip,
            td.grip,
            tl.grip,
            e.grip,
            pl.grip,
            ml.grip,
            jp.grip,
            uk.grip,
            ch.grip,
            se.grip,
            ri.grip,
            ut.grip,
            ua.grip,
            ru.grip,
            ko.grip,
            es.grip,
            ms.grip,
            gdm.grip,
            us.grip
        ) as grip,
        coalesce(
            w.style,
            wa.style,
            t.style,
            td.style,
            tl.style,
            e.style,
            pl.style,
            ml.style,
            jp.style,
            uk.style,
            ch.style,
            se.style,
            ri.style,
            ut.style,
            ua.style,
            ru.style,
            ko.style,
            es.style,
            ms.style,
            gdm.style,
            us.style
        ) as style,
        coalesce(
            w.head_shot,
            wa.head_shot,
            t.head_shot,
            td.head_shot,
            tl.head_shot,
            e.head_shot,
            pl.head_shot,
            ml.head_shot,
            jp.head_shot,
            uk.head_shot,
            ch.head_shot,
            se.head_shot,
            ri.head_shot,
            ut.head_shot,
            ua.head_shot,
            ru.head_shot,
            ko.head_shot,
            es.head_shot,
            ms.head_shot,
            gdm.head_shot,
            us.head_shot
        ) as head_shot,
        coalesce(w.has_wtt_profile, false)
        or coalesce(wa.has_wtt_profile, false) as has_wtt_profile,
        coalesce(t.height_cm, tl.height_cm, ch.height_cm, ko.height_cm) as height_cm,
        t.weight_kg,
        t.latest_outfitter_company as equipment_sponsor,
        coalesce(t.latest_team_name, td.latest_team_name, gdm.latest_club)
            as ttbl_team_name,
        coalesce(t.latest_qttr_value, td.latest_qttr_value, gdm.latest_qttr_value)
            as ttbl_qttr_value
    from all_keys as k
    left join {{ ref('int_wtt_player_catalog') }} as w
        on k.player_sk = w.player_sk
    left join wtt_alias_profiles as wa
        on k.player_sk = wa.player_sk
    left join {{ ref('ttbl__dim_players') }} as t
        on k.player_sk = t.player_sk
    left join {{ ref('ttbl_damen__dim_players') }} as td
        on k.player_sk = td.player_sk
    left join {{ ref('tleague__dim_players') }} as tl
        on k.player_sk = tl.player_sk
    left join {{ ref('ettu__dim_players') }} as e
        on k.player_sk = e.player_sk
    left join {{ ref('pl_superliga__dim_players') }} as pl
        on k.player_sk = pl.player_sk
    left join {{ ref('mltt__dim_players') }} as ml
        on k.player_sk = ml.player_sk
    left join jtta_players as jp
        on k.player_sk = jp.player_sk
    left join uk_players as uk
        on k.player_sk = uk.player_sk
    left join {{ ref('china__dim_players') }} as ch
        on k.player_sk = ch.player_sk
    left join {{ ref('sweden__dim_players') }} as se
        on k.player_sk = se.player_sk
    left join {{ ref('results_ittf__dim_players') }} as ri
        on k.player_sk = ri.player_sk
    left join {{ ref('utt__dim_players') }} as ut
        on k.player_sk = ut.player_sk
    left join ukraine_players as ua
        on k.player_sk = ua.player_sk
    left join russia_players as ru
        on k.player_sk = ru.player_sk
    left join korea_players as ko
        on k.player_sk = ko.player_sk
    left join {{ ref('spain__dim_players') }} as es
        on k.player_sk = es.player_sk
    left join {{ ref('multisport__dim_players') }} as ms
        on k.player_sk = ms.player_sk
    left join {{ ref('germany_dm__dim_players') }} as gdm
        on k.player_sk = gdm.player_sk
    left join usa_players as us
        on k.player_sk = us.player_sk
)

select
    m.player_sk,
    m.ittf_id,
    m.player_name,
    m.player_given_name,
    m.player_family_name,
    m.country_code,
    coalesce(m.raw_country_name, cl.country_name) as country_name,
    m.organization_code,
    coalesce(m.raw_organization_name, ol.organization_name) as organization_name,
    m.dob,
    m.gender,
    m.hand,
    m.grip,
    m.style,
    m.head_shot,
    m.has_wtt_profile,
    m.height_cm,
    m.weight_kg,
    m.equipment_sponsor,
    m.ttbl_team_name,
    m.ttbl_qttr_value
from merged as m
left join country_lookup as cl
    on m.country_code = cl.country_code
left join org_lookup as ol
    on m.organization_code = ol.organization_code
