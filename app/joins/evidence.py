from dataclasses import asdict, dataclass
import json

from app.bench.load import LoadedTicket
from app.bench.receipts import MakeReceipt
from app.spec.references import SIDES


class JoinEvidenceConflict(ValueError):
    pass


@dataclass(frozen=True)
class VerifiedPair:
    left: MakeReceipt
    right: MakeReceipt
    left_basis: LoadedTicket
    right_basis: LoadedTicket


def _matches_basis(receipt: MakeReceipt, basis: LoadedTicket) -> bool:
    receipt_data = asdict(receipt)
    return receipt.claim_id == basis.claim_id and all(
        receipt_data[key] == value for key, value in asdict(basis.ticket).items()
    )


def verify_pair(order_id: str, submitted: object, archive) -> VerifiedPair:
    receipts = index_submission(order_id, submitted)
    verified = {}
    for side in SIDES:
        candidate = receipts[side]
        bundle = archive(side, candidate['receipt_id'])
        if bundle is None:
            raise JoinEvidenceConflict('A submitted receipt does not exist at its bench')
        if json.dumps(candidate, sort_keys=True) != json.dumps(bundle['receipt'], sort_keys=True):
            raise JoinEvidenceConflict('The submitted receipt differs from the bench original')
        receipt = MakeReceipt(**bundle['receipt'])
        basis = LoadedTicket.from_snapshot(bundle['loaded'])
        if receipt.order_id != order_id or receipt.side != side or not _matches_basis(receipt, basis):
            raise JoinEvidenceConflict('The receipt does not match its fixed order and construction basis')
        verified[side] = (receipt, basis)
    left, left_basis = verified['left']
    right, right_basis = verified['right']
    if ((left.proof_id, left.edition_id, left.map_id, left.style)
            != (right.proof_id, right.edition_id, right.map_id, right.style)):
        raise JoinEvidenceConflict('The two receipts have different fixed construction specifications')
    return VerifiedPair(left, right, left_basis, right_basis)


def index_submission(order_id: str, submitted: object) -> dict[str, dict]:
    if not isinstance(submitted, list) or len(submitted) != 2:
        raise JoinEvidenceConflict('Exactly two bench originals are required')
    indexed = {}
    for candidate in submitted:
        if not isinstance(candidate, dict):
            raise JoinEvidenceConflict('Each submitted original must be a receipt object')
        side = candidate.get('side')
        receipt_id = candidate.get('receipt_id')
        if side not in SIDES or side in indexed:
            raise JoinEvidenceConflict('The originals must cover left and right')
        if not isinstance(receipt_id, str) or not receipt_id.strip():
            raise JoinEvidenceConflict('A receipt identifier is required')
        if candidate.get('order_id') != order_id:
            raise JoinEvidenceConflict('A submitted receipt belongs to a different order')
        indexed[side] = candidate
    return indexed
