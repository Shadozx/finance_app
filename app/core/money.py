from decimal import Decimal

from sqlalchemy import Numeric

# How many digits an amount column keeps after the decimal point. A currency may use
# fewer (its own decimal_places), never more.
AMOUNT_SCALE = 2

# Total digits of an amount column: 13 before the decimal point plus AMOUNT_SCALE after it
AMOUNT_PRECISION = 15

# The single column type for every stored amount
AMOUNT_TYPE = Numeric(AMOUNT_PRECISION, AMOUNT_SCALE)

# The smallest step of a stored amount
AMOUNT_STEP = Decimal(1).scaleb(-AMOUNT_SCALE)

# The largest amount an amount column can hold
MAX_AMOUNT = Decimal(10) ** (AMOUNT_PRECISION - AMOUNT_SCALE) - AMOUNT_STEP
