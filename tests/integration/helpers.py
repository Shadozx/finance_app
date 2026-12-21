from app.schemas.validators import MAX_RECORD_ID

# The id of a record that does not exist. Sequences are not rolled back with a test, so a
# small number such as 999 is reached during a run and can belong to a record the test has
# just created. The int4 maximum is never reached and still fits every id column.
UNKNOWN_ID = MAX_RECORD_ID
