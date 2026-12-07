from copy import deepcopy
import unittest

from .fixture import WorkshopFixture, day_input


class JoinTests(unittest.TestCase):
    def setUp(self):
        self.w = self.enterContext(WorkshopFixture())

    def test_foreign_receipt(self):
        proof = self.w.proof()
        first, second = (self.w.issue(proof['proof_id']) for _ in range(2))
        left, right = self.w.make_pair(first)
        other_left, other_right = self.w.make_pair(second)
        self.assertEqual(self.w.request('joins', '/joins', {
            'order_id': first['order_id'], 'receipts': [left, other_right],
        })[0], 409)
        self.assertEqual(self.w.count('joins', 'joins'), 0)
        one = self.w.join(first, [left, right])
        two = self.w.join(second, [other_left, other_right])
        self.assertNotEqual(one['join_id'], two['join_id'])
        self.assertEqual(one['receipts'], {'left': left, 'right': right})
        self.assertEqual(two['receipts'], {'left': other_left, 'right': other_right})

    def test_evidence_errors(self):
        order = self.w.issue()
        left, right = self.w.make_pair(order)
        altered = deepcopy(right)
        altered['style']['overlap'] = 6
        missing = {**right, 'receipt_id': 'never-issued'}
        for receipts in ([], [left], [left, left], [left, missing], [left, altered], [left, right['receipt_id']]):
            with self.subTest(receipts=receipts):
                self.assertEqual(self.w.request('joins', '/joins', {
                    'order_id': order['order_id'], 'receipts': receipts,
                })[0], 409)
        self.assertEqual(self.w.request('joins', '/joins', {'order_id': order['order_id']})[0], 409)
        self.assertEqual(self.w.count('joins', 'joins'), 0)
        self.assertEqual(self.w.join(order, [right, left])['width'], 215)

    def test_join_replay(self):
        order = self.w.issue()
        left, right = self.w.make_pair(order)
        original = self.w.join(order, [left, right])
        self.assertEqual(original['measurement'], {'left_width': 100, 'right_width': 120, 'overlap': 5, 'width': 215})
        self.w.stop('left')
        self.w.stop('right')
        self.w.reopen('joins')
        self.assertEqual(self.w.join(order, [right, left]), original)
        self.assertEqual(self.w.ok('joins', '/joins/' + original['join_id']), original)
        self.assertEqual(self.w.count('joins', 'joins'), 1)

    def test_join_frozen(self):
        first_order = self.w.issue()
        left, right = self.w.make_pair(first_order)
        original = self.w.join(first_order, [left, right])
        self.assertEqual((original['width'], original['style']['overlap']), (215, 5))
        self.w.ok('issuer', '/profiles', {'name': 'A', 'overlap': 7, 'margin': 5}, status=201)
        body = day_input()
        body['pages'][0]['print_x'] = 20
        body['pages'][1]['width'] = 126
        new_edition = self.w.edition(body)
        second_order = self.w.issue(self.w.proof(new_edition['edition_id'])['proof_id'])
        new_left, new_right = self.w.make_pair(second_order)
        revised = self.w.join(second_order, [new_left, new_right])
        self.assertEqual(revised['map_id'], original['map_id'])
        self.assertEqual((revised['width'], revised['style']['overlap']), (219, 7))
        self.assertNotEqual(original['join_id'], revised['join_id'])
        self.w.reopen('joins')
        old_read = self.w.ok('joins', '/joins/' + original['join_id'])
        new_read = self.w.ok('joins', '/joins/' + revised['join_id'])
        self.assertEqual(old_read, original)
        self.assertEqual(old_read['receipts'], {'left': left, 'right': right})
        self.assertEqual(new_read, revised)
        self.assertEqual(new_read['receipts'], {'left': new_left, 'right': new_right})

    def test_unknown_join(self):
        self.assertEqual(self.w.request('joins', '/joins/missing')[0], 404)
        self.assertEqual(self.w.count('joins', 'joins'), 0)
