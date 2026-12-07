import base64
import json
import string
from datetime import date

import pytest

from app.schemas.pagination import decode_cursor, encode_cursor
from app.schemas.transaction import CURSOR_VERSION, TransactionCursor

CURSOR_DATE = date(2026, 8, 20)
CURSOR_ID = 42
FINGERPRINT = "0123456789abcdef"
CHARS_OUTSIDE_ALPHABET = "****"
URL_SAFE_ALPHABET = set(string.ascii_letters + string.digits + "-_")
# Ids of one, two and three digits: the payloads cover every remainder of the length divided by 3
IDS_OF_EVERY_PADDING_LENGTH = [1, 12, 123]


def make_payload(**overrides) -> TransactionCursor:
    values = {"v": CURSOR_VERSION, "d": CURSOR_DATE, "i": CURSOR_ID, "f": FINGERPRINT, **overrides}
    return TransactionCursor(**values)


class TestEncodeCursor:
    @pytest.mark.parametrize("cursor_id", IDS_OF_EVERY_PADDING_LENGTH)
    def test_encode_cursor_uses_url_safe_alphabet_without_padding(self, cursor_id: int):
        cursor = encode_cursor(make_payload(i=cursor_id))

        assert "=" not in cursor
        assert set(cursor) <= URL_SAFE_ALPHABET

    @pytest.mark.parametrize("cursor_id", IDS_OF_EVERY_PADDING_LENGTH)
    def test_encode_cursor_round_trips_every_padding_length(self, cursor_id: int):
        payload = make_payload(i=cursor_id)

        assert decode_cursor(encode_cursor(payload), TransactionCursor) == payload


class TestDecodeCursor:
    @pytest.mark.parametrize(
        "cursor",
        [
            pytest.param(
                encode_cursor(make_payload())[:10]
                + CHARS_OUTSIDE_ALPHABET
                + encode_cursor(make_payload())[10:],
                id="char_outside_alphabet",
            ),
            pytest.param("A" * 5, id="length_remainder_one"),
            pytest.param("є" * 8, id="non_ascii"),
            pytest.param("", id="empty"),
            pytest.param(base64.urlsafe_b64encode(b"not json").decode(), id="not_json"),
        ],
    )
    def test_decode_cursor_malformed_raises_value_error(self, cursor: str):
        with pytest.raises(ValueError):
            decode_cursor(cursor, TransactionCursor)

    def test_decode_cursor_accepts_date_written_as_string(self):
        payload = {
            "v": CURSOR_VERSION,
            "d": CURSOR_DATE.isoformat(),
            "i": CURSOR_ID,
            "f": FINGERPRINT,
        }
        cursor = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()

        assert decode_cursor(cursor, TransactionCursor) == make_payload()
