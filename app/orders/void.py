from dataclasses import dataclass

from .claim import UnknownOrder
from .repository import OrderStateConflict, OrderStore


class VoidConflict(ValueError):
    pass


@dataclass(frozen=True)
class VoidRecord:
    void_id: str
    order_id: str


def void_order(store: OrderStore, order_id: str) -> VoidRecord:
    try:
        record = store.void_unclaimed(order_id)
    except OrderStateConflict as error:
        raise VoidConflict(str(error)) from error
    if record is None:
        raise UnknownOrder('Order does not exist')
    return VoidRecord(**record)
