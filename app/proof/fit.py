from dataclasses import asdict, dataclass

from app.spec.profiles import SeamProfile
from .coordinates import OriginalPaper
from .reasons import FitReason, explain_fit_failure


@dataclass(frozen=True)
class StyleFit:
    profile: SeamProfile
    seam: tuple[int, int]
    clearance: int
    available: bool
    reason: FitReason | None

    def snapshot(self) -> dict:
        result = asdict(self)
        result['seam'] = list(self.seam)
        return result


def calculate_fit(paper: OriginalPaper, profile: SeamProfile) -> StyleFit:
    overlap = profile.overlap
    if paper.side == 'left':
        seam = (paper.width - overlap, paper.width)
        clearance = seam[0] - max(paper.print_span[1], paper.print_x)
    else:
        seam = (0, overlap)
        clearance = min(paper.print_span[0], paper.print_x) - seam[1]
    reason = explain_fit_failure(paper.side, paper.width, overlap, clearance, profile.margin)
    return StyleFit(profile, seam, clearance, reason is None, reason)
