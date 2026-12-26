{% macro transliterate_hangul_rr(expr) -%}
    -- Pure Revised Romanization of Korean (RR) for Hangul syllables
    -- (U+AC00..U+D7A3), leaving all non-Hangul characters untouched.
    -- Outputs lowercase Latin for Hangul syllables; call over a distinct-names
    -- CTE so Postgres evaluates per unique string rather than per match row.
    (
        select
            string_agg(
                case
                    when ascii(ch.c) between 44032 and 55203
                        then
                            (
                                array[
                                    'g', 'kk', 'n', 'd', 'tt', 'r', 'm', 'b',
                                    'pp', 's', 'ss', '', 'j', 'jj', 'ch', 'k',
                                    't', 'p', 'h'
                                ]
                            )[((ascii(ch.c) - 44032) / 588) + 1]
                            || (
                                array[
                                    'a', 'ae', 'ya', 'yae', 'eo', 'e', 'yeo',
                                    'ye', 'o', 'wa', 'wae', 'oe', 'yo', 'u',
                                    'wo', 'we', 'wi', 'yu', 'eu', 'ui', 'i'
                                ]
                            )[(((ascii(ch.c) - 44032) % 588) / 28) + 1]
                            || (
                                array[
                                    '', 'k', 'k', 'k', 'n', 'n', 'n', 't',
                                    'l', 'k', 'm', 'l', 'l', 'l', 'p', 'l',
                                    'm', 'p', 'p', 't', 't', 'ng', 't', 't',
                                    'k', 't', 'p', 't'
                                ]
                            )[((ascii(ch.c) - 44032) % 28) + 1]
                    else ch.c
                end,
                ''
                order by ch.ord
            )
        from regexp_split_to_table({{ expr }}, '')
            with ordinality as ch (c, ord)
    )
{%- endmacro %}


{% macro transliterate_hangul(expr) -%}
    -- Pure Postgres Hangul -> 2-token 'Family Givenname' romanizer matching
    -- WTT Korean player naming (e.g. '신유빈' -> 'Shin Yubin', '김이수' ->
    -- 'Kim Isu', '남궁민' -> 'Namgung Min'). Applies the common Korean surname
    -- map strictly to the leading 1- or 2-syllable surname, uses Revised
    -- Romanization joined into 1 given-name token for remaining syllables, and
    -- passes non-Hangul text through untouched.
    (
        select
            case
                when p.cleaned is null then null::text
                when p.cleaned !~ '[가-힣]' then p.cleaned
                when p.family_ko is not null and p.given_ko is not null
                    then
                        coalesce(
                            case p.family_ko
                                when '남궁' then 'Namgung'
                                when '선우' then 'Seonwoo'
                                when '황보' then 'Hwangbo'
                                when '제갈' then 'Jegal'
                                when '사공' then 'Sagong'
                                when '독고' then 'Dokgo'
                                when '김' then 'Kim'
                                when '이' then 'Lee'
                                when '박' then 'Park'
                                when '최' then 'Choi'
                                when '정' then 'Jung'
                                when '강' then 'Kang'
                                when '조' then 'Cho'
                                when '윤' then 'Yoon'
                                when '장' then 'Jang'
                                when '임' then 'Lim'
                                when '한' then 'Han'
                                when '오' then 'Oh'
                                when '서' then 'Seo'
                                when '신' then 'Shin'
                                when '권' then 'Kwon'
                                when '황' then 'Hwang'
                                when '안' then 'An'
                                when '송' then 'Song'
                                when '류' then 'Ryu'
                                when '유' then 'Yoo'
                                when '홍' then 'Hong'
                                when '전' then 'Jeon'
                                when '고' then 'Ko'
                                when '문' then 'Moon'
                                when '양' then 'Yang'
                                when '손' then 'Son'
                                when '배' then 'Bae'
                                when '백' then 'Baek'
                                when '허' then 'Heo'
                                when '남' then 'Nam'
                                when '심' then 'Shim'
                                when '노' then 'Roh'
                                when '하' then 'Ha'
                                when '주' then 'Joo'
                                when '구' then 'Koo'
                                when '성' then 'Seong'
                                when '차' then 'Cha'
                                when '우' then 'Woo'
                                when '진' then 'Jin'
                                when '민' then 'Min'
                                when '나' then 'Na'
                                when '지' then 'Ji'
                                when '엄' then 'Eom'
                                when '변' then 'Byun'
                                when '채' then 'Chae'
                            end,
                            upper(left(p.family_rr, 1)) || substring(p.family_rr from 2)
                        )
                        || ' '
                        || upper(left(p.given_rr, 1))
                        || substring(p.given_rr from 2)
                when p.cleaned ~ '^[가-힣\s]+$'
                    then initcap(p.full_rr)
                else p.full_rr
            end
        from (
            select
                s.cleaned,
                s.family_ko,
                s.given_ko,
                case
                    when s.family_ko is not null
                        then {{ transliterate_hangul_rr('s.family_ko') }}
                end as family_rr,
                case
                    when s.given_ko is not null
                        then {{ transliterate_hangul_rr('s.given_ko') }}
                end as given_rr,
                case
                    when s.cleaned is not null and s.family_ko is null
                        then {{ transliterate_hangul_rr('s.cleaned') }}
                end as full_rr
            from (
                select
                    b.cleaned,
                    case
                        when
                            b.cleaned ~ '^[가-힣]+$'
                            and char_length(b.cleaned) between 2 and 4
                            then
                                case
                                    when
                                        char_length(b.cleaned) >= 3
                                        and left(b.cleaned, 2) in (
                                            '남궁', '선우', '황보',
                                            '제갈', '사공', '독고'
                                        )
                                        then left(b.cleaned, 2)
                                    else left(b.cleaned, 1)
                                end
                        when
                            b.cleaned ~ '^[가-힣]+\s+[가-힣]+$'
                            and char_length(replace(b.cleaned, ' ', ''))
                            between 2 and 4
                            and (
                                char_length(split_part(b.cleaned, ' ', 1)) = 1
                                or split_part(b.cleaned, ' ', 1) in (
                                    '남궁', '선우', '황보',
                                    '제갈', '사공', '독고'
                                )
                            )
                            then split_part(b.cleaned, ' ', 1)
                    end as family_ko,
                    case
                        when
                            b.cleaned ~ '^[가-힣]+$'
                            and char_length(b.cleaned) between 2 and 4
                            then
                                case
                                    when
                                        char_length(b.cleaned) >= 3
                                        and left(b.cleaned, 2) in (
                                            '남궁', '선우', '황보',
                                            '제갈', '사공', '독고'
                                        )
                                        then substring(b.cleaned from 3)
                                    else substring(b.cleaned from 2)
                                end
                        when
                            b.cleaned ~ '^[가-힣]+\s+[가-힣]+$'
                            and char_length(replace(b.cleaned, ' ', ''))
                            between 2 and 4
                            and (
                                char_length(split_part(b.cleaned, ' ', 1)) = 1
                                or split_part(b.cleaned, ' ', 1) in (
                                    '남궁', '선우', '황보',
                                    '제갈', '사공', '독고'
                                )
                            )
                            then split_part(b.cleaned, ' ', 2)
                    end as given_ko
                from (
                    select
                        nullif(
                            btrim(
                                regexp_replace(coalesce({{ expr }}, ''), '\s+', ' ', 'g')
                            ),
                            ''
                        ) as cleaned
                ) as b
            ) as s
        ) as p
    )
{%- endmacro %}
