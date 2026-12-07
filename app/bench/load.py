from dataclasses import asdict, dataclass

from app.orders.claim import Claim
from app.orders.counterparts import Ticket
from .store import BenchStore, LoadedSnapshotConflict


class BenchTicketConflict(ValueError):
    pass


@dataclass(frozen=True)
class LoadedTicket:
    claim_id: str
    ticket: Ticket

    @classmethod
    def from_snapshot(cls, snapshot: dict):
        return cls(snapshot['claim_id'], Ticket(**snapshot['ticket']))


def load_claim(store: BenchStore, claim: Claim) -> LoadedTicket:
    if claim.ticket.side != store.side:
        raise BenchTicketConflict('Claim belongs to the other bench')
    try:
        with store.write_transaction() as connection:
            snapshot = store.load_ticket(connection, asdict(claim))
    except LoadedSnapshotConflict as error:
        raise BenchTicketConflict(str(error)) from error
    return LoadedTicket.from_snapshot(snapshot)


def resolve_loaded_ticket(store: BenchStore, reference: str, *, by_claim=False, connection=None) -> LoadedTicket:
    snapshot = store.get_ticket(reference, by_claim=by_claim, connection=connection)
    if snapshot is None:
        raise BenchTicketConflict('Claim or ticket is not loaded at this bench')
    return LoadedTicket.from_snapshot(snapshot)
