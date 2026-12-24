{% macro jsonb_text(obj, camel_key, pascal_key=none) -%}
    {%- if pascal_key is not none -%}
        nullif(
            btrim(
                coalesce({{ obj }} ->> '{{ camel_key }}', {{ obj }} ->> '{{ pascal_key }}')
            ),
            ''
        )
    {%- else -%}
        nullif(btrim({{ obj }} ->> '{{ camel_key }}'), '')
    {%- endif -%}
{%- endmacro %}

{% macro jsonb_cast_int(obj, camel_key, pascal_key=none, sql_type='integer') -%}
    {%- set expr -%}
        {%- if pascal_key is not none -%}
            btrim(
                coalesce({{ obj }} ->> '{{ camel_key }}', {{ obj }} ->> '{{ pascal_key }}')
            )
        {%- else -%}
            btrim({{ obj }} ->> '{{ camel_key }}')
        {%- endif -%}
    {%- endset -%}
    case
        when {{ expr }} ~ '^[0-9]+$'
            then ({{ expr }})::{{ sql_type }}
    end
{%- endmacro %}

{% macro parse_wtt_timestamp_utc(col) -%}
    case
        when
            {{ col }} ~ '^[0-9]{2}/[0-9]{2}/[0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2}$'
            and {{ col }} not like '01/01/0001%'
            then to_timestamp({{ col }} || ' +00', 'MM/DD/YYYY HH24:MI:SS TZH')
        when
            {{ col }}
            ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?(Z|[+-][0-9]{2}(:?[0-9]{2})?)$'
            and {{ col }} not like '0001-01-01%'
            then {{ col }}::timestamptz
        when
            {{ col }} ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?$'
            and {{ col }} not like '0001-01-01%'
            then {{ col }}::timestamp at time zone 'UTC'
    end
{%- endmacro %}

{% macro parse_wtt_timestamp_local(col) -%}
    case
        when
            {{ col }} ~ '^[0-9]{2}/[0-9]{2}/[0-9]{4} [0-9]{2}:[0-9]{2}:[0-9]{2}$'
            and {{ col }} not like '01/01/0001%'
            then
                to_timestamp({{ col }} || ' +00', 'MM/DD/YYYY HH24:MI:SS TZH')
                at time zone 'UTC'
        when
            {{ col }} ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]+)?$'
            and {{ col }} not like '0001-01-01%'
            then {{ col }}::timestamp
    end
{%- endmacro %}

{% macro jsonb_safe_bool(obj, key, default_sql='false') -%}
    case
        when jsonb_typeof({{ obj }} -> '{{ key }}') = 'boolean'
            then ({{ obj }} ->> '{{ key }}')::boolean
        else {{ default_sql }}
    end
{%- endmacro %}

{% macro jsonb_safe_int(obj, key, sql_type='integer', positive_only=false) -%}
    {%- if sql_type not in ('smallint', 'integer', 'bigint') -%}
        {{ exceptions.raise_compiler_error(
            "Unsupported sql_type for jsonb_safe_int: " ~ sql_type
        ) }}
    {%- endif -%}
    {%- set pattern = '^[1-9][0-9]*$' if positive_only else '^[0-9]+$' -%}
    {%- set raw = "btrim(coalesce(" ~ obj ~ " ->> '" ~ key ~ "', ''))" -%}
    case
        when jsonb_typeof({{ obj }} -> '{{ key }}') not in ('number', 'string')
            then null::{{ sql_type }}
        when {{ raw }} !~ '{{ pattern }}'
            then null::{{ sql_type }}
    {%- if sql_type == 'smallint' %}
        when char_length({{ raw }}) > 5
            then null::smallint
        when ({{ raw }})::integer > 32767
            then null::smallint
        else ({{ raw }})::smallint
    {%- elif sql_type == 'integer' %}
        when char_length({{ raw }}) > 10
            then null::integer
        when ({{ raw }})::bigint > 2147483647
            then null::integer
        else ({{ raw }})::integer
    {%- else %}
        when char_length({{ raw }}) > 18
            then null::bigint
        else ({{ raw }})::bigint
    {%- endif %}
    end
{%- endmacro %}

{% macro jsonb_safe_iso_date(obj, key, allow_timestamp_prefix=false) -%}
    {%- set raw = "btrim(coalesce(" ~ obj ~ " ->> '" ~ key ~ "', ''))" -%}
    {%- set date_str = "left(" ~ raw ~ ", 10)" if allow_timestamp_prefix else raw -%}
    {%- set pattern = (
        '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])($|[Tt ])'
        if allow_timestamp_prefix
        else '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$'
    ) -%}
    case
        when jsonb_typeof({{ obj }} -> '{{ key }}') is distinct from 'string'
            then null::date
        when {{ raw }} !~ '{{ pattern }}'
            then null::date
        when
            substring({{ date_str }} from 6 for 2) in ('04', '06', '09', '11')
            and substring({{ date_str }} from 9 for 2)::integer > 30
            then null::date
        when
            substring({{ date_str }} from 6 for 2) = '02'
            and substring({{ date_str }} from 9 for 2)::integer > 29
            then null::date
        when
            substring({{ date_str }} from 6 for 2) = '02'
            and substring({{ date_str }} from 9 for 2) = '29'
            and not (
                (
                    substring({{ date_str }} from 1 for 4)::integer % 4 = 0
                    and substring({{ date_str }} from 1 for 4)::integer % 100 <> 0
                )
                or substring({{ date_str }} from 1 for 4)::integer % 400 = 0
            )
            then null::date
        else ({{ date_str }})::date
    end
{%- endmacro %}

{% macro jsonb_safe_iso_timestamptz(obj, key) -%}
    {%- set raw = "btrim(coalesce(" ~ obj ~ " ->> '" ~ key ~ "', ''))" -%}
    case
        when jsonb_typeof({{ obj }} -> '{{ key }}') is distinct from 'string'
            then null::timestamptz
        when
            {{ raw }}
            !~ '^[1-9][0-9]{3}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])[Tt ]([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9](\.[0-9]+)?([Zz]|[+-](0[0-9]|1[0-4]):?[0-5][0-9])$'
            then null::timestamptz
        when
            substring({{ raw }} from 6 for 2) in ('04', '06', '09', '11')
            and substring({{ raw }} from 9 for 2)::integer > 30
            then null::timestamptz
        when
            substring({{ raw }} from 6 for 2) = '02'
            and substring({{ raw }} from 9 for 2)::integer > 29
            then null::timestamptz
        when
            substring({{ raw }} from 6 for 2) = '02'
            and substring({{ raw }} from 9 for 2) = '29'
            and not (
                (
                    substring({{ raw }} from 1 for 4)::integer % 4 = 0
                    and substring({{ raw }} from 1 for 4)::integer % 100 <> 0
                )
                or substring({{ raw }} from 1 for 4)::integer % 400 = 0
            )
            then null::timestamptz
        else ({{ raw }})::timestamptz
    end
{%- endmacro %}
