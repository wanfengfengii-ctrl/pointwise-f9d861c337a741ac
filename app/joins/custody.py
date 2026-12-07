"""Acceptance-side custody state: formal stops, order status and join gating.

The intake learns controlled orders through verified custody originals and
through join submissions.  A formal stop is recorded per (order_id,
request_id) and replays its frozen response.  The published cutoff lives in
:mod:`app.custody.policy`; both cutoff branches are implemented so the
studio can fix either caliber and the shipped scenario checker adapts via
``GET /join-custody``.
"""

import json
from uuid import uuid4

from app.custody.original import (
    BENCH_ORIGINAL,
    STOP_ORIGINAL,
    CustodyInputError,
    CustodyOriginalError,
    canonical_json,
    mint_original,
    nonempty_text,
    require_object,
    verify_original,
)
from app.custody import policy
from app.spec.references import SIDES


class CustodyConflict(ValueError):
    """A custody request conflicts with verified order state (HTTP 409)."""


class UnknownCustodyOrder(LookupError):
    """The order identifier is not known to the intake custody archive (404)."""


class CustodyPending(Exception):
    """The order is controlled but not yet verifiable to a terminal/join state (202)."""

    def __init__(self, body: dict):
        self.body = body
        super().__init__(canonical_json(body))


def install_intake_custody(database) -> None:
    database.initialize(
        'CREATE TABLE IF NOT EXISTS custody_orders ('
        'order_id TEXT PRIMARY KEY, state TEXT NOT NULL, join_id TEXT, '
        'missing TEXT NOT NULL, evidence TEXT NOT NULL)',
        'CREATE TABLE IF NOT EXISTS custody_stops ('
        'order_id TEXT NOT NULL, request_id TEXT NOT NULL, params TEXT NOT NULL, '
        'response TEXT NOT NULL, PRIMARY KEY (order_id, request_id))',
    )


def _loads(value: str, default):
    return json.loads(value) if value else default


def _merge_evidence(existing: list, additions: list) -> list:
    merged = list(existing)
    seen = {canonical_json(item) for item in merged}
    for item in additions:
        key = canonical_json(item)
        if key not in seen:
            seen.add(key)
            merged.append(item)
    return merged


def _upsert_order(connection, order_id: str, *, state: str, join_id: str | None,
                 missing: list[str], evidence: list) -> None:
    row = connection.execute(
        'SELECT evidence FROM custody_orders WHERE order_id = ?', (order_id,),
    ).fetchone()
    if row is None:
        connection.execute(
            'INSERT INTO custody_orders (order_id, state, join_id, missing, evidence) '
            'VALUES (?, ?, ?, ?, ?)',
            (order_id, state, join_id, json.dumps(missing), json.dumps(evidence)),
        )
    else:
        merged = _merge_evidence(_loads(row[0], []), evidence)
        connection.execute(
            'UPDATE custody_orders SET state = ?, join_id = ?, missing = ?, evidence = ? '
            'WHERE order_id = ?',
            (state, join_id, json.dumps(missing), json.dumps(merged), order_id),
        )


def _verify_stop_evidence(claim_key: str, order_id: str, evidence: list) -> list[dict]:
    verified = []
    for original in evidence:
        if not isinstance(original, dict):
            raise CustodyInputError('Each evidence item must be a complete original object')
        claims = verify_original(claim_key, original)
        if claims.get('order_id') != order_id:
            raise CustodyConflict('A custody original in the stop evidence belongs to another order')
        fmt = claims.get('format')
        if fmt == BENCH_ORIGINAL:
            if (claims.get('issuer') != 'bench'
                    or claims.get('action') not in ('protect', 'reject')
                    or claims.get('side') not in SIDES):
                raise CustodyConflict('Stop evidence must be a protection or rejection original')
            receipt = claims.get('receipt')
            if (not isinstance(receipt, dict)
                    or receipt.get('receipt_id') != claims.get('receipt_id')
                    or receipt.get('order_id') != order_id
                    or receipt.get('side') != claims.get('side')):
                raise CustodyOriginalError('A stop evidence original does not bind to its first receipt')
        elif fmt == STOP_ORIGINAL:
            if (claims.get('issuer') != 'joins' or claims.get('action') != 'stop'
                    or claims.get('state') != 'stopped'):
                raise CustodyConflict('A carried stop original is not a formal stopped order')
        else:
            raise CustodyOriginalError('The stop evidence contains an unknown original format')
        verified.append(original)
    return verified


