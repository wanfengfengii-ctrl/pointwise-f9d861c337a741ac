import unittest

from demo import run_demo
from .fixture import WorkshopFixture


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.w = self.enterContext(WorkshopFixture())

    def test_offline_fixed(self):
        record = run_demo(self.w)
        self.assertEqual(record['case_id'], 'v6.offline_fixed')
        self.assertEqual(record['downstream_actual']['width'], 215)
        self.assertEqual(self.w.count('left', 'receipts'), 1)
        self.assertEqual(self.w.count('right', 'receipts'), 1)
        self.assertEqual(self.w.count('joins', 'joins'), 1)

    def test_claim_load_recovery(self):
        order = self.w.issue()
        claim = self.w.claim(order, 'left')
        self.assertEqual(self.w.count('left', 'loaded'), 0)
        self.w.reopen('issuer')
        self.assertEqual(self.w.claim(order, 'left'), claim)
        original = self.w.load(claim)
        self.w.reopen('left')
        self.assertEqual(self.w.load(claim), original)
        self.assertEqual(self.w.count('issuer', 'claims'), 1)
        self.assertEqual(self.w.count('left', 'loaded'), 1)
        self.assertEqual(self.w.count('right', 'loaded'), 0)
        completed = self.w.make(claim, self.w.trial(claim))
        self.assertEqual(completed['claim_id'], claim['claim_id'])
