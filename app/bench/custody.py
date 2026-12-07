"""Bench-side custody actions: protect, reject and release.

Each bench keeps its own persistent custody archive next to its first
receipts.  A request id identifies one disposition within one order at this
bench; the same id with the same parameters replays the frozen result after a
restart.  A receipt accepts exactly one first disposition (``protect`` or
``reject``); ``release`` is a later return of an already protected paper against
a carried counterpart rejection or a formal intake stop original.
"""

import json
import sqlite3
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
from app.spec.references import SIDES

ACTIONS = ('protect', 'reject', 'release')
FIRST_ACTIONS = ('protect', 'reject')


class CustodyActionConflict(ValueError):
    """A custody action conflicts with the bench's archived state (HTTP 409)."""


class UnknownCustodyReceipt(LookupError):
    """The referenced production first receipt is not archived at this bench (404)."""


def install_bench_custody(database) -> None:
    database.initialize(
        'CREATE TABLE IF NOT EXISTS custody_actions ('
        'id INTEGER PRIMARY KEY AUTOINCREMENT, '
        'receipt_id TEXT NOT NULL, order_id TEXT NOT NULL, side TEXT NOT NULL, '
        'request_id TEXT NOT NULL, action TEXT NOT NULL, '
        'params TEXT NOT NULL, original TEXT NOT NULL, response TEXT NOT NULL, '
        'UNIQUE (receipt_id, request_id))',
        'CREATE UNIQUE INDEX IF NOT EXISTS custody_one_first_action '
        "ON custody_actions(receipt_id) WHERE action IN ('protect', 'reject')",
    )


def _receipt_snapshot(connection, receipt_id: str) -> dict | None:
    row = connection.execute(
        'SELECT snapshot FROM receipts WHERE receipt_id = ?', (receipt_id,),
    ).fetchone()
    return json.loads(row[0]) if row else None


def _verify_release_basis(claim_key: str, evidence: object, order_id: str, side: str) -> dict:
    if not isinstance(evidence, dict):
        raise CustodyInputError('release requires a complete evidence original object')
    claims = verify_original(claim_key, evidence)
    if claims.get('order_id') != order_id:
        raise CustodyActionConflict('The evidence original belongs to a different order')
    fmt = claims.get('format')
    if fmt == BENCH_ORIGINAL:
        if claims.get('issuer') != 'bench' or claims.get('action') != 'reject':
            raise CustodyActionConflict(
                'A release needs a counterpart rejection original or a formal stop original')
        issuer_side = claims.get('side')
        if issuer_side not in SIDES or issuer_side == side:
            raise CustodyActionConflict('The rejection original must come from the other bench')
        receipt = claims.get('receipt')
        if (not isinstance(receipt, dict)
                or receipt.get('receipt_id') != claims.get('receipt_id')
                or receipt.get('order_id') != order_id
                or receipt.get('side') != issuer_side):
            raise CustodyOriginalError('The rejection original does not bind to the real first receipt')
        return claims
    if fmt == STOP_ORIGINAL:
        if (claims.get('issuer') != 'joins' or claims.get('action') != 'stop'
                or claims.get('state') != 'stopped'):
            raise CustodyActionConflict('The carried stop original is not a formal stopped order')
        return claims
    raise CustodyOriginalError('The evidence original has an unknown issuer format')


def apply_custody_action(database, side: str, claim_key: str, body: object) -> dict:
    require_object(body, ('receipt_id', 'request_id', 'action'), optional=('evidence',))
    receipt_id = nonempty_text(body, 'receipt_id')
    request_id = nonempty_text(body, 'request_id')
    action = body['action']
    if not isinstance(action, str) or action not in ACTIONS:
        raise CustodyInputError('action must be one of protect, reject or release')
    if action == 'release':
        if 'evidence' not in body:
            raise CustodyActionConflict('A release must carry the authorizing rejection or stop original')
        evidence = body['evidence']
    else:
        if 'evidence' in body:
            raise CustodyInputError('evidence is accepted only for release')
        evidence = None
    params = canonical_json({'action': action, 'evidence': evidence})

    with database.write() as connection:
        receipt = _receipt_snapshot(connection, receipt_id)
        if receipt is None:
            raise UnknownCustodyReceipt('The production first receipt does not exist at this bench')
        if receipt.get('side') != side:
            raise CustodyActionConflict('The receipt belongs to the other bench')
        if not receipt.get('custody'):
            raise CustodyActionConflict('The receipt belongs to an ordinary (non-custody) order')
        order_id = receipt['order_id']

        replay = connection.execute(
            'SELECT params, response FROM custody_actions WHERE receipt_id = ? AND request_id = ?',
            (receipt_id, request_id),
        ).fetchone()
        if replay is not None:
            if replay[0] != params:
                raise CustodyActionConflict(
                    'This request id was already used for the same order and bench with different parameters')
            return json.loads(replay[1])

        first_rows = connection.execute(
            "SELECT action FROM custody_actions WHERE receipt_id = ? AND action IN ('protect', 'reject') "
            'ORDER BY id',
            (receipt_id,),
        ).fetchall()
        has_first = bool(first_rows)
        if action in FIRST_ACTIONS and has_first:
            raise CustodyActionConflict(
                'This bench has already recognized its one first custody disposition for the receipt')
        if action == 'release':
            protected = connection.execute(
                "SELECT 1 FROM custody_actions WHERE receipt_id = ? AND action = 'protect' LIMIT 1",
                (receipt_id,),
            ).fetchone()
            if protected is None:
                raise CustodyActionConflict('No protected paper is archived for this receipt to release')
            _verify_release_basis(claim_key, evidence, order_id, side)

        original = mint_original(
            claim_key,
            format=BENCH_ORIGINAL,
            issuer='bench',
            side=side,
            order_id=order_id,
            receipt_id=receipt_id,
            action=action,
            request_id=request_id,
            record_id=uuid4().hex,
            receipt=receipt,
            basis=evidence,
        )
        response = {
            'order_id': order_id,
            'receipt_id': receipt_id,
            'side': side,
            'action': action,
            'original': original,
        }
        try:
            connection.execute(
                'INSERT INTO custody_actions '
                '(receipt_id, order_id, side, request_id, action, params, original, response) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (receipt_id, order_id, side, request_id, action, params,
                 json.dumps(original), json.dumps(response)),
            )
        except sqlite3.IntegrityError:
            duplicate = connection.execute(
                'SELECT params, response FROM custody_actions WHERE receipt_id = ? AND request_id = ?',
                (receipt_id, request_id),
            ).fetchone()
            if duplicate is not None and duplicate[0] == params:
                return json.loads(duplicate[1])
            raise CustodyActionConflict('The custody disposition is already recorded for this receipt') from None
    return response


def custody_view(database, side: str, receipt_id: str) -> dict:
    with database.read() as connection:
        receipt = _receipt_snapshot(connection, receipt_id)
        if receipt is None:
            raise UnknownCustodyReceipt('The production first receipt does not exist at this bench')
        rows = connection.execute(
            'SELECT action, original FROM custody_actions WHERE receipt_id = ? ORDER BY id',
            (receipt_id,),
        ).fetchall()
    actions: dict[str, dict] = {}
    for action, original_json in rows:
        actions.setdefault(action, json.loads(original_json))
    return {
        'receipt_id': receipt_id,
        'order_id': receipt['order_id'],
        'side': side,
        'actions': actions,
    }
