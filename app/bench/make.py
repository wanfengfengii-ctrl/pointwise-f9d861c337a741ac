from dataclasses import asdict
from uuid import uuid4

from .load import resolve_loaded_ticket
from .receipts import MakeReceipt, build_receipt, replay_receipt
from .store import BenchStore
from .trial import get_trial


class MakeConflict(ValueError):
    pass


def make_fixed(store: BenchStore, ticket_id: str, trial_id: str, request_id: str) -> MakeReceipt:
    with store.write_transaction() as connection:
        loaded = resolve_loaded_ticket(store, ticket_id, connection=connection)
        previous = store.find_first_receipt(connection, ticket_id)
        if previous is not None:
            return replay_receipt(previous, request_id, trial_id)
        trial = get_trial(store, trial_id, connection=connection)
        if trial is None or not trial.passed or trial.ticket_id != ticket_id:
            raise MakeConflict('A passed trial for this ticket is required')
        receipt = build_receipt(loaded, trial, request_id, uuid4().hex)
        store.save_first_receipt(connection, asdict(receipt))
    return receipt
