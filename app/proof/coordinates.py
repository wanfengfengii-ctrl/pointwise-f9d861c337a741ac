from dataclasses import dataclass

from app.spec.papers import PaperSpec


@dataclass(frozen=True)
class OriginalPaper:
    side: str
    width: int
    print_x: int
    print_span: tuple[int, int]


def to_original_x(paper: PaperSpec, feed_x: int) -> int:
    return paper.width - feed_x if paper.direction == 'reverse' else feed_x


def normalize_print(paper: PaperSpec) -> OriginalPaper:
    first, last = (to_original_x(paper, endpoint) for endpoint in paper.print_span)
    return OriginalPaper(
        paper.side, paper.width, to_original_x(paper, paper.print_x),
        (min(first, last), max(first, last)),
    )