def _evidence_has_reject(evidence_originals: list[dict], claim_key: str, order_id: str) -> bool:
    for original in evidence_originals:
        try:
            claims = verify_original(claim_key, original)
        except CustodyOriginalError:
            continue
        if (claims.get('format') == BENCH_ORIGINAL and claims.get('order_id') == order_id
                and claims.get('action') == 'reject'):
            return True
    return False


def _protection_sides(evidence_originals: list[dict], claim_key: str, order_id: str) -> set[str]:
    protected_sides = set()
    for original in evidence_originals:
        try:
            claims = verify_original(claim_key, original)
        except CustodyOriginalError:
            continue
        if (claims.get('format') == BENCH_ORIGINAL and claims.get('order_id') == order_id
                and claims.get('action') == 'protect' and claims.get('side') in SIDES):
            protected_sides.add(claims['side'])
    return protected_sides


def stop_order(database, claim_key: str, order_id: str, body: object) -> dict:
    require_object(body, ('request_id',), optional=('evidence',))
    request_id = nonempty_text(body, 'request_id')
    evidence = body.get('evidence', [])
    if not isinstance(evidence, list):
        raise CustodyInputError('evidence must be an array of custody originals')
    params = canonical_json({'evidence': evidence})

    with database.write() as connection:
        replay = connection.execute(
            'SELECT params, response FROM custody_stops WHERE order_id = ? AND request_id = ?',
            (order_id, request_id),
        ).fetchone()
        if replay is not None:
            if replay[0] != params:
                raise CustodyConflict(
                    'This stop request id was already used for the order with different parameters')
            return json.loads(replay[1])

        joined = connection.execute('SELECT join_id FROM joins WHERE order_id = ?', (order_id,)).fetchone()
        if joined is not None:
            raise CustodyConflict('The order has already been signed; a stop can no longer be authorized')
        prior_stop = connection.execute(
            'SELECT 1 FROM custody_stops WHERE order_id = ? LIMIT 1', (order_id,),
        ).fetchone()
        if prior_stop is not None:
            raise CustodyConflict('The order already has a formal stop under another request id')

        known = connection.execute(
            'SELECT 1 FROM custody_orders WHERE order_id = ?', (order_id,),
        ).fetchone()
        verified = _verify_stop_evidence(claim_key, order_id, evidence)
        controlled = bool(verified) or known is not None
        if not controlled:
            raise UnknownCustodyOrder('No controlled custody order is known for this identifier')

        reject_settles = _evidence_has_reject(verified, claim_key, order_id)

        pending_body = None
        refuse = None
        if policy.COMMIT_AT == 'both_protected' and not reject_settles:
            protection_sides = _protection_sides(verified, claim_key, order_id)
            if protection_sides == set(SIDES):
                _upsert_order(connection, order_id, state='protected', join_id=None,
                              missing=[], evidence=verified)
                refuse = CustodyConflict(
                    'Both benches have effective protection; the both_protected cutoff has passed and the stop is refused')
            else:
                missing = [f'protection.{side}' for side in SIDES if side not in protection_sides]
                _upsert_order(connection, order_id, state='pending', join_id=None,
                              missing=missing, evidence=verified)
                pending_body = {
                    'order_id': order_id, 'state': 'pending', 'join_id': None,
                    'missing': missing, 'evidence': verified,
                }
        else:
            stop_original = mint_original(
                claim_key,
                format=STOP_ORIGINAL,
                issuer='joins',
                action='stop',
                order_id=order_id,
                request_id=request_id,
                stop_id=uuid4().hex,
                state='stopped',
                commit_at=policy.COMMIT_AT,
                evidence=verified,
            )
            response = {'order_id': order_id, 'state': 'stopped', 'original': stop_original}
            connection.execute(
                'INSERT INTO custody_stops (order_id, request_id, params, response) VALUES (?, ?, ?, ?)',
                (order_id, request_id, params, json.dumps(response)),
            )
            _upsert_order(connection, order_id, state='stopped', join_id=None,
                          missing=[], evidence=verified)
            return response

    if refuse is not None:
        raise refuse
    raise CustodyPending(pending_body)


