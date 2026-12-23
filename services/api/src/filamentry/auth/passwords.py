"""What counts as the same password, and how long it is.

The browser normalises and counts in the same way (docs/design/D9.md, "Password").
"""

import unicodedata

# Far above any password in another form of writing, so that normalising stays cheap. A setup code
# has no other limit than this one.
RAW_MAX_LENGTH = 2000


class PasswordTooLongError(ValueError):
    """Never holds what was typed."""


def normalised_password(raw: str) -> str:
    """The form that is counted, hashed and compared: Unicode NFC.

    "é" can be one codepoint or an "e" with an accent after it, depending on the device. Doing this
    twice changes nothing.
    """
    if len(raw) > RAW_MAX_LENGTH:
        raise PasswordTooLongError("The password is too long.")

    return unicodedata.normalize("NFC", raw)
