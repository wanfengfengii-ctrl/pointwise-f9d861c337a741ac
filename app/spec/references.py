from .papers import PaperSpec, parse_paper
from .profiles import SeamProfile


SIDES = ('left', 'right')


def index_pages_by_side(data: object) -> dict[str, PaperSpec]:
    if not isinstance(data, list) or len(data) != len(SIDES):
        raise ValueError('An edition needs exactly two papers')
    first, second = (parse_paper(item) for item in data)
    if first.side == second.side or first.map_id != second.map_id:
        raise ValueError('An edition needs one left and one right paper of the same map')
    return {paper.side: paper for paper in (first, second)}


def resolve_profile_refs(store, connection, names: object) -> dict[str, SeamProfile]:
    if not isinstance(names, list) or not names:
        raise ValueError('An edition needs at least one candidate profile')
    if any(not isinstance(name, str) or not name.strip() for name in names):
        raise ValueError('Candidate profiles must be named')
    if len(set(names)) != len(names):
        raise ValueError('Candidate profile names must be distinct')
    profiles = store.snapshot_profiles(connection, names)
    missing = [name for name in names if name not in profiles]
    if missing:
        raise ValueError('Unknown candidate profiles: ' + ', '.join(missing))
    return profiles