def get_order_status(database, order_id: str) -> dict:
    with database.read() as connection:
        row = connection.execute(
            'SELECT state, join_id, missing, evidence FROM custody_orders WHERE order_id = ?',
            (order_id,),
        ).fetchone()
    if row is None:
        raise UnknownCustodyOrder('No custody status is archived for this order')
    return {
        'order_id': order_id,
        'state': row[0],
        'join_id': row[1],
        'missing': _loads(row[2], []),
        'evidence': _loads(row[3], []),
    }


def index_protections(submitted: object) -> dict[str, dict] | None:
    """Index a protections array by sealed-side label carried at top level."""
    if submitted is None:
        return None
    if not isinstance(submitted, list) or len(submitted) != 2:
        raise CustodyConflict('Exactly two protection originals (left and right) are required')
    indexed: dict[str, dict] = {}
    for original in submitted:
        if not isinstance(original, dict):
            raise CustodyConflict('Each protection must be a complete original object')
        side = original.get('side')
        if side not in SIDES or side in indexed:
            raise CustodyConflict('The protection originals must cover left and right once each')
        if not isinstance(original.get('receipt_id'), str) or not original['receipt_id'].strip():
            raise CustodyConflict('A protection original must reference its first receipt')
    return {original['side']: original for original in submitted}


def evaluate_custody_join(database, claim_key: str, order_id: str, pair,
                          protections: dict[str, dict] | None, custody_archive) -> dict[str, dict]:
    """Verify custody gating for a new join and return side-keyed protection originals.

    Raises CustodyPending (HTTP 202) when verified protections are incomplete and
    CustodyConflict (HTTP 409) on terminal facts or credential mismatch.
    """
    with database.read() as connection:
        stop_row = connection.execute(
            'SELECT 1 FROM custody_stops WHERE order_id = ? LIMIT 1', (order_id,),
        ).fetchone()
        state_row = connection.execute(
            'SELECT state FROM custody_orders WHERE order_id = ?', (order_id,),
        ).fetchone()
    if stop_row is not None or (state_row is not None and state_row[0] == 'stopped'):
        raise CustodyConflict('A verified formal stop blocks this custody order from signing')

    views: dict[str, dict] = {}
    for side in SIDES:
        receipt = getattr(pair, side)
        view = custody_archive(side, receipt.receipt_id)
        if not isinstance(view, dict) or not isinstance(view.get('actions'), dict):
            raise CustodyConflict(f'The {side} bench custody archive could not supply its originals')
        views[side] = view
        actions = view['actions']
        if 'reject' in actions or 'release' in actions:
            raise CustodyConflict(
                f'The {side} bench has a verified rejection or paper release; the order can never be signed')

    verified: dict[str, dict] = {}
    missing: list[str] = []
    for side in SIDES:
        original = protections.get(side) if protections else None
        if original is None:
            missing.append(f'protections.{side}')
            continue
        claims = verify_original(claim_key, original)
        if (claims.get('format') != BENCH_ORIGINAL or claims.get('issuer') != 'bench'
                or claims.get('action') != 'protect' or claims.get('side') != side
                or claims.get('order_id') != order_id
                or claims.get('receipt_id') != getattr(pair, side).receipt_id):
            raise CustodyConflict(
                f'The {side} protection original does not match the order and its real first receipt')
        stored = views[side]['actions'].get('protect')
        if not isinstance(stored, dict) or canonical_json(stored) != canonical_json(original):
            raise CustodyConflict(
                f'The {side} protection original differs from the bench custody archive')
        verified[side] = original

    pending_body = None
    with database.write() as connection:
        existing = connection.execute(
            'SELECT evidence FROM custody_orders WHERE order_id = ?', (order_id,),
        ).fetchone()
        prior_evidence = _loads(existing[0], []) if existing else []
        evidence = _merge_evidence(prior_evidence, list(verified.values()))
        if missing:
            _upsert_order(connection, order_id, state='pending', join_id=None,
                          missing=missing, evidence=list(verified.values()))
            pending_body = {
                'order_id': order_id, 'state': 'pending', 'join_id': None,
                'missing': missing,
                'evidence': _merge_evidence(prior_evidence, list(verified.values())),
            }
        else:
            ordered = [verified[side] for side in SIDES]
            _upsert_order(connection, order_id, state='protected', join_id=None,
                          missing=[], evidence=ordered)
    if pending_body is not None:
        raise CustodyPending(pending_body)
    return {side: verified[side] for side in SIDES}
