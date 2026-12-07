from contextlib import closing
import json
from pathlib import Path
from queue import Queue
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from app.workshop import build_workshop


SAMPLE = Path(__file__).resolve().parents[1] / 'samples' / 'day.json'
SIDES = ('left', 'right')
ROLES = ('issuer', *SIDES, 'joins')


def day_input():
    return json.loads(SAMPLE.read_text(encoding='utf-8'))


class WorkshopFixture:
    def __enter__(self):
        self.directory = TemporaryDirectory(prefix='foldout-')
        self.paths = {role: Path(self.directory.name) / f'{role}.sqlite3' for role in ROLES}
        self.ports, self.running = {}, {}
        self.signals = Queue()
        try:
            for role in ROLES:
                self.start(role)
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_):
        try:
            for role in reversed(ROLES):
                if role in self.running:
                    self.stop(role)
        finally:
            self.directory.cleanup()

    def url(self, role):
        return f'http://127.0.0.1:{self.ports[role]}'

    def start(self, role):
        if role in self.running:
            raise RuntimeError(f'{role} is already running')
        urls = {side: self.url(side) for side in SIDES} if role == 'joins' else None
        preferred = self.ports.get(role, 0)
        server = build_workshop(
            role, self.paths[role], port=preferred, claim_key='foldout-test-fixture', archive_urls=urls,
        )
        self.ports[role] = server.server_port
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        thread.start()
        self.running[role] = (server, thread)

    def stop(self, role):
        server, thread = self.running.pop(role)
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
        if thread.is_alive():
            raise RuntimeError(f'{role} did not stop')

    def reopen(self, role):
        self.stop(role)
        self.start(role)

    def send_bit(self, order_id, bit):
        if not isinstance(order_id, str) or not order_id or type(bit) is not int or bit not in (0, 1):
            raise ValueError('The link carries an order identifier and one bit')
        self.signals.put((order_id, bit))

    def receive_bit(self):
        order_id, bit = self.signals.get_nowait()
        return {'order_id': order_id, 'bit': bit}

    def request(self, role, path, body=None, *, discard=False):
        data = None if body is None else json.dumps(body).encode('utf-8')
        request = Request(self.url(role) + path, data=data, headers={'Content-Type': 'application/json'})
        try:
            response = build_opener(ProxyHandler({})).open(request, timeout=10)
        except HTTPError as error:
            response = error
        with response:
            if discard:
                return response.code, None
            return response.code, json.load(response)

    def ok(self, role, path, body=None, *, status=200):
        actual, result = self.request(role, path, body)
        if actual != status:
            raise AssertionError(f'{role} {path} expected {status}, got {actual}: {result}')
        return result

    def count(self, role, table):
        if table not in {'editions', 'proofs', 'orders', 'tickets', 'claims', 'voids', 'loaded', 'trials', 'receipts', 'joins'}:
            raise ValueError('Unknown fixture table')
        with closing(sqlite3.connect(self.paths[role].as_uri() + '?mode=ro', uri=True)) as connection:
            return connection.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]

    def edition(self, data=None):
        return self.ok('issuer', '/editions', day_input() if data is None else data, status=201)

    def proof(self, edition_id=None):
        if edition_id is None:
            edition_id = self.edition()['edition_id']
        return self.ok('issuer', '/proofs', {'edition_id': edition_id}, status=201)

    def issue(self, proof_id=None, style='A'):
        if proof_id is None:
            proof_id = self.proof()['proof_id']
        return self.ok('issuer', '/pair-orders', {'proof_id': proof_id, 'style': style}, status=201)

    def claim(self, order, side):
        return self.ok('issuer', f"/pair-orders/{order['order_id']}/claim", {'side': side})

    def load(self, claim):
        side = claim['ticket']['side']
        return self.ok(side, f'/bench/{side}/load', {'claim': claim})

    def claim_and_load(self, order, side):
        claim = self.claim(order, side)
        self.load(claim)
        return claim

    def trial(self, claim, *, seam=None, press=None):
        ticket = claim['ticket']
        side = ticket['side']
        return self.ok(side, f'/bench/{side}/trial', {
            'claim_id': claim['claim_id'], 'seam': ticket['seam'] if seam is None else seam,
            'press': ticket['seam'] if press is None else press,
        }, status=201)

    def make_payload(self, claim, trial, request_id='make-1'):
        return {'ticket_id': claim['ticket']['ticket_id'], 'trial_id': trial['trial_id'], 'request_id': request_id}

    def make(self, claim, trial, request_id='make-1'):
        side = claim['ticket']['side']
        return self.ok(side, f'/bench/{side}/make', self.make_payload(claim, trial, request_id))

    def make_pair(self, order):
        receipts = []
        for side in SIDES:
            claim = self.claim_and_load(order, side)
            receipts.append(self.make(claim, self.trial(claim)))
        return receipts

    def join(self, order, receipts):
        return self.ok('joins', '/joins', {'order_id': order['order_id'], 'receipts': receipts})
