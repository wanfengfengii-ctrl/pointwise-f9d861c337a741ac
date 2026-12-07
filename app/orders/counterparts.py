from dataclasses import dataclass
from uuid import uuid4

from app.proof.releases import ProofRelease
from app.spec.references import SIDES


@dataclass(frozen=True)
class Ticket:
    ticket_id: str
    order_id: str
    proof_id: str
    edition_id: str
    map_id: str
    side: str
    paper_width: int
    seam: list[int]
    style: dict
    custody: bool = False


def build_counterparts(order_id: str, proof: ProofRelease, style: str, *, custody: bool = False) -> dict[str, Ticket]:
    tickets = {}
    for side in SIDES:
        fit = proof.availability.fits[side][style]
        tickets[side] = Ticket(
            uuid4().hex, order_id, proof.proof_id, proof.edition_id, proof.map_id,
            side, proof.papers[side]['width'], list(fit['seam']), dict(fit['profile']),
            custody,
        )
    return tickets
