"""Regression coverage for the paper-custody (护纸交件) business.

The shipped ``custody_checks`` scenarios are the executable day examples; these
tests run them inside the unittest suite, exercise both published-cutoff
branches, and pin the status-code and replay contract from CUSTODY.md.
"""

import unittest
from unittest.mock import patch

from app.custody import policy
from custody_checks import completed, cutoff, refusal
from custody_fixture import act, prepare, send_join, stop
from tests.fixture import SIDES, WorkshopFixture


def protect(workshop, receipts, side, request_id=None):
    return workshop.ok(
        side, f'/bench/{side}/custody',
        {'receipt_id': receipts[side]['receipt_id'],
         'request_id': request_id or f'hold-{side}', 'action': 'protect'},
    )['original']


def protect_pair(workshop, receipts):
    return {side: protect(workshop, receipts, side) for side in SIDES}


class PublishedScenarioTests(unittest.TestCase):
    def setUp(self):
        self.w = self.enterContext(WorkshopFixture())

    def test_shipped_day_scenarios(self):
        torn = refusal(self.w)
        self.assertEqual(torn['case_id'], 'torn_right')
        self.assertEqual(torn['left_action'], 'release')
        self.assertEqual(torn['intake'], 'stopped')
        self.assertIsNone(torn['join_id'])

        cutoff_record = cutoff(self.w)
        self.assertEqual(cutoff_record['case_id'], 'cutoff')
        self.assertEqual(cutoff_record['commit_at'], policy.COMMIT_AT)
        if policy.COMMIT_AT == 'first_join':
            self.assertEqual(cutoff_record['intake'], 'stopped')
            self.assertIsNone(cutoff_record['join_id'])
        else:
            self.assertEqual(cutoff_record['width'], 215)

        frozen = completed(self.w)
        self.assertEqual(frozen['case_id'], 'frozen_join')
        self.assertEqual(frozen['width'], 215)
        self.assertTrue(frozen['join_id'])

    def test_both_cutoff_calibers_keep_scenarios_green(self):
        for caliber in ('both_protected', 'first_join'):
            with self.subTest(caliber=caliber):
                with WorkshopFixture() as workshop:
                    with patch.object(policy, 'COMMIT_AT', caliber):
                        published = workshop.ok('joins', '/join-custody')['commit_at']
                        self.assertEqual(published, caliber)
                        refusal(workshop)
                        cutoff(workshop)
                        completed(workshop)


