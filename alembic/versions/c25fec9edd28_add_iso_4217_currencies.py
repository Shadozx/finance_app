"""add iso 4217 currencies

Revision ID: c25fec9edd28
Revises: 87ca5842ee8d
Create Date: 2026-12-17 18:52:41.002282

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c25fec9edd28'
down_revision: Union[str, Sequence[str], None] = '87ca5842ee8d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

currencies_table = sa.table(
    'currencies',
    sa.column('code', sa.String),
    sa.column('name', sa.String),
    sa.column('is_active', sa.Boolean),
    sa.column('decimal_places', sa.SmallInteger),
)

# ISO 4217 currencies with 0 or 2 minor units, excluding funds and the five seeded
# currencies; names as published by the standard
CURRENCIES = [
    {"code": "AED", "name": "UAE Dirham", "is_active": True, "decimal_places": 2},
    {"code": "AFN", "name": "Afghani", "is_active": True, "decimal_places": 2},
    {"code": "ALL", "name": "Lek", "is_active": True, "decimal_places": 2},
    {"code": "AMD", "name": "Armenian Dram", "is_active": True, "decimal_places": 2},
    {"code": "AOA", "name": "Kwanza", "is_active": True, "decimal_places": 2},
    {"code": "ARS", "name": "Argentine Peso", "is_active": True, "decimal_places": 2},
    {"code": "AUD", "name": "Australian Dollar", "is_active": True, "decimal_places": 2},
    {"code": "AWG", "name": "Aruban Florin", "is_active": True, "decimal_places": 2},
    {"code": "AZN", "name": "Azerbaijan Manat", "is_active": True, "decimal_places": 2},
    {"code": "BAM", "name": "Convertible Mark", "is_active": True, "decimal_places": 2},
    {"code": "BBD", "name": "Barbados Dollar", "is_active": True, "decimal_places": 2},
    {"code": "BDT", "name": "Taka", "is_active": True, "decimal_places": 2},
    {"code": "BIF", "name": "Burundi Franc", "is_active": True, "decimal_places": 0},
    {"code": "BMD", "name": "Bermudian Dollar", "is_active": True, "decimal_places": 2},
    {"code": "BND", "name": "Brunei Dollar", "is_active": True, "decimal_places": 2},
    {"code": "BOB", "name": "Boliviano", "is_active": True, "decimal_places": 2},
    {"code": "BRL", "name": "Brazilian Real", "is_active": True, "decimal_places": 2},
    {"code": "BSD", "name": "Bahamian Dollar", "is_active": True, "decimal_places": 2},
    {"code": "BTN", "name": "Ngultrum", "is_active": True, "decimal_places": 2},
    {"code": "BWP", "name": "Pula", "is_active": True, "decimal_places": 2},
    {"code": "BYN", "name": "Belarusian Ruble", "is_active": True, "decimal_places": 2},
    {"code": "BZD", "name": "Belize Dollar", "is_active": True, "decimal_places": 2},
    {"code": "CAD", "name": "Canadian Dollar", "is_active": True, "decimal_places": 2},
    {"code": "CDF", "name": "Congolese Franc", "is_active": True, "decimal_places": 2},
    {"code": "CHF", "name": "Swiss Franc", "is_active": True, "decimal_places": 2},
    {"code": "CLP", "name": "Chilean Peso", "is_active": True, "decimal_places": 0},
    {"code": "CNY", "name": "Yuan Renminbi", "is_active": True, "decimal_places": 2},
    {"code": "COP", "name": "Colombian Peso", "is_active": True, "decimal_places": 2},
    {"code": "CRC", "name": "Costa Rican Colon", "is_active": True, "decimal_places": 2},
    {"code": "CUP", "name": "Cuban Peso", "is_active": True, "decimal_places": 2},
    {"code": "CVE", "name": "Cabo Verde Escudo", "is_active": True, "decimal_places": 2},
    {"code": "CZK", "name": "Czech Koruna", "is_active": True, "decimal_places": 2},
    {"code": "DJF", "name": "Djibouti Franc", "is_active": True, "decimal_places": 0},
    {"code": "DKK", "name": "Danish Krone", "is_active": True, "decimal_places": 2},
    {"code": "DOP", "name": "Dominican Peso", "is_active": True, "decimal_places": 2},
    {"code": "DZD", "name": "Algerian Dinar", "is_active": True, "decimal_places": 2},
    {"code": "EGP", "name": "Egyptian Pound", "is_active": True, "decimal_places": 2},
    {"code": "ERN", "name": "Nakfa", "is_active": True, "decimal_places": 2},
    {"code": "ETB", "name": "Ethiopian Birr", "is_active": True, "decimal_places": 2},
    {"code": "FJD", "name": "Fiji Dollar", "is_active": True, "decimal_places": 2},
    {"code": "FKP", "name": "Falkland Islands Pound", "is_active": True, "decimal_places": 2},
    {"code": "GEL", "name": "Lari", "is_active": True, "decimal_places": 2},
    {"code": "GHS", "name": "Ghana Cedi", "is_active": True, "decimal_places": 2},
    {"code": "GIP", "name": "Gibraltar Pound", "is_active": True, "decimal_places": 2},
    {"code": "GMD", "name": "Dalasi", "is_active": True, "decimal_places": 2},
    {"code": "GNF", "name": "Guinean Franc", "is_active": True, "decimal_places": 0},
    {"code": "GTQ", "name": "Quetzal", "is_active": True, "decimal_places": 2},
    {"code": "GYD", "name": "Guyana Dollar", "is_active": True, "decimal_places": 2},
    {"code": "HKD", "name": "Hong Kong Dollar", "is_active": True, "decimal_places": 2},
    {"code": "HNL", "name": "Lempira", "is_active": True, "decimal_places": 2},
    {"code": "HTG", "name": "Gourde", "is_active": True, "decimal_places": 2},
    {"code": "HUF", "name": "Forint", "is_active": True, "decimal_places": 2},
    {"code": "IDR", "name": "Rupiah", "is_active": True, "decimal_places": 2},
    {"code": "ILS", "name": "New Israeli Sheqel", "is_active": True, "decimal_places": 2},
    {"code": "INR", "name": "Indian Rupee", "is_active": True, "decimal_places": 2},
    {"code": "IRR", "name": "Iranian Rial", "is_active": True, "decimal_places": 2},
    {"code": "ISK", "name": "Iceland Krona", "is_active": True, "decimal_places": 0},
    {"code": "JMD", "name": "Jamaican Dollar", "is_active": True, "decimal_places": 2},
    {"code": "JPY", "name": "Yen", "is_active": True, "decimal_places": 0},
    {"code": "KES", "name": "Kenyan Shilling", "is_active": True, "decimal_places": 2},
    {"code": "KGS", "name": "Som", "is_active": True, "decimal_places": 2},
    {"code": "KHR", "name": "Riel", "is_active": True, "decimal_places": 2},
    {"code": "KMF", "name": "Comorian Franc", "is_active": True, "decimal_places": 0},
    {"code": "KPW", "name": "North Korean Won", "is_active": True, "decimal_places": 2},
    {"code": "KRW", "name": "Won", "is_active": True, "decimal_places": 0},
    {"code": "KYD", "name": "Cayman Islands Dollar", "is_active": True, "decimal_places": 2},
    {"code": "KZT", "name": "Tenge", "is_active": True, "decimal_places": 2},
    {"code": "LAK", "name": "Lao Kip", "is_active": True, "decimal_places": 2},
    {"code": "LBP", "name": "Lebanese Pound", "is_active": True, "decimal_places": 2},
    {"code": "LKR", "name": "Sri Lanka Rupee", "is_active": True, "decimal_places": 2},
    {"code": "LRD", "name": "Liberian Dollar", "is_active": True, "decimal_places": 2},
    {"code": "LSL", "name": "Loti", "is_active": True, "decimal_places": 2},
    {"code": "MAD", "name": "Moroccan Dirham", "is_active": True, "decimal_places": 2},
    {"code": "MDL", "name": "Moldovan Leu", "is_active": True, "decimal_places": 2},
    {"code": "MGA", "name": "Malagasy Ariary", "is_active": True, "decimal_places": 2},
    {"code": "MKD", "name": "Denar", "is_active": True, "decimal_places": 2},
    {"code": "MMK", "name": "Kyat", "is_active": True, "decimal_places": 2},
    {"code": "MNT", "name": "Tugrik", "is_active": True, "decimal_places": 2},
    {"code": "MOP", "name": "Pataca", "is_active": True, "decimal_places": 2},
    {"code": "MRU", "name": "Ouguiya", "is_active": True, "decimal_places": 2},
    {"code": "MUR", "name": "Mauritius Rupee", "is_active": True, "decimal_places": 2},
    {"code": "MVR", "name": "Rufiyaa", "is_active": True, "decimal_places": 2},
    {"code": "MWK", "name": "Malawi Kwacha", "is_active": True, "decimal_places": 2},
    {"code": "MXN", "name": "Mexican Peso", "is_active": True, "decimal_places": 2},
    {"code": "MYR", "name": "Malaysian Ringgit", "is_active": True, "decimal_places": 2},
    {"code": "MZN", "name": "Mozambique Metical", "is_active": True, "decimal_places": 2},
    {"code": "NAD", "name": "Namibia Dollar", "is_active": True, "decimal_places": 2},
    {"code": "NGN", "name": "Naira", "is_active": True, "decimal_places": 2},
    {"code": "NIO", "name": "Cordoba Oro", "is_active": True, "decimal_places": 2},
    {"code": "NOK", "name": "Norwegian Krone", "is_active": True, "decimal_places": 2},
    {"code": "NPR", "name": "Nepalese Rupee", "is_active": True, "decimal_places": 2},
    {"code": "NZD", "name": "New Zealand Dollar", "is_active": True, "decimal_places": 2},
    {"code": "PAB", "name": "Balboa", "is_active": True, "decimal_places": 2},
    {"code": "PEN", "name": "Sol", "is_active": True, "decimal_places": 2},
    {"code": "PGK", "name": "Kina", "is_active": True, "decimal_places": 2},
    {"code": "PHP", "name": "Philippine Peso", "is_active": True, "decimal_places": 2},
    {"code": "PKR", "name": "Pakistan Rupee", "is_active": True, "decimal_places": 2},
    {"code": "PYG", "name": "Guarani", "is_active": True, "decimal_places": 0},
    {"code": "QAR", "name": "Qatari Rial", "is_active": True, "decimal_places": 2},
    {"code": "RON", "name": "Romanian Leu", "is_active": True, "decimal_places": 2},
    {"code": "RSD", "name": "Serbian Dinar", "is_active": True, "decimal_places": 2},
    {"code": "RUB", "name": "Russian Ruble", "is_active": True, "decimal_places": 2},
    {"code": "RWF", "name": "Rwanda Franc", "is_active": True, "decimal_places": 0},
    {"code": "SAR", "name": "Saudi Riyal", "is_active": True, "decimal_places": 2},
    {"code": "SBD", "name": "Solomon Islands Dollar", "is_active": True, "decimal_places": 2},
    {"code": "SCR", "name": "Seychelles Rupee", "is_active": True, "decimal_places": 2},
    {"code": "SDG", "name": "Sudanese Pound", "is_active": True, "decimal_places": 2},
    {"code": "SEK", "name": "Swedish Krona", "is_active": True, "decimal_places": 2},
    {"code": "SGD", "name": "Singapore Dollar", "is_active": True, "decimal_places": 2},
    {"code": "SHP", "name": "Saint Helena Pound", "is_active": True, "decimal_places": 2},
    {"code": "SLE", "name": "Leone", "is_active": True, "decimal_places": 2},
    {"code": "SOS", "name": "Somali Shilling", "is_active": True, "decimal_places": 2},
    {"code": "SRD", "name": "Surinam Dollar", "is_active": True, "decimal_places": 2},
    {"code": "SSP", "name": "South Sudanese Pound", "is_active": True, "decimal_places": 2},
    {"code": "STN", "name": "Dobra", "is_active": True, "decimal_places": 2},
    {"code": "SVC", "name": "El Salvador Colon", "is_active": True, "decimal_places": 2},
    {"code": "SYP", "name": "Syrian Pound", "is_active": True, "decimal_places": 2},
    {"code": "SZL", "name": "Lilangeni", "is_active": True, "decimal_places": 2},
    {"code": "THB", "name": "Baht", "is_active": True, "decimal_places": 2},
    {"code": "TJS", "name": "Somoni", "is_active": True, "decimal_places": 2},
    {"code": "TMT", "name": "Turkmenistan New Manat", "is_active": True, "decimal_places": 2},
    {"code": "TOP", "name": "Pa’anga", "is_active": True, "decimal_places": 2},
    {"code": "TRY", "name": "Turkish Lira", "is_active": True, "decimal_places": 2},
    {"code": "TTD", "name": "Trinidad and Tobago Dollar", "is_active": True, "decimal_places": 2},
    {"code": "TWD", "name": "New Taiwan Dollar", "is_active": True, "decimal_places": 2},
    {"code": "TZS", "name": "Tanzanian Shilling", "is_active": True, "decimal_places": 2},
    {"code": "UGX", "name": "Uganda Shilling", "is_active": True, "decimal_places": 0},
    {"code": "UYU", "name": "Peso Uruguayo", "is_active": True, "decimal_places": 2},
    {"code": "UZS", "name": "Uzbekistan Sum", "is_active": True, "decimal_places": 2},
    {"code": "VED", "name": "Bolívar Soberano", "is_active": True, "decimal_places": 2},
    {"code": "VES", "name": "Bolívar Soberano", "is_active": True, "decimal_places": 2},
    {"code": "VND", "name": "Dong", "is_active": True, "decimal_places": 0},
    {"code": "VUV", "name": "Vatu", "is_active": True, "decimal_places": 0},
    {"code": "WST", "name": "Tala", "is_active": True, "decimal_places": 2},
    {"code": "XAF", "name": "CFA Franc BEAC", "is_active": True, "decimal_places": 0},
    {"code": "XCD", "name": "East Caribbean Dollar", "is_active": True, "decimal_places": 2},
    {"code": "XCG", "name": "Caribbean Guilder", "is_active": True, "decimal_places": 2},
    {"code": "XOF", "name": "CFA Franc BCEAO", "is_active": True, "decimal_places": 0},
    {"code": "XPF", "name": "CFP Franc", "is_active": True, "decimal_places": 0},
    {"code": "YER", "name": "Yemeni Rial", "is_active": True, "decimal_places": 2},
    {"code": "ZAR", "name": "Rand", "is_active": True, "decimal_places": 2},
    {"code": "ZMW", "name": "Zambian Kwacha", "is_active": True, "decimal_places": 2},
    {"code": "ZWG", "name": "Zimbabwe Gold", "is_active": True, "decimal_places": 2},
]


def upgrade() -> None:
    """Upgrade schema."""
    op.bulk_insert(currencies_table, CURRENCIES)

    # The seeded currencies take their names from the standard
    op.execute(
        "UPDATE currencies SET name = CASE code"
        " WHEN 'UAH' THEN 'Hryvnia'"
        " WHEN 'GBP' THEN 'Pound Sterling'"
        " WHEN 'PLN' THEN 'Zloty' END"
        " WHERE code IN ('UAH', 'GBP', 'PLN')"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute(
        "UPDATE currencies SET name = CASE code"
        " WHEN 'UAH' THEN 'Ukrainian Hryvnia'"
        " WHEN 'GBP' THEN 'British Pound'"
        " WHEN 'PLN' THEN 'Polish Zloty' END"
        " WHERE code IN ('UAH', 'GBP', 'PLN')"
    )

    # Only the currencies this revision added; accounts or transactions in them block
    # the downgrade instead of losing data
    op.execute(
        currencies_table.delete().where(
            currencies_table.c.code.in_([currency["code"] for currency in CURRENCIES])
        )
    )
