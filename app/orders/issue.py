from dataclasses import asdict
from uuid import uuid4

from app.proof.releases import get_proof
from app.spec.references import SIDES
from .counterparts import build_counterparts
from .repository import OrderStore


class IssueConflict(ValueError):
    def __init__(self, reasons: dict):
        super().__init__('The selected style must pass on both pages')
        self.details = reasons


def issue_fixed_order(store: OrderStore, proof_id: str, style: str, *, custody: bool = False) -> dict:
    proof = get_proof(store.database, proof_id)
    if not proof.availability.supports_both(style):
        excluded = {}
        for side in SIDES:
            fit = proof.availability.fits[side].get(style)
            if fit is None:
                excluded[side] = {'code': 'style_not_in_proof', 'side': side}
            elif not fit['available']:
                excluded[side] = fit['reason']
        raise IssueConflict(excluded)
    order_id = uuid4().hex
    tickets = build_counterparts(order_id, proof, style, custody=custody)
    order = {
        'order_id': order_id, 'proof_id': proof_id, 'edition_id': proof.edition_id,
        'map_id': proof.map_id, 'style': dict(tickets['left'].style), 'custody': custody,
    }
    store.save_pair(order, tickets)
    return {**order, 'tickets': {side: asdict(ticket) for side, ticket in tickets.items()}}
