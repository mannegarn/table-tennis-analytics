{% macro transliterate_cyrillic_ru(expr) -%}
    -- ICAO Doc 9303 clean Russian Cyrillic -> Latin char-by-char transliteration
    -- (33 Russian letters, bench-tested against live WTT RUS catalog; ъ/ь -> '').
    -- Existing Latin text passes through untouched and Title Case is preserved.
    (
        select
            case
                when src.raw_val is null then null::text
                when
                    src.raw_val ~ '[А-ЯЁ]'
                    and src.raw_val !~ '[а-яё]'
                    then initcap(lower(src.translit_val))
                else src.translit_val
            end
        from (
            select
                {{ expr }} as raw_val,
                translate(
                    (
                        select
                            string_agg(
                                case ch.c
                                    when 'Щ' then 'Shch'
                                    when 'щ' then 'shch'
                                    when 'Ж' then 'Zh'
                                    when 'ж' then 'zh'
                                    when 'Х' then 'Kh'
                                    when 'х' then 'kh'
                                    when 'Ц' then 'Ts'
                                    when 'ц' then 'ts'
                                    when 'Ч' then 'Ch'
                                    when 'ч' then 'ch'
                                    when 'Ш' then 'Sh'
                                    when 'ш' then 'sh'
                                    when 'Ю' then 'Iu'
                                    when 'ю' then 'iu'
                                    when 'Я' then 'Ia'
                                    when 'я' then 'ia'
                                    when 'Ъ' then ''
                                    when 'ъ' then ''
                                    when 'Ь' then ''
                                    when 'ь' then ''
                                    else ch.c
                                end,
                                ''
                                order by ch.ord
                            )
                        from regexp_split_to_table({{ expr }}, '')
                            with ordinality as ch (c, ord)
                    ),
                    'АБВГДЕЁЗИЙКЛМНОПРСТУФЫЭабвгдеёзийклмнопрстуфыэ',
                    'ABVGDEEZIIKLMNOPRSTUFYEabvgdeeziiklmnoprstufye'
                ) as translit_val
        ) as src
    )
{%- endmacro %}


{% macro normalize_cyrillic_match_key(expr) -%}
    -- Locale-independent lowercase + Ё/ё -> е + collapsed-whitespace matcher
    -- for comparing Russian Cyrillic names and championship titles across FNTR
    -- endpoints without relying on OS LC_CTYPE for non-ASCII lower().
    nullif(
        translate(
            btrim(regexp_replace(coalesce({{ expr }}, ''), '\s+', ' ', 'g')),
            'АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯёABCDEFGHIJKLMNOPQRSTUVWXYZ',
            'абвгдеежзийклмнопрстуфхцчшщъыьэюяеabcdefghijklmnopqrstuvwxyz'
        ),
        ''
    )
{%- endmacro %}
