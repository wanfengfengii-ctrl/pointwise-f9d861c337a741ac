from dataclasses import asdict, dataclass
import json
from uuid import uuid4

from .custody import evaluate_custody_join, index_protections
from .evidence import JoinEvidenceConflict, index_submission, verify_pair
from .measure import measure_join


@dataclass(frozen=True)
class FinalJoin:
    join_id: str
    order_id: str
    map_id: str
    width: int
    measurement: dict
    style: dict
    receipts: dict[str, dict]
    protections: dict[str, dict] | None = None


def install_joins(database) -> None:
    database.initialize(
        'CREATE TABLE IF NOT EXISTS joins ('
        'join_id TEXT PRIMARY KEY, order_id TEXT NOT NULL UNIQUE, snapshot TEXT NOT NULL)',
    )


def _for_order(connection, order_id: str) -> FinalJoin | None:
    row = connection.execute('SELECT snapshot FROM joins WHERE order_id = ?', (order_id,)).fetchone()
    return FinalJoin(**json.loads(row[0])) if row else None


def _replay(existing: FinalJoin, indexed: dict[str, dict], protections: dict[str, dict] | None) -> FinalJoin:
    if json.dumps(existing.receipts, sort_keys=True) != json.dumps(indexed, sort_keys=True):
        raise JoinEvidenceConflict('The order has been joined with different evidence')
    if existing.protections is None:
        if protections is not None:
            raise JoinEvidenceConflict('The ordinary join cannot be replayed with protection originals')
    elif protections is None or json.dumps(existing.protections, sort_keys=True) != json.dumps(protections, sort_keys=True):
        raise JoinEvidenceConflict('The order has been joined with different protection evidence')
    return existing


def finalize_join(database, order_id: str, submitted: object, archive, *,
                  protections: object = None, custody_archive=None, claim_key: str | None = None) -> FinalJoin:
    indexed = index_submission(order_id, submitted)
    protections_indexed = index_protections(protections)
    with database.read() as connection:
        existing = _for_order(connection, order_id)
    if existing is not None:
        return _replay(existing, indexed, protections_indexed)

    pair = verify_pair(order_id, submitted, archive)
    is_custody = bool(getattr(pair.left, 'custody', False))
    if protections_indexed is not None and not is_custody:
        raise JoinEvidenceConflict('Protection originals are accepted only for custody orders')
    if is_custody:
        if not claim_key or custody_archive is None:
            raise JoinEvidenceConflict('Custody joins require the shared studio key and bench archives')
        protections_map = evaluate_custody_join(
            database, claim_key, order_id, pair, protections_indexed, custody_archive,
        )
    else:
        protections_map = None

    measurement = measure_join(pair)
    result = FinalJoin(
        uuid4().hex, order_id, pair.left.map_id, measurement.width, asdict(measurement),
        dict(pair.left_basis.ticket.style), {'left': asdict(pair.left), 'right': asdict(pair.right)},
        protections_map,
    )
    with database.write() as connection:
        existing = _for_order(connection, order_id)
        if existing is not None:
            return _replay(existing, indexed, protections_indexed)
        connection.execute('INSERT INTO joins VALUES (?, ?, ?)', (result.join_id, order_id, json.dumps(asdict(result))))
        if is_custody:
            connection.execute(
                "UPDATE custody_orders SET state = 'joined', join_id = ?, missing = '[]' "
                'WHERE order_id = ?',
                (result.join_id, order_id),
            )
    return result


def get_join_snapshot(database, join_id: str) -> dict | None:
    with database.read() as connection:
        row = connection.execute('SELECT snapshot FROM joins WHERE join_id = ?', (join_id,)).fetchone()
    return json.loads(row[0]) if row else None