class CustodyContractTests(unittest.TestCase):
    def setUp(self):
        self.w = self.enterContext(WorkshopFixture())

    def test_custody_flag_marks_order_tickets_and_first_receipt(self):
        proof = self.w.proof()
        order = self.w.ok('issuer', '/pair-orders', {
            'proof_id': proof['proof_id'], 'style': 'A', 'custody': True,
        }, status=201)
        self.assertTrue(order['custody'])
        for side in SIDES:
            self.assertTrue(order['tickets'][side]['custody'])
        claim = self.w.claim(order, 'left')
        self.assertTrue(claim['ticket']['custody'])
        self.w.load(claim)
        receipt = self.w.make(claim, self.w.trial(claim))
        self.assertTrue(receipt['custody'])

        ordinary = self.w.issue()
        self.assertFalse(ordinary['custody'])
        left, right = self.w.make_pair(ordinary)
        joined = self.w.join(ordinary, [left, right])
        self.assertEqual(joined['width'], 215)
        self.assertIsNone(joined['protections'])

    def test_status_codes_for_unknown_and_malformed(self):
        order_id, receipts = prepare(self.w)
        left_id = receipts['left']['receipt_id']
        self.assertEqual(self.w.request('left', '/bench/left/custody', {
            'receipt_id': 'never-issued', 'request_id': 'r', 'action': 'protect',
        })[0], 404)
        self.assertEqual(self.w.request('left', f'/bench/left/custody/never-issued')[0], 404)
        self.assertEqual(self.w.request('joins', '/joins/orders/never-order')[0], 404)
        self.assertEqual(self.w.request('joins', '/joins/never-join')[0], 404)

        bad_bodies = [
            {'receipt_id': left_id, 'request_id': 'q', 'action': 'hold'},
            {'receipt_id': left_id, 'request_id': '  ', 'action': 'protect'},
            {'receipt_id': 123, 'request_id': 'q', 'action': 'protect'},
            {'receipt_id': left_id, 'request_id': 'q'},
            {'receipt_id': left_id, 'request_id': 'q', 'action': 'protect', 'extra': 1},
            {'receipt_id': left_id, 'request_id': 'q', 'action': 'protect', 'evidence': {}},
        ]
        for body in bad_bodies:
            with self.subTest(body=body):
                self.assertEqual(self.w.request('left', '/bench/left/custody', body)[0], 422)

        proof = self.w.proof()
        self.assertEqual(self.w.request('issuer', '/pair-orders', {
            'proof_id': proof['proof_id'], 'style': 'A', 'custody': 'yes',
        })[0], 422)
        self.assertEqual(self.w.request('joins', f"/joins/{order_id}/stop", {
            'request_id': 's', 'evidence': 'not-an-array',
        })[0], 422)
        self.assertEqual(self.w.request('joins', '/joins', {
            'order_id': order_id,
            'receipts': [receipts[side] for side in SIDES],
            'protections': {},
        })[0], 422)

    def test_join_pending_then_protected_and_offline_freeze(self):
        order_id, receipts = prepare(self.w)
        status, pending = self.w.request('joins', '/joins', {
            'order_id': order_id,
            'receipts': [receipts[side] for side in SIDES],
        })
        self.assertEqual(status, 202)
        self.assertTrue(pending['missing'])
        self.assertEqual(pending['state'], 'pending')
        status_view = self.w.ok('joins', f'/joins/orders/{order_id}')
        self.assertEqual(status_view['state'], 'pending')

        holds = protect_pair(self.w, receipts)
        payload = {
            'order_id': order_id,
            'receipts': [receipts['right'], receipts['left']],
            'protections': [holds['right'], holds['left']],
        }
        joined = self.w.ok('joins', '/joins', payload)
        self.assertEqual(joined['width'], 215)
        self.assertEqual(joined['protections'], holds)
        self.assertEqual(joined['receipts'], receipts)

        self.w.stop('left')
        self.w.stop('right')
        self.w.reopen('joins')
        replay = self.w.ok('joins', '/joins', payload)
        self.assertEqual(replay, joined)
        frozen = self.w.ok('joins', '/joins/' + joined['join_id'])
        self.assertEqual(frozen, joined)
        status_view = self.w.ok('joins', f'/joins/orders/{order_id}')
        self.assertEqual(status_view['state'], 'joined')
        self.assertEqual(status_view['join_id'], joined['join_id'])

    def test_bench_request_replay_and_first_action_uniqueness(self):
        order, receipts = prepare(self.w)
        receipt_id = receipts['left']['receipt_id']
        body = {'receipt_id': receipt_id, 'request_id': 'hold-1', 'action': 'protect'}
        first = self.w.ok('left', '/bench/left/custody', body)
        self.w.reopen('left')
        self.assertEqual(self.w.ok('left', '/bench/left/custody', body), first)
        view = self.w.ok('left', f'/bench/left/custody/{receipt_id}')
        self.assertEqual(view['actions']['protect'], first['original'])

        changed = {**body, 'action': 'reject'}
        self.assertEqual(self.w.request('left', '/bench/left/custody', changed)[0], 409)
        second = {
            'receipt_id': receipt_id, 'request_id': 'hold-2', 'action': 'reject',
        }
        self.assertEqual(self.w.request('left', '/bench/left/custody', second)[0], 409)
        self.assertEqual(self.w.count('left', 'receipts'), 1)

    def test_release_checks_origin_order_and_counterpart(self):
        order, receipts = prepare(self.w)
        other_order, other_receipts = prepare(self.w)
        wrong = self.w.ok('right', f'/bench/right/custody', {
            'receipt_id': other_receipts['right']['receipt_id'],
            'request_id': 'other-tear', 'action': 'reject',
        })['original']
        protect(self.w, receipts, 'left', 'left-hold')
        torn = self.w.ok('right', f'/bench/right/custody', {
            'receipt_id': receipts['right']['receipt_id'],
            'request_id': 'right-tear', 'action': 'reject',
        })['original']

        bad = self.w.request('left', '/bench/left/custody', {
            'receipt_id': receipts['left']['receipt_id'],
            'request_id': 'wrong-evidence', 'action': 'release', 'evidence': wrong,
        })
        self.assertEqual(bad[0], 409)

        released = self.w.ok('left', '/bench/left/custody', {
            'receipt_id': receipts['left']['receipt_id'],
            'request_id': 'take', 'action': 'release', 'evidence': torn,
        })
        self.assertEqual(released['action'], 'release')
        self.assertEqual(released['original']['action'], 'release')
        replay = self.w.ok('left', '/bench/left/custody', {
            'receipt_id': receipts['left']['receipt_id'],
            'request_id': 'take', 'action': 'release', 'evidence': torn,
        })
        self.assertEqual(replay, released)
        view = self.w.ok('left', f'/bench/left/custody/{receipts["left"]["receipt_id"]}')
        self.assertEqual(view['actions']['release'], released['original'])

    def test_forged_original_is_rejected(self):
        order_id, receipts = prepare(self.w)
        holds = protect_pair(self.w, receipts)
        forged = dict(holds['left'])
        forged['seal'] = '0' * 64
        status, body = self.w.request('joins', f"/joins/{order_id}/stop", {
            'request_id': 'forged-stop', 'evidence': [forged],
        })
        self.assertEqual(status, 409)
        self.assertEqual(body['error'], 'conflict')
        release_status, _ = self.w.request('left', '/bench/left/custody', {
            'receipt_id': receipts['left']['receipt_id'],
            'request_id': 'forged-release', 'action': 'release', 'evidence': forged,
        })
        self.assertEqual(release_status, 409)

    def test_stop_lifecycle_and_blocked_join(self):
        self.assertEqual(policy.COMMIT_AT, 'first_join')
        order_id, receipts = prepare(self.w)
        holds = protect_pair(self.w, receipts)

        stop_body = {'request_id': 'stop-1', 'evidence': [holds['left']]}
        stopped = self.w.ok('joins', f'/joins/{order_id}/stop', stop_body)
        self.assertEqual(stopped['state'], 'stopped')
        self.assertTrue(stopped['original']['seal'])
        self.assertEqual(self.w.ok('joins', f'/joins/{order_id}/stop', stop_body), stopped)

        changed = {'request_id': 'stop-1', 'evidence': [holds['left'], holds['right']]}
        self.assertEqual(self.w.request('joins', f'/joins/{order_id}/stop', changed)[0], 409)
        self.assertEqual(self.w.request('joins', f'/joins/{order_id}/stop', {
            'request_id': 'stop-2', 'evidence': [holds['left']],
        })[0], 409)

        status_view = self.w.ok('joins', f'/joins/orders/{order_id}')
        self.assertEqual(status_view['state'], 'stopped')
        self.assertIsNone(status_view['join_id'])
        self.assertTrue(status_view['evidence'])

        self.w.ok('left', '/bench/left/custody', {
            'receipt_id': receipts['left']['receipt_id'],
            'request_id': 'take-left', 'action': 'release',
            'evidence': stopped['original'],
        })
        self.w.ok('right', '/bench/right/custody', {
            'receipt_id': receipts['right']['receipt_id'],
            'request_id': 'take-right', 'action': 'release',
            'evidence': stopped['original'],
        })
        self.assertEqual(send_join(self.w, order_id, receipts, holds)[0], 409)

    def test_stop_unknown_order_and_stop_after_join(self):
        self.assertEqual(self.w.request('joins', '/joins/missing-order/stop', {
            'request_id': 'solo', 'evidence': [],
        })[0], 404)

        order_id, receipts = prepare(self.w)
        holds = protect_pair(self.w, receipts)
        joined = self.w.ok('joins', '/joins', {
            'order_id': order_id,
            'receipts': [receipts[side] for side in SIDES],
            'protections': [holds[side] for side in SIDES],
        })
        self.assertEqual(joined['width'], 215)
        self.assertEqual(stop(self.w, order_id, 'late-stop', *holds.values())[0], 409)
        status_view = self.w.ok('joins', f'/joins/orders/{order_id}')
        self.assertEqual(status_view['state'], 'joined')
        self.assertEqual(status_view['join_id'], joined['join_id'])

    def test_published_cutoff_endpoint(self):
        for role in ('issuer', *SIDES, 'joins'):
            body = self.w.ok(role, '/join-custody')
            self.assertIn(body['commit_at'], ('both_protected', 'first_join'))
            self.assertEqual(body['commit_at'], policy.COMMIT_AT)
