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
