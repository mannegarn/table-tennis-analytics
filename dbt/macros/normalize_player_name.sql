{% macro normalize_player_name_tokens(expr) -%}
    (
        select string_agg(tok, ' ' order by tok asc)
        from unnest(
            regexp_split_to_array(
                btrim(
                    regexp_replace(
                        translate(
                            replace(lower(btrim({{ expr }})), 'ß', 'ss'),
                            'áàâãäåāăąçćčďđéèêëēĕėęěğíìîïĩīĭįıłńñňóòôõöøōŏőŕřśšşșťțúùûüũūŭůűųýÿźżž',
                            'aaaaaaaaacccddeeeeeeeeegiiiiiiiiilnnnooooooooorrssssttuuuuuuuuuuyyzzz'
                        ),
                        '[-''.–—’‘]',
                        ' ',
                        'g'
                    )
                ),
                '\s+'
            )
        ) as tok
    )
{%- endmacro %}


{% macro distinct_name_tokens(expr) -%}
    array(
        select distinct tok
        from unnest(string_to_array({{ expr }}, ' ')) as tok
        where tok <> ''
        order by tok asc
    )
{%- endmacro %}


{% macro fuzzy_name_match_reason(tokens_a, tokens_b) -%}
    case
        when
            cardinality({{ tokens_a }}) >= 2
            and cardinality({{ tokens_b }}) >= 2
            and {{ tokens_a }} <> {{ tokens_b }}
            and (
                {{ tokens_a }} @> {{ tokens_b }}
                or {{ tokens_b }} @> {{ tokens_a }}
            )
            then 'name_subset'
        when
            exists (
                select 1
                from unnest({{ tokens_a }}) as t
                where
                    t = any({{ tokens_b }})
                    and char_length(t) >= 3
            )
            and exists (
                select 1
                from (
                    select
                        array(
                            select t
                            from unnest({{ tokens_a }}) as t
                            where not (t = any({{ tokens_b }}))
                        ) as diff_a,
                        array(
                            select t
                            from unnest({{ tokens_b }}) as t
                            where not (t = any({{ tokens_a }}))
                        ) as diff_b
                ) as d
                where
                    cardinality(d.diff_a) = 1
                    and cardinality(d.diff_b) = 1
                    and (
                        (
                            char_length(d.diff_a[1]) >= 4
                            and char_length(d.diff_b[1]) >= 4
                            and case
                                when
                                    octet_length(d.diff_a[1]) <= 255
                                    and octet_length(d.diff_b[1]) <= 255
                                    then levenshtein(d.diff_a[1], d.diff_b[1])
                            end = 1
                        )
                        or (
                            char_length(d.diff_a[1]) >= 3
                            and char_length(d.diff_a[1]) = char_length(d.diff_b[1])
                            and case
                                when
                                    octet_length(d.diff_a[1]) <= 255
                                    and octet_length(d.diff_b[1]) <= 255
                                    then levenshtein(d.diff_a[1], d.diff_b[1])
                            end = 2
                            and (
                                select string_agg(ch, '' order by ch asc)
                                from regexp_split_to_table(d.diff_a[1], '') as ch
                            ) = (
                                select string_agg(ch, '' order by ch asc)
                                from regexp_split_to_table(d.diff_b[1], '') as ch
                            )
                        )
                    )
            )
            then 'fuzzy_name'
    end
{%- endmacro %}
