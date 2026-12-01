{% macro normalize_player_name_tokens(expr) -%}
    (
        select string_agg(tok, ' ' order by tok asc)
        from unnest(
            regexp_split_to_array(
                btrim(
                    regexp_replace(
                        translate(
                            lower(btrim({{ expr }})),
                            'áàâãäåāăąçćčďéèêëēĕėęěğíìîïĩīĭįıłńñňóòôõöøōŏőŕřśšşťúùûüũūŭůűųýÿźżž',
                            'aaaaaaaaacccdeeeeeeeeegiiiiiiiiilnnnooooooooorrssstuuuuuuuuuuyyzzz'
                        ),
                        '[-''.]',
                        ' ',
                        'g'
                    )
                ),
                '\s+'
            )
        ) as tok
    )
{%- endmacro %}
