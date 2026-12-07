import unittest

from .fixture import WorkshopFixture, day_input


class ProofTests(unittest.TestCase):
    def setUp(self):
        self.w = self.enterContext(WorkshopFixture())

    def test_reverse_feed(self):
        proof = self.w.proof()
        left, right = (proof['pages'][side] for side in ('left', 'right'))
        self.assertEqual(left['print_x'], 90)
        self.assertEqual(left['print_span'], [35, 85])
        self.assertEqual(left['fits']['A']['seam'], [95, 100])
        self.assertEqual(left['fits']['A']['clearance'], 5)
        self.assertEqual(right['fits']['A']['seam'], [0, 5])
        self.assertEqual(right['fits']['A']['clearance'], 20)
        self.assertEqual(left['fits']['B']['clearance'], 4)
        self.assertEqual(left['available_styles'], ['A'])
        self.assertEqual(proof['common_styles'], ['A'])
        self.assertEqual(self.w.ok('issuer', '/proofs/' + proof['proof_id']), proof)

    def test_unknown_edition(self):
        self.assertEqual(self.w.request('issuer', '/proofs', {'edition_id': 'missing'})[0], 404)
        self.assertEqual(self.w.request('issuer', '/proofs/missing')[0], 404)
        self.assertEqual(self.w.count('issuer', 'proofs'), 0)

    def test_edition_errors(self):
        missing, repeated, wrong_map, unknown, beyond, bad_direction, bad_span = [day_input() for _ in range(7)]
        missing['pages'].pop()
        repeated['pages'][1]['side'] = 'left'
        wrong_map['pages'][1]['map_id'] = 'different'
        unknown['profile_names'].append('not-issued')
        beyond['pages'][1]['print_x'] = 121
        bad_direction['pages'][0]['direction'] = 'sideways'
        bad_span['pages'][0]['print_span'] = [65, 15]
        for body in (missing, repeated, wrong_map, unknown, beyond, bad_direction, bad_span):
            with self.subTest(body=body):
                self.assertEqual(self.w.request('issuer', '/editions', body)[0], 422)
        self.assertEqual(self.w.count('issuer', 'editions'), 0)
        self.assertEqual(self.w.edition()['map_id'], 'river-walk')

    def test_frozen_profile(self):
        old = self.w.edition()
        self.w.ok('issuer', '/profiles', {'name': 'A', 'overlap': 7, 'margin': 5}, status=201)
        newer = self.w.edition()
        self.w.reopen('issuer')
        old_fit = self.w.proof(old['edition_id'])['pages']['left']['fits']['A']
        new_fit = self.w.proof(newer['edition_id'])['pages']['left']['fits']['A']
        self.assertEqual((old_fit['profile']['revision'], old_fit['profile']['overlap']), (1, 5))
        self.assertEqual((old_fit['seam'], old_fit['clearance'], old_fit['available']), ([95, 100], 5, True))
        self.assertEqual((new_fit['profile']['revision'], new_fit['profile']['overlap']), (2, 7))
        self.assertEqual((new_fit['seam'], new_fit['clearance'], new_fit['available']), ([93, 100], 3, False))

    def test_boundary_and_empty(self):
        regular = self.w.proof()
        left = regular['pages']['left']['fits']
        self.assertTrue(left['A']['available'])
        self.assertIsNone(left['A']['reason'])
        self.assertEqual(left['B']['reason'], {
            'code': 'insufficient_margin', 'side': 'left', 'actual': 4, 'required': 5,
        })
        self.w.ok('issuer', '/profiles', {'name': 'wide', 'overlap': 121, 'margin': 0}, status=201)
        body = day_input()
        body['pages'][1]['print_x'] = 4
        body['profile_names'].append('wide')
        empty = self.w.proof(self.w.edition(body)['edition_id'])
        self.assertEqual(empty['common_styles'], [])
        right = empty['pages']['right']
        self.assertEqual(right['available_styles'], [])
        self.assertEqual(right['fits']['A']['reason']['code'], 'print_collision')
        self.assertEqual(right['fits']['wide']['reason']['code'], 'outside_paper')
        self.assertEqual(self.w.ok('issuer', '/proofs/' + empty['proof_id']), empty)

    def test_install_defaults(self):
        old = self.w.edition()
        self.w.ok('issuer', '/profiles', {'name': 'A', 'overlap': 7, 'margin': 5}, status=201)
        custom = self.w.ok('issuer', '/profiles', {'name': 'C', 'overlap': 4, 'margin': 5}, status=201)
        for _ in range(2):
            self.w.reopen('issuer')
        body = day_input()
        body['profile_names'].append('C')
        new = self.w.edition(body)
        self.assertEqual(new['profiles']['C'], custom)
        self.assertEqual(new['profiles']['A'], {'name': 'A', 'revision': 2, 'overlap': 7, 'margin': 5})
        self.assertEqual(new['profiles']['B']['revision'], 1)
        old_proof = self.w.proof(old['edition_id'])
        new_proof = self.w.proof(new['edition_id'])
        self.assertEqual(old_proof['common_styles'], ['A'])
        self.assertEqual(new_proof['common_styles'], ['C'])
