import json

from tests.fixture import WorkshopFixture, day_input


def _expect(actual, expected, step):
    if actual != expected:
        raise AssertionError(f'{step}: expected {expected!r}, got {actual!r}')


def run_demo(workshop):
    source = day_input()
    edition = workshop.edition(source)
    proof = workshop.proof(edition['edition_id'])
    order = workshop.issue(proof['proof_id'])
    left_page = proof['pages']['left']
    actual = {
        'left_print_x': left_page['print_x'], 'left_print_span': left_page['print_span'],
        'left_clearances': {name: row['clearance'] for name, row in left_page['fits'].items()},
        'common_styles': proof['common_styles'],
    }
    expected = {'left_print_x': 90, 'left_print_span': [35, 85], 'left_clearances': {'A': 5, 'B': 4}, 'common_styles': ['A']}
    _expect(actual, expected, 'frozen proof')
    left = workshop.claim_and_load(order, 'left')
    right = workshop.claim_and_load(order, 'right')
    workshop.stop('issuer')
    left_trial = workshop.trial(left)
    right_trial = workshop.trial(right)
    _expect((left_trial['passed'], right_trial['passed']), (True, True), 'edge coverage on both benches')
    payload = workshop.make_payload(left, left_trial, 'day-left')
    status, discarded = workshop.request('left', '/bench/left/make', payload, discard=True)
    _expect((status, discarded), (200, None), 'committed response discarded by the client')
    workshop.reopen('left')
    left_receipt = workshop.make(left, left_trial, 'day-left')
    _expect(left_receipt['trial_id'], left_trial['trial_id'], 'left replay trial')
    _expect(workshop.count('left', 'receipts'), 1, 'left first receipt count')
    right_receipt = workshop.make(right, right_trial, 'day-right')
    joined = workshop.join(order, [right_receipt, left_receipt])
    workshop.reopen('joins')
    reread = workshop.ok('joins', '/joins/' + joined['join_id'])
    _expect(reread, joined, 'frozen join readback')
    _expect(reread['receipts'], {'left': left_receipt, 'right': right_receipt}, 'original receipt pair')
    downstream = {
        'style': reread['style']['name'], 'width': reread['width'],
        'left_style': left_receipt['style']['name'], 'right_style': right_receipt['style']['name'],
    }
    downstream_expected = {'style': 'A', 'width': 215, 'left_style': 'A', 'right_style': 'A'}
    _expect(downstream, downstream_expected, 'placed foldout')
    return {
        'case_id': 'v6.offline_fixed',
        'input': {**source, 'profiles': edition['profiles'], 'selected_style': 'A'},
        'expected': expected, 'actual': actual,
        'downstream_expected': downstream_expected, 'downstream_actual': downstream,
        'code_paths': [
            'app/proof/coordinates.py', 'app/proof/fit.py', 'app/orders/issue.py',
            'app/bench/trial.py', 'app/bench/make.py', 'app/joins/evidence.py', 'app/joins/measure.py',
        ],
        'oracle': 'Hand calculation in original millimeters: 100−10=90, [100−65,100−15]=[35,85], '
                  '100−5−90=5, 100−6−90=4, 120 mm right stock and one 5 mm overlap give 215 mm.',
    }


def run_custody_demo(workshop):
    """Run the published day custody scenarios and return their business records."""
    from custody_checks import completed, cutoff, refusal

    return [refusal(workshop), cutoff(workshop), completed(workshop)]


def main():
    with WorkshopFixture() as workshop:
        record = run_demo(workshop)
    print('POINTWISE_SCENARIO ' + json.dumps(record, ensure_ascii=False, sort_keys=True))
    with WorkshopFixture() as custody_workshop:
        custody_records = run_custody_demo(custody_workshop)
    for custody_record in custody_records:
        print('POINTWISE_SCENARIO ' + json.dumps(custody_record, ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    main()
