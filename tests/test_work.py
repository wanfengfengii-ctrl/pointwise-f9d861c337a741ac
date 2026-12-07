from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier
import unittest

from .fixture import WorkshopFixture, day_input


class WorkTests(unittest.TestCase):
    def setUp(self):
        self.w = self.enterContext(WorkshopFixture())

    def test_one_page_fits(self):
        body = day_input()
        body['pages'][1]['print_x'] = 9
        proof = self.w.proof(self.w.edition(body)['edition_id'])
        self.assertIn('A', proof['pages']['left']['available_styles'])
        self.assertNotIn('A', proof['pages']['right']['available_styles'])
        status, result = self.w.request('issuer', '/pair-orders', {'proof_id': proof['proof_id'], 'style': 'A'})
        self.assertEqual(status, 409)
        self.assertEqual(result['details']['right']['code'], 'insufficient_margin')
        self.assertEqual(self.w.count('issuer', 'orders'), 0)
        self.assertEqual(self.w.count('issuer', 'tickets'), 0)
        self.assertEqual(self.w.count('issuer', 'claims'), 0)

    def test_fixed_issue(self):
        proof = self.w.proof()
        order = self.w.issue(proof['proof_id'])
        self.assertEqual(order['proof_id'], proof['proof_id'])
        self.assertEqual(order['edition_id'], proof['edition_id'])
        self.assertEqual(self.w.count('issuer', 'orders'), 1)
        self.assertEqual(self.w.count('issuer', 'tickets'), 2)
        for side, width, seam in (('left', 100, [95, 100]), ('right', 120, [0, 5])):
            with self.subTest(side=side):
                ticket = order['tickets'][side]
                self.assertEqual((ticket['side'], ticket['paper_width'], ticket['seam']), (side, width, seam))
                self.assertEqual((ticket['order_id'], ticket['style']), (order['order_id'], order['style']))
                self.assertEqual(self.w.claim(order, side)['ticket'], ticket)
        self.assertNotEqual(order['tickets']['left']['ticket_id'], order['tickets']['right']['ticket_id'])

    def test_claim_status(self):
        self.assertEqual(self.w.request('issuer', '/pair-orders/missing/claim', {'side': 'left'})[0], 404)
        order = self.w.issue()
        left = self.w.claim(order, 'left')
        self.w.reopen('issuer')
        self.assertEqual(self.w.claim(order, 'left'), left)
        self.assertEqual(self.w.count('issuer', 'claims'), 1)
        self.assertNotEqual(self.w.claim(order, 'right')['claim_id'], left['claim_id'])

    def test_claim_void(self):
        order = self.w.issue()
        path = f"/pair-orders/{order['order_id']}"
        voided = self.w.ok('issuer', path + '/void', {})
        self.assertEqual(self.w.ok('issuer', path + '/void', {}), voided)
        for side in ('left', 'right'):
            self.assertEqual(self.w.request('issuer', path + '/claim', {'side': side})[0], 409)
        for side, other in (('left', 'right'), ('right', 'left')):
            order = self.w.issue()
            first = self.w.claim(order, side)
            path = f"/pair-orders/{order['order_id']}"
            self.assertEqual(self.w.request('issuer', path + '/void', {})[0], 409)
            self.assertEqual(self.w.claim(order, side), first)
            self.assertEqual(self.w.claim(order, other)['ticket']['side'], other)
        self.assertEqual(self.w.count('issuer', 'voids'), 1)

    def test_claim_and_void_compete(self):
        order = self.w.issue()
        path = f"/pair-orders/{order['order_id']}"
        start = Barrier(2)

        def submit(action, body):
            start.wait(timeout=5)
            return self.w.request('issuer', path + action, body)[0]

        with ThreadPoolExecutor(max_workers=2) as pool:
            claim = pool.submit(submit, '/claim', {'side': 'left'})
            void = pool.submit(submit, '/void', {})
            outcome = (claim.result(), void.result())
        self.assertIn(outcome, ((200, 409), (409, 200)))
        right_status = self.w.request('issuer', path + '/claim', {'side': 'right'})[0]
        self.assertEqual(right_status, 200 if outcome[0] == 200 else 409)

    def test_wrong_counterpart(self):
        left = self.w.claim(self.w.issue(), 'left')
        self.assertEqual(self.w.request('right', '/bench/right/load', {'claim': left})[0], 409)
        self.assertEqual(self.w.request('right', '/bench/right/trial', {
            'claim_id': left['claim_id'], 'seam': [0, 5], 'press': [0, 5],
        })[0], 409)
        self.assertEqual(self.w.count('right', 'loaded'), 0)
        self.assertEqual(self.w.count('right', 'trials'), 0)

    def test_trial_misses_edge(self):
        claim = self.w.claim_and_load(self.w.issue(), 'left')
        failed = self.w.trial(claim, press=[90, 99])
        self.assertEqual(failed['press'], [90, 99])
        self.assertFalse(failed['passed'])
        status, _ = self.w.request('left', '/bench/left/make', self.w.make_payload(claim, failed))
        self.assertEqual(status, 409)
        self.assertEqual(self.w.count('left', 'receipts'), 0)
        self.assertEqual(self.w.count('left', 'trials'), 1)
        passed = self.w.trial(claim, press=[90, 100])
        self.assertTrue(passed['passed'])
        self.assertNotEqual(passed['trial_id'], failed['trial_id'])
        self.assertEqual(self.w.count('left', 'trials'), 2)
        self.assertEqual(self.w.make(claim, passed)['trial_id'], passed['trial_id'])

    def test_interval_bounds(self):
        claim = self.w.claim_and_load(self.w.issue(), 'left')
        for invalid in ([95, 95], [-1, 100], [95, 101], [False, 100], [95.0, 100], [100, 95]):
            with self.subTest(interval=invalid):
                self.assertEqual(self.w.request('left', '/bench/left/trial', {
                    'claim_id': claim['claim_id'], 'seam': [95, 100], 'press': invalid,
                })[0], 422)
        self.assertEqual(self.w.count('left', 'trials'), 0)
        self.assertFalse(self.w.trial(claim, seam=[94, 100], press=[90, 100])['passed'])
        self.assertTrue(self.w.trial(claim, seam=[95, 100], press=[95, 100])['passed'])

    def test_trial_binding(self):
        proof_id = self.w.proof()['proof_id']
        one = self.w.claim_and_load(self.w.issue(proof_id), 'left')
        two = self.w.claim_and_load(self.w.issue(proof_id), 'left')
        foreign = self.w.trial(two)
        failed = self.w.trial(one, press=[92, 99])
        for invalid in (foreign, failed, {'trial_id': 'missing'}):
            self.assertEqual(self.w.request('left', '/bench/left/make', self.w.make_payload(one, invalid))[0], 409)
        self.assertEqual(self.w.count('left', 'receipts'), 0)
        corrected = self.w.trial(one)
        self.assertEqual(self.w.make(one, corrected)['trial_id'], corrected['trial_id'])

    def test_make_replay(self):
        claim = self.w.claim_and_load(self.w.issue(), 'left')
        first, second = self.w.trial(claim), self.w.trial(claim)
        original = self.w.make(claim, first)
        self.w.reopen('left')
        self.assertEqual(self.w.make(claim, first), original)
        for changed in (self.w.make_payload(claim, second), self.w.make_payload(claim, first, 'make-2')):
            self.assertEqual(self.w.request('left', '/bench/left/make', changed)[0], 409)
        self.assertEqual(self.w.count('left', 'receipts'), 1)
        archived = self.w.ok('left', '/bench/left/receipts/' + original['receipt_id'])
        self.assertEqual(archived['receipt'], original)
        self.assertEqual(archived['loaded']['ticket'], claim['ticket'])

    def test_request_competition(self):
        claim = self.w.claim_and_load(self.w.issue(), 'left')
        trial = self.w.trial(claim)
        start = Barrier(2)

        def submit(number):
            start.wait(timeout=5)
            return self.w.request('left', '/bench/left/make', self.w.make_payload(claim, trial, number))

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, ('press-one', 'press-two')))
        self.assertEqual(sorted(status for status, _ in results), [200, 409])
        winner = next(result for status, result in results if status == 200)
        self.assertEqual(self.w.count('left', 'receipts'), 1)
        self.assertEqual(self.w.make(claim, trial, winner['request_id']), winner)
        another = self.w.claim_and_load(self.w.issue(), 'left')
        next_receipt = self.w.make(another, self.w.trial(another), winner['request_id'])
        self.assertNotEqual(next_receipt['receipt_id'], winner['receipt_id'])

    def test_load_rejects_changed_snapshot(self):
        claim = self.w.claim(self.w.issue(), 'left')
        altered = deepcopy(claim)
        altered['ticket']['seam'] = [94, 100]
        self.assertEqual(self.w.request('left', '/bench/left/load', {'claim': altered})[0], 409)
        self.assertEqual(self.w.count('left', 'loaded'), 0)
        self.assertEqual(self.w.load(claim)['ticket'], claim['ticket'])
