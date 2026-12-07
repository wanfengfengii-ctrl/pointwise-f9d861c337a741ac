"""HTTP inputs for one paper-custody order in the foldout workshop."""

from tests.fixture import SIDES


def prepare(workshop):
    proof = workshop.proof()
    order = workshop.ok("issuer", "/pair-orders", {
        "proof_id": proof["proof_id"], "style": "A", "custody": True,
    }, status=201)
    receipts = {receipt["side"]: receipt for receipt in workshop.make_pair(order)}
    return order["order_id"], receipts


def act(workshop, receipts, side, action, request_id, *, evidence=None, discard=False):
    payload = {"receipt_id": receipts[side]["receipt_id"], "request_id": request_id, "action": action}
    if evidence is not None:
        payload["evidence"] = evidence
    return workshop.request(side, f"/bench/{side}/custody", payload, discard=discard)


def send_join(workshop, order_id, receipts, protections=None, *, reverse=False, discard=False):
    sides = SIDES[::-1] if reverse else SIDES
    payload = {"order_id": order_id, "receipts": [receipts[side] for side in sides]}
    if protections is not None:
        payload["protections"] = [protections[side] for side in sides]
    return workshop.request("joins", "/joins", payload, discard=discard)


def stop(workshop, order_id, request_id, *evidence):
    return workshop.request("joins", f"/joins/{order_id}/stop", {
        "request_id": request_id, "evidence": list(evidence),
    })
