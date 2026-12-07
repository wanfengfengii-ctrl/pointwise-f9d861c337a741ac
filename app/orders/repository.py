from dataclasses import asdict
import json
from uuid import uuid4

from .counterparts import Ticket


class OrderStateConflict(ValueError):
    pass


class OrderStore:
    def __init__(self, database):
        self.database = database
        database.initialize(
            'CREATE TABLE IF NOT EXISTS orders ('
            'order_id TEXT PRIMARY KEY, proof_id TEXT NOT NULL REFERENCES proofs(proof_id), snapshot TEXT NOT NULL)',
            'CREATE TABLE IF NOT EXISTS tickets ('
            'order_id TEXT NOT NULL REFERENCES orders(order_id), '
            "side TEXT NOT NULL CHECK (side IN ('left', 'right')), ticket_id TEXT NOT NULL UNIQUE, "
            'snapshot TEXT NOT NULL, PRIMARY KEY (order_id, side))',
            'CREATE TABLE IF NOT EXISTS claims ('
            'order_id TEXT NOT NULL, side TEXT NOT NULL, claim_id TEXT NOT NULL UNIQUE, snapshot TEXT NOT NULL, '
            'PRIMARY KEY (order_id, side), FOREIGN KEY (order_id, side) REFERENCES tickets(order_id, side))',
            'CREATE TABLE IF NOT EXISTS voids ('
            'order_id TEXT PRIMARY KEY REFERENCES orders(order_id), snapshot TEXT NOT NULL)',
        )

    def save_pair(self, order: dict, tickets: dict[str, Ticket]) -> None:
        with self.database.write() as connection:
            connection.execute(
                'INSERT INTO orders VALUES (?, ?, ?)',
                (order['order_id'], order['proof_id'], json.dumps(order)),
            )
            connection.executemany(
                'INSERT INTO tickets VALUES (?, ?, ?, ?)',
                [(ticket.order_id, ticket.side, ticket.ticket_id, json.dumps(asdict(ticket)))
                 for ticket in tickets.values()],
            )

    def get_order(self, order_id: str, *, connection=None) -> dict | None:
        if connection is None:
            with self.database.read() as connection:
                return self.get_order(order_id, connection=connection)
        row = connection.execute('SELECT snapshot FROM orders WHERE order_id = ?', (order_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def claim_side(self, order_id: str, side: str) -> dict | None:
        with self.database.write() as connection:
            if self.get_order(order_id, connection=connection) is None:
                return None
            if connection.execute('SELECT 1 FROM voids WHERE order_id = ?', (order_id,)).fetchone():
                raise OrderStateConflict('The order has been voided')
            row = connection.execute(
                'SELECT snapshot FROM claims WHERE order_id = ? AND side = ?', (order_id, side),
            ).fetchone()
            if row:
                return json.loads(row[0])
            ticket = connection.execute(
                'SELECT snapshot FROM tickets WHERE order_id = ? AND side = ?', (order_id, side),
            ).fetchone()
            claim = {'claim_id': uuid4().hex, 'ticket': json.loads(ticket[0])}
            connection.execute(
                'INSERT INTO claims VALUES (?, ?, ?, ?)',
                (order_id, side, claim['claim_id'], json.dumps(claim)),
            )
            return claim

    def void_unclaimed(self, order_id: str) -> dict | None:
        with self.database.write() as connection:
            if self.get_order(order_id, connection=connection) is None:
                return None
            if connection.execute('SELECT 1 FROM claims WHERE order_id = ?', (order_id,)).fetchone():
                raise OrderStateConflict('A bench has already claimed a ticket')
            row = connection.execute('SELECT snapshot FROM voids WHERE order_id = ?', (order_id,)).fetchone()
            if row:
                return json.loads(row[0])
            record = {'void_id': uuid4().hex, 'order_id': order_id}
            connection.execute('INSERT INTO voids VALUES (?, ?)', (order_id, json.dumps(record)))
            return record
