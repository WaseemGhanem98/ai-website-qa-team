"""The broker's private files: a raw key is used byte for byte; a credential must be a clean token.

The IPC key is 32 random bytes, so any byte, newline included, is valid. The provider credential
is text sent in an Authorization header. A trailing newline from an editor would otherwise become
part of the header and fail at the provider with a confusing error.
"""

import os
import sys

import pytest

from src.harnesses.broker_transport import (
    BROKER_EXCHANGE_SECONDS,
    PROVIDER_REQUEST_SECONDS,
    SUPERVISOR_EXCHANGE_SECONDS,
)
from src.harnesses.credential_broker import _read_credential, _read_private

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="POSIX file modes")


def private(tmp_path, name: str, content: bytes):
    path = tmp_path / name
    path.write_bytes(content)
    os.chmod(path, 0o600)
    return path


def test_a_raw_key_is_used_byte_for_byte_even_if_it_ends_in_a_newline_byte(tmp_path):
    key = bytes(range(31)) + b"\n"
    assert _read_private(private(tmp_path, "key", key)) == key


def test_a_clean_credential_is_read_as_text(tmp_path):
    token = b"qa-synthetic-broker-cart-provider-marker"
    assert _read_credential(private(tmp_path, "credential", token)) == token.decode()


@pytest.mark.parametrize(
    "content",
    [
        b"qa-synthetic-credential\n",
        b"qa-synthetic-credential\r\n",
        b" qa-synthetic-credential",
        b"qa-synthetic credential",
        b"qa-synthetic-credential\x00",
        "qa-synthetic-credential-é".encode(),
    ],
)
def test_a_credential_with_whitespace_or_non_printable_bytes_is_refused(tmp_path, content):
    with pytest.raises(ValueError, match="^broker_credential_not_a_token$") as caught:
        _read_credential(private(tmp_path, "credential", content))
    assert "qa-synthetic" not in str(caught.value)  # never echo the file


def test_the_broker_gives_up_before_the_supervisor_does():
    # If the broker answered just as the supervisor gave up, a charged call would be left as an
    # uncertain hold. The supervisor stays within the 15 s approved per-request ceiling.
    assert PROVIDER_REQUEST_SECONDS < BROKER_EXCHANGE_SECONDS
    assert SUPERVISOR_EXCHANGE_SECONDS - BROKER_EXCHANGE_SECONDS >= 3
    assert SUPERVISOR_EXCHANGE_SECONDS <= 15
