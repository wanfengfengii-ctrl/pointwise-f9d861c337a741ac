from dataclasses import dataclass

from .evidence import VerifiedPair


@dataclass(frozen=True)
class JoinMeasurement:
    left_width: int
    right_width: int
    overlap: int
    width: int


def measure_join(pair: VerifiedPair) -> JoinMeasurement:
    left, right = pair.left_basis.ticket, pair.right_basis.ticket
    overlap = left.style['overlap']
    return JoinMeasurement(left.paper_width, right.paper_width, overlap, left.paper_width + right.paper_width - overlap)
