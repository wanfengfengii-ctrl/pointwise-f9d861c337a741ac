"""Run the published examples over the four workshop HTTP listeners."""

import json

from custody_fixture import act, prepare, send_join, stop
from tests.fixture import WorkshopFixture


def response(result, expected):
    status, payload = result
    if status != expected:
        raise AssertionError(f"Expected HTTP {expected}, got {status}: {payload!r}")
    return payload


def make_protections(workshop, receipts):
    return {
        side: response(act(workshop, receipts, side, "protect", f"hold-{side}"), 200)["original"]
        for side in receipts
    }


def refusal(workshop):
    order, receipts = prepare(workshop)
    waiting = response(send_join(workshop, order, receipts), 202)
    assert waiting["missing"]
    response(act(workshop, receipts, "left", "protect", "left-hold"), 200)
    other_order, other_receipts = prepare(workshop)
    assert other_order != order
    wrong = response(act(workshop, other_receipts, "right", "reject", "other-tear"), 200)["original"]

    workshop.stop("joins")
    torn = response(act(workshop, receipts, "right", "reject", "right-tear"), 200)["original"]
    workshop.stop("right")
    response(act(workshop, receipts, "left", "release", "wrong", evidence=wrong), 409)
    response(act(workshop, receipts, "left", "release", "take", evidence=torn, discard=True), 200)
    workshop.reopen("left")
    taken = response(act(workshop, receipts, "left", "release", "take", evidence=torn), 200)
    left_receipt_id = receipts["left"]["receipt_id"]
    lookup = workshop.ok("left", f"/bench/left/custody/{left_receipt_id}")
    assert lookup["actions"]["release"] == taken["original"]

    workshop.start("right")
    response(act(workshop, receipts, "right", "protect", "late-hold"), 409)
    workshop.start("joins")
    response(send_join(workshop, order, receipts), 409)
    response(stop(workshop, order, "confirm-tear", torn), 200)
    status = workshop.ok("joins", f"/joins/orders/{order}")
    assert status["state"] == "stopped" and status["join_id"] is None
    return {"case_id": "torn_right", "left_action": taken["action"], "intake": status["state"], "join_id": status["join_id"]}


def cutoff(workshop):
    cutoff_at = workshop.ok("joins", "/join-custody")["commit_at"]
    order, receipts = prepare(workshop)
    holds = make_protections(workshop, receipts)
    workshop.stop("right")
    if cutoff_at == "both_protected":
        pending = response(stop(workshop, order, "stop-with-one", holds["left"]), 202)
        assert pending["missing"]
        response(stop(workshop, order, "stop-with-both", *holds.values()), 409)
        workshop.start("right")
        joined = response(send_join(workshop, order, receipts, holds), 200)
        assert joined["width"] == 215
        return {"case_id": "cutoff", "commit_at": cutoff_at, "width": joined["width"]}
    assert cutoff_at == "first_join", cutoff_at
    stopped = response(stop(workshop, order, "stop-before-join", holds["left"]), 200)
    workshop.reopen("joins")
    assert response(stop(workshop, order, "stop-before-join", holds["left"]), 200) == stopped
    response(act(workshop, receipts, "left", "release", "take-left", evidence=stopped["original"]), 200)
    workshop.start("right")
    response(act(workshop, receipts, "right", "release", "take-right", evidence=stopped["original"]), 200)
    response(send_join(workshop, order, receipts, holds), 409)
    status = workshop.ok("joins", f"/joins/orders/{order}")
    assert status["state"] == "stopped" and status["join_id"] is None
    return {"case_id": "cutoff", "commit_at": cutoff_at, "intake": status["state"], "join_id": status["join_id"]}


def completed(workshop):
    order, receipts = prepare(workshop)
    holds = make_protections(workshop, receipts)
    response(send_join(workshop, order, receipts, holds, discard=True), 200)
    workshop.stop("left")
    workshop.stop("right")
    workshop.reopen("joins")
    joined = response(send_join(workshop, order, receipts, holds, reverse=True), 200)
    response(stop(workshop, order, "late-stop", *holds.values()), 409)
    frozen = workshop.ok("joins", "/joins/" + joined["join_id"])
    assert frozen == joined and frozen["width"] == 215
    assert frozen["receipts"] == receipts and frozen["protections"] == holds
    return {"case_id": "frozen_join", "join_id": frozen["join_id"], "width": frozen["width"]}


def main():
    with WorkshopFixture() as workshop:
        records = [refusal(workshop), cutoff(workshop), completed(workshop)]
    for record in records:
        print("POINTWISE_SCENARIO " + json.dumps(record, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
