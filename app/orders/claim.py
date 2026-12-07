from dataclasses import dataclass

from .counterparts import Ticket
from .repository import OrderStateConflict, OrderStore


class UnknownOrder(LookupError):
    pass


class ClaimConflict(ValueError):
    pass


@dataclass(frozen=True)
class Claim:
    claim_id: str
    ticket: Ticket


def claim_ticket(store: OrderStore, order_id: str, side: str) -> Claim:
    try:
        snapshot = store.claim_side(order_id, side)
    except OrderStateConflict as error:
        raise ClaimConflict(str(error)) from error
    if snapshot is None:
        raise UnknownOrder('Order does not exist')
    return Claim(snapshot['claim_id'], Ticket(**snapshot['ticket']))
