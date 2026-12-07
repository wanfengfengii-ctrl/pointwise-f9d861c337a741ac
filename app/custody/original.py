"""Signed custody originals shared by the four workshop ends.

Originals are issued by a studio role (a bench or the join intake) and may be
saved, carried and re-sent by callers.  Every service and its own persistent
archive is trusted; caller-supplied material is verified here with the same
shared claim key used for sealed claims.  The internal JSON shape is an
implementation detail, but the seal binds every claim field.
"""

import hashlib
import hmac
import json

BENCH_ORIGINAL = 'foldout.bench-custody-original.v1'
STOP_ORIGINAL = 'foldout.intake-stop-original.v1'


class CustodyInputError(ValueError):
    """A custody request field has the wrong type or shape (HTTP 422)."""


class CustodyOriginalError(ValueError):
    """A carried original fails seal or binding verification (HTTP 409)."""


def canonical_json(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def canonical_bytes(value: object) -> bytes:
    return canonical_json(value).encode('utf-8')


def _key_bytes(claim_key: str | bytes) -> bytes:
    return claim_key.encode('utf-8') if isinstance(claim_key, str) else bytes(claim_key)


def seal_original(claim_key: str | bytes, claims: dict) -> str:
    return hmac.new(_key_bytes(claim_key), canonical_bytes(claims), hashlib.sha256).hexdigest()


def mint_original(claim_key: str | bytes, **claims: object) -> dict:
    original = dict(claims)
    original['seal'] = seal_original(claim_key, claims)
    return original


def verify_original(claim_key: str | bytes, original: object, *, expected_format: str | None = None) -> dict:
    """Return the sealed claims, or raise CustodyOriginalError."""
    if not isinstance(original, dict):
        raise CustodyOriginalError('A custody original must be a JSON object')
    seal = original.get('seal')
    if not isinstance(seal, str) or not seal:
        raise CustodyOriginalError('The custody original is missing its seal')
    claims = {key: value for key, value in original.items() if key != 'seal'}
    expected = seal_original(claim_key, claims)
    if not hmac.compare_digest(seal, expected):
        raise CustodyOriginalError('The custody original seal does not match its issuer')
    if expected_format is not None and claims.get('format') != expected_format:
        raise CustodyOriginalError('The custody original has an unexpected format')
    return claims


def require_object(body: object, required: tuple[str, ...], optional: tuple[str, ...] = ()) -> dict:
    if not isinstance(body, dict):
        raise CustodyInputError('A JSON object body is required')
    keys = set(body)
    if not set(required) <= keys or not keys <= (set(required) | set(optional)):
        raise CustodyInputError('Expected fields: ' + ', '.join(required))
    return body


def nonempty_text(body: dict, field: str) -> str:
    value = body.get(field)
    if not isinstance(value, str) or not value.strip():
        raise CustodyInputError(f'{field} must be a nonempty string')
    return value
