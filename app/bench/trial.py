from dataclasses import asdict, dataclass
from uuid import uuid4

from .load import resolve_loaded_ticket
from .store import BenchStore


class InvalidTrialInterval(ValueError):
    pass


@dataclass(frozen=True)
class Trial:
    trial_id: str
    ticket_id: str
    claim_id: str
    seam: list[int]
    press: list[int]
    passed: bool


def _interval(value: object, width: int, field: str) -> list[int]:
    if (not isinstance(value, list) or len(value) != 2
            or any(type(endpoint) is not int for endpoint in value)
            or not 0 <= value[0] < value[1] <= width):
        raise InvalidTrialInterval(f'{field} needs ordered integer endpoints on the original paper')
    return value


def record_trial(store: BenchStore, claim_id: str, seam: object, press: object) -> Trial:
    with store.write_transaction() as connection:
        loaded = resolve_loaded_ticket(store, claim_id, by_claim=True, connection=connection)
        ticket = loaded.ticket
        tested = _interval(seam, ticket.paper_width, 'seam')
        measured = _interval(press, ticket.paper_width, 'press')
        passed = tested == ticket.seam and measured[0] <= tested[0] and tested[1] <= measured[1]
        trial = Trial(uuid4().hex, ticket.ticket_id, loaded.claim_id, tested, measured, passed)
        store.save_trial(connection, asdict(trial))
    return trial


def get_trial(store: BenchStore, trial_id: str, *, connection=None) -> Trial | None:
    snapshot = store.get_trial(trial_id, connection=connection)
    return Trial(**snapshot) if snapshot is not None else None
