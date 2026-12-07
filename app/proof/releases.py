from dataclasses import asdict, dataclass
import json
from uuid import uuid4

from app.spec.editions import read_edition
from app.spec.references import SIDES
from .availability import ProofAvailability, build_availability
from .coordinates import normalize_print
from .fit import calculate_fit


class UnknownEdition(LookupError):
    pass


class UnknownProof(LookupError):
    pass


@dataclass(frozen=True)
class ProofRelease:
    proof_id: str
    edition_id: str
    map_id: str
    papers: dict[str, dict]
    availability: ProofAvailability

    def snapshot(self) -> dict:
        pages = {
            side: {
                **self.papers[side],
                'fits': self.availability.fits[side],
                'available_styles': self.availability.page_styles(side),
            }
            for side in SIDES
        }
        return {
            'proof_id': self.proof_id, 'edition_id': self.edition_id, 'map_id': self.map_id,
            'pages': pages,
            'common_styles': [
                name for name in self.availability.page_styles('left')
                if self.availability.supports_both(name)
            ],
        }


def install_proofs(database) -> None:
    database.initialize(
        'CREATE TABLE IF NOT EXISTS proofs ('
        'proof_id TEXT PRIMARY KEY, edition_id TEXT NOT NULL REFERENCES editions(edition_id), '
        'snapshot TEXT NOT NULL)',
    )


def create_proof(catalog, edition_id: str) -> ProofRelease:
    edition = read_edition(catalog, edition_id)
    if edition is None:
        raise UnknownEdition('Edition does not exist')
    papers, fits = {}, {}
    for side in SIDES:
        paper = normalize_print(edition.pages[side])
        papers[side] = asdict(paper)
        papers[side]['print_span'] = list(paper.print_span)
        fits[side] = [calculate_fit(paper, profile) for profile in edition.profiles.values()]
    release = ProofRelease(uuid4().hex, edition.edition_id, edition.map_id, papers, build_availability(fits))
    with catalog.database.write() as connection:
        connection.execute(
            'INSERT INTO proofs VALUES (?, ?, ?)',
            (release.proof_id, edition_id, json.dumps(release.snapshot())),
        )
    return release


def get_proof(database, proof_id: str) -> ProofRelease:
    with database.read() as connection:
        row = connection.execute('SELECT snapshot FROM proofs WHERE proof_id = ?', (proof_id,)).fetchone()
    if row is None:
        raise UnknownProof('Proof does not exist')
    snapshot = json.loads(row[0])
    papers, fits = {}, {}
    for side in SIDES:
        page = snapshot['pages'][side]
        papers[side] = {key: page[key] for key in ('side', 'width', 'print_x', 'print_span')}
        fits[side] = page['fits']
    return ProofRelease(
        snapshot['proof_id'], snapshot['edition_id'], snapshot['map_id'], papers, ProofAvailability(fits),
    )
