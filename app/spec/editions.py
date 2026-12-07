from dataclasses import asdict, dataclass
from uuid import uuid4

from .papers import PaperSpec, parse_paper
from .profiles import SeamProfile
from .references import index_pages_by_side, resolve_profile_refs
from .repository import CatalogStore


class EditionInputError(ValueError):
    pass


@dataclass(frozen=True)
class SpecEdition:
    edition_id: str
    map_id: str
    pages: dict[str, PaperSpec]
    profiles: dict[str, SeamProfile]


def publish_edition(store: CatalogStore, pages: object, profile_names: object) -> SpecEdition:
    try:
        indexed = index_pages_by_side(pages)
        with store.database.write() as connection:
            profiles = resolve_profile_refs(store, connection, profile_names)
            edition = SpecEdition(uuid4().hex, indexed['left'].map_id, indexed, profiles)
            store.save_edition(connection, asdict(edition))
    except ValueError as error:
        raise EditionInputError(str(error)) from error
    return edition


def read_edition(store: CatalogStore, edition_id: str) -> SpecEdition | None:
    saved = store.get_edition(edition_id)
    if saved is None:
        return None
    return SpecEdition(
        saved['edition_id'], saved['map_id'],
        {side: parse_paper(page) for side, page in saved['pages'].items()},
        {name: SeamProfile(**profile) for name, profile in saved['profiles'].items()},
    )
