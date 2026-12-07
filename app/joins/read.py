from .finalize import get_join_snapshot


class UnknownJoin(LookupError):
    pass


def read_join(database, join_id: str) -> dict:
    snapshot = get_join_snapshot(database, join_id)
    if snapshot is None:
        raise UnknownJoin('Joined piece does not exist')
    return snapshot
