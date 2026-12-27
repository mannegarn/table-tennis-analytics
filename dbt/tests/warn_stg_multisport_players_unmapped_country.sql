{{ config(
    severity='warn',
    meta={'review_ui_fix': {
        'kind': 'code',
        'hint': (
            'A multisport player has an unrecognized country_code not in the '
            'known IOC / CGF / neutral list. Add any Wikipedia alias to the '
            'explicit CASE map in stg_multisport__players.sql.'
        )
    }},
) }}

-- Surface any multisport player whose normalized country_code is not in the
-- known IOC, CGF, territory, or neutral code list (so new Wikipedia ISO3/typo
-- aliases are caught instead of silently passing through).
select
    player_id,
    full_name,
    lang,
    gender,
    country_code_raw,
    country_code
from {{ ref('stg_multisport__players') }}
where
    country_code is not null
    and country_code not in (
        -- Standard IOC codes
        'AFG', 'ALB', 'ALG', 'AND', 'ANG', 'ANT', 'ARG', 'ARM', 'ARU', 'ASA',
        'AUS', 'AUT', 'AZE', 'BAH', 'BAN', 'BAR', 'BDI', 'BEL', 'BEN', 'BER',
        'BHU', 'BIH', 'BIZ', 'BLR', 'BOL', 'BOT', 'BRA', 'BRN', 'BRU', 'BUL',
        'BUR', 'CAF', 'CAM', 'CAN', 'CAY', 'CGO', 'CHA', 'CHI', 'CHN', 'CIV',
        'CMR', 'COD', 'COK', 'COL', 'COM', 'CPV', 'CRC', 'CRO', 'CUB', 'CYP',
        'CZE', 'DEN', 'DJI', 'DMA', 'DOM', 'ECU', 'EGY', 'ERI', 'ESA', 'ESP',
        'EST', 'ETH', 'FIJ', 'FIN', 'FRA', 'FSM', 'GAB', 'GAM', 'GBR', 'GBS',
        'GEO', 'GEQ', 'GER', 'GHA', 'GRE', 'GRN', 'GUA', 'GUI', 'GUM', 'GUY',
        'HAI', 'HKG', 'HON', 'HUN', 'INA', 'IND', 'IRI', 'IRL', 'IRQ', 'ISL',
        'ISR', 'ISV', 'ITA', 'IVB', 'JAM', 'JOR', 'JPN', 'KAZ', 'KEN', 'KGZ',
        'KIR', 'KOR', 'KOS', 'KSA', 'KUW', 'LAO', 'LAT', 'LBA', 'LBN', 'LBR',
        'LCA', 'LES', 'LIE', 'LTU', 'LUX', 'MAD', 'MAR', 'MAS', 'MAW', 'MDA',
        'MDV', 'MEX', 'MGL', 'MHL', 'MKD', 'MLI', 'MLT', 'MNE', 'MON', 'MOZ',
        'MRI', 'MTN', 'MYA', 'NAM', 'NCA', 'NED', 'NEP', 'NGR', 'NIG', 'NOR',
        'NRU', 'NZL', 'OMA', 'PAK', 'PAN', 'PAR', 'PER', 'PHI', 'PLE', 'PLW',
        'PNG', 'POL', 'POR', 'PRK', 'PUR', 'QAT', 'ROU', 'RSA', 'RUS', 'RWA',
        'SAM', 'SEN', 'SEY', 'SGP', 'SKN', 'SLE', 'SLO', 'SMR', 'SOL', 'SOM',
        'SRB', 'SRI', 'SSD', 'STP', 'SUD', 'SUI', 'SUR', 'SVK', 'SWE', 'SWZ',
        'SYR', 'TAN', 'TGA', 'THA', 'TJK', 'TKM', 'TLS', 'TOG', 'TPE', 'TTO',
        'TUN', 'TUR', 'TUV', 'UAE', 'UGA', 'UKR', 'URU', 'USA', 'UZB', 'VAN',
        'VEN', 'VIE', 'VIN', 'YEM', 'ZAM', 'ZIM',
        -- CGF home nations, territories, special & neutral designations
        'ENG', 'SCO', 'WAL', 'NIR', 'GGY', 'JEY', 'IMN', 'FLK', 'GIB', 'SHN',
        'MSR', 'TCA', 'AIA', 'NFK', 'NIU', 'WLF', 'NCL', 'TAH', 'MAC', 'FRO',
        'GRL', 'AIN', 'EOR', 'ROC', 'ROT', 'IOA', 'OAR', 'COR'
    )
