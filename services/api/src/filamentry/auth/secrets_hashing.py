"""Hashing of the password, and of the random secrets the app hands out."""

import hashlib
import hmac

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from filamentry.auth.passwords import normalised_password

# Argon2id with the library's current parameters; older hashes are upgraded at sign-in.
password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return password_hasher.hash(normalised_password(password))


def password_matches(password_hash: str, password: str) -> bool:
    try:
        return password_hasher.verify(password_hash, normalised_password(password))
    except VerificationError, InvalidHashError:
        return False


def needs_rehash(password_hash: str) -> bool:
    return password_hasher.check_needs_rehash(password_hash)


def hash_secret(secret: str) -> str:
    """For random tokens and codes, which need no slow password hash."""
    return hashlib.sha256(secret.encode()).hexdigest()


def csrf_token_for(session_token: str) -> str:
    """Derived from the session token: bound to the session without being stored."""
    return hmac.new(session_token.encode(), b"filamentry-csrf", hashlib.sha256).hexdigest()


def same_text(first: str, second: str) -> bool:
    """Constant-time comparison. Bytes, because header values need not be ASCII."""
    return hmac.compare_digest(first.encode(), second.encode())
