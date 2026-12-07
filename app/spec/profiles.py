from dataclasses import dataclass


@dataclass(frozen=True)
class SeamProfile:
    name: str
    revision: int
    overlap: int
    margin: int


def parse_profile(data: object, *, revision: int = 1) -> SeamProfile:
    if not isinstance(data, dict) or data.keys() != {'name', 'overlap', 'margin'}:
        raise ValueError('A seam profile needs name, overlap and margin')
    name, overlap, margin = data['name'], data['overlap'], data['margin']
    if not isinstance(name, str) or not name.strip() or name != name.strip():
        raise ValueError('A seam profile needs a nonempty name without outer whitespace')
    if type(overlap) is not int or overlap <= 0:
        raise ValueError('Overlap must be a positive integer')
    if type(margin) is not int or margin < 0:
        raise ValueError('Margin must be a nonnegative integer')
    return SeamProfile(name, revision, overlap, margin)


DEFAULT_PROFILES = (
    SeamProfile('A', 1, 5, 5),
    SeamProfile('B', 1, 6, 5),
)
