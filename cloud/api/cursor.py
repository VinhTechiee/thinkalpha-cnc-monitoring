"""Signed expiring positions scoped to one authenticated caller and query."""

import base64
import binascii
import hashlib
import hmac
import json
import re


ENCODED = re.compile(r"[A-Za-z0-9_-]+")


def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def decode(value):
    if not ENCODED.fullmatch(value):
        raise ValueError("Invalid base64")
    decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
    if encode(decoded) != value:
        raise ValueError("Invalid base64")
    return decoded


class Cursors:
    def __init__(self, secret):
        if len(secret) < 32:
            raise ValueError("Invalid cursor signing key")
        self.secret = secret

    def scope(self, query):
        return hmac.digest(self.secret, json.dumps(query, separators=(",", ":")).encode(), hashlib.sha256)

    def issue(self, query, position, now):
        body = json.dumps([1, now + 900, position], separators=(",", ":")).encode()
        tag = hmac.digest(self.scope(query), body, hashlib.sha256)
        return f"{encode(body)}.{encode(tag)}"

    def read(self, token, query, now):
        if not isinstance(token, str) or len(token) > 512:
            raise ValueError("Invalid cursor")
        try:
            body, tag = map(decode, token.split("."))
            signature = hmac.digest(self.scope(query), body, hashlib.sha256)
            if not hmac.compare_digest(signature, tag):
                raise ValueError("Invalid cursor")
            version, expiration, position = json.loads(body)
            if version != 1 or type(expiration) is not int or not now < expiration or not isinstance(position, list):
                raise ValueError("Invalid cursor")
            return position
        except (ValueError, TypeError, UnicodeError, binascii.Error):
            raise ValueError("Invalid cursor") from None
