from dataclasses import dataclass

from .load import LoadedTicket
from .store import BenchStore
from .trial import Trial


class ReceiptReplayConflict(ValueError):
    pass


@dataclass(frozen=True)
class MakeReceipt:
    receipt_id: str
    order_id: str
    ticket_id: str
    claim_id: str
    proof_id: str
    edition_id: str
    map_id: str
    side: str
    paper_width: int
    seam: list[int]
    style: dict
    trial_id: str
    request_id: str
    custody: bool = False


def build_receipt(loaded: LoadedTicket, trial: Trial, request_id: str, receipt_id: str) -> MakeReceipt:
    ticket = loaded.ticket
    return MakeReceipt(
        receipt_id, ticket.order_id, ticket.ticket_id, loaded.claim_id,
        ticket.proof_id, ticket.edition_id, ticket.map_id, ticket.side, ticket.paper_width,
        list(ticket.seam), dict(ticket.style), trial.trial_id, request_id,
        ticket.custody,
    )


def replay_receipt(snapshot: dict, request_id: str, trial_id: str) -> MakeReceipt:
    if (snapshot['request_id'], snapshot['trial_id']) != (request_id, trial_id):
        raise ReceiptReplayConflict('This ticket has a first receipt with different request parameters')
    return MakeReceipt(**snapshot)


def get_receipt(store: BenchStore, receipt_id: str) -> MakeReceipt | None:
    snapshot = store.get_receipt(receipt_id)
    return MakeReceipt(**snapshot) if snapshot is not None else None
