from dataclasses import dataclass


@dataclass(frozen=True)
class FitReason:
    code: str
    side: str
    actual: int
    required: int


def explain_fit_failure(side: str, width: int, overlap: int, clearance: int, margin: int) -> FitReason | None:
    if overlap > width:
        return FitReason('outside_paper', side, overlap, width)
    if clearance < 0:
        return FitReason('print_collision', side, clearance, 0)
    if clearance < margin:
        return FitReason('insufficient_margin', side, clearance, margin)
    return None
