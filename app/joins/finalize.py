from dataclasses import asdict, dataclass
import json
from uuid import uuid4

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


def install_joins(database) -> None:
    database.initialize(
        'CREATE TABLE IF NOT EXISTS joins ('
        'join_id TEXT PRIMARY KEY, order_id TEXT NOT NULL UNIQUE, snapshot TEXT NOT NULL)',
    )


def _for_order(connection, order_id: str) -> FinalJoin | None:
    row = connection.execute('SELECT snapshot FROM joins WHERE order_id = ?', (order_id,)).fetchone()
    return FinalJoin(**json.loads(row[0])) if row else None


def _replay(existing: FinalJoin, indexed: dict[str, dict]) -> FinalJoin:
    if json.dumps(existing.receipts, sort_keys=True) != json.dumps(indexed, sort_keys=True):
        raise JoinEvidenceConflict('The order has been joined with different evidence')
    return existing


def finalize_join(database, order_id: str, submitted: object, archive) -> FinalJoin:
    indexed = index_submission(order_id, submitted)
    with database.read() as connection:
        existing = _for_order(connection, order_id)
    if existing is not None:
        return _replay(existing, indexed)

    pair = verify_pair(order_id, submitted, archive)
    measurement = measure_join(pair)
    result = FinalJoin(
        uuid4().hex, order_id, pair.left.map_id, measurement.width, asdict(measurement),
        dict(pair.left_basis.ticket.style), {'left': asdict(pair.left), 'right': asdict(pair.right)},
    )
    with database.write() as connection:
        existing = _for_order(connection, order_id)
        if existing is not None:
            return _replay(existing, indexed)
        connection.execute('INSERT INTO joins VALUES (?, ?, ?)', (result.join_id, order_id, json.dumps(asdict(result))))
    return result


def get_join_snapshot(database, join_id: str) -> dict | None:
    with database.read() as connection:
        row = connection.execute('SELECT snapshot FROM joins WHERE join_id = ?', (join_id,)).fetchone()
    return json.loads(row[0]) if row else None
