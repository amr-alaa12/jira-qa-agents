"""Cryptography helpers: token encryption at rest and our own login JWTs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

import jwt
from cryptography.fernet import Fernet, InvalidToken

from backend.settings import ConfigurationError


class TokenCipher(Protocol):
    def encrypt(self, plain: str) -> str: ...

    def decrypt(self, cipher_text: str) -> str: ...


class FernetTokenCipher:
    """Symmetric encryption of Atlassian tokens with a key from ``.env``."""

    def __init__(self, key: str) -> None:
        if not key:
            raise ConfigurationError(
                "TOKEN_ENCRYPTION_KEY is not set. Generate one with: "
                'python -c "from cryptography.fernet import Fernet; '
                'print(Fernet.generate_key().decode())"'
            )
        try:
            self._fernet = Fernet(key.strip().encode())
        except ValueError as exc:
            raise ConfigurationError(
                "TOKEN_ENCRYPTION_KEY is not a valid key (it must be the 44-character "
                "value printed by Fernet.generate_key(), ending in '=')."
            ) from exc

    def encrypt(self, plain: str) -> str:
        return self._fernet.encrypt(plain.encode()).decode()

    def decrypt(self, cipher_text: str) -> str:
        try:
            return self._fernet.decrypt(cipher_text.encode()).decode()
        except InvalidToken as exc:
            raise RuntimeError("Stored token cannot be decrypted.") from exc


class InvalidTokenError(Exception):
    """Raised when a JWT is missing, expired, forged or of the wrong type."""


class JwtCodec:
    """Issues and verifies short-lived HS256 JWTs (login tokens, OAuth state)."""

    def __init__(self, secret: str, algorithm: str = "HS256") -> None:
        if not secret:
            raise ConfigurationError("JWT_SECRET is not set.")
        self._secret = secret
        self._algorithm = algorithm

    def encode(self, claims: dict[str, Any], token_type: str, ttl: timedelta) -> str:
        now = datetime.now(timezone.utc)
        payload = {**claims, "typ": token_type, "iat": now, "exp": now + ttl}
        return jwt.encode(payload, self._secret, algorithm=self._algorithm)

    def decode(self, token: str, token_type: str) -> dict[str, Any]:
        try:
            payload = jwt.decode(token, self._secret, algorithms=[self._algorithm])
        except jwt.PyJWTError as exc:
            raise InvalidTokenError(str(exc)) from exc
        if payload.get("typ") != token_type:
            raise InvalidTokenError("Wrong token type.")
        return payload
