import argparse
from contextlib import closing, contextmanager
from dataclasses import asdict
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sqlite3
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlsplit
from urllib.request import ProxyHandler, build_opener

from app.bench.load import BenchTicketConflict, load_claim, resolve_loaded_ticket
from app.bench.make import MakeConflict, make_fixed
from app.bench.receipts import ReceiptReplayConflict, get_receipt
from app.bench.store import BenchStore
from app.bench.trial import InvalidTrialInterval, record_trial
from app.bench.custody import (
    CustodyActionConflict,
    UnknownCustodyReceipt,
    apply_custody_action,
    custody_view,
    install_bench_custody,
)
from app.custody.original import CustodyInputError, CustodyOriginalError
from app.custody import policy as custody_policy
from app.joins.evidence import JoinEvidenceConflict
from app.joins.finalize import finalize_join, install_joins
from app.joins.read import UnknownJoin, read_join
from app.joins.custody import (
    CustodyConflict,
    CustodyPending,
    UnknownCustodyOrder,
    get_order_status,
    install_intake_custody,
    stop_order,
)
from app.orders.claim import Claim, ClaimConflict, UnknownOrder, claim_ticket
from app.orders.counterparts import Ticket
from app.orders.issue import IssueConflict, issue_fixed_order
from app.orders.repository import OrderStore
from app.orders.void import VoidConflict, void_order
from app.proof.releases import UnknownEdition, UnknownProof, create_proof, get_proof, install_proofs
from app.spec.editions import EditionInputError, publish_edition
from app.spec.references import SIDES
from app.spec.repository import CatalogStore


class Database:
    def __init__(self, path):
        self.path = str(path)

    @contextmanager
    def _transaction(self, begin):
        with closing(sqlite3.connect(self.path, timeout=8, isolation_level=None)) as connection:
            connection.execute('PRAGMA foreign_keys = ON')
            with connection:
                connection.execute(begin)
                yield connection

    def read(self):
        return self._transaction('BEGIN')

    def write(self):
        return self._transaction('BEGIN IMMEDIATE')

    def initialize(self, *statements):
        with self.write() as connection:
            for statement in statements:
                connection.execute(statement)


class InputError(ValueError):
    pass


class NoRoute(LookupError):
    pass


class UnknownReceipt(LookupError):
    pass


class ArchiveUnavailable(RuntimeError):
    pass


ERRORS = (
    ((InputError, EditionInputError, InvalidTrialInterval, CustodyInputError), 422, 'invalid_input'),
    ((NoRoute, UnknownEdition, UnknownProof, UnknownOrder, UnknownReceipt, UnknownJoin,
      UnknownCustodyReceipt, UnknownCustodyOrder), 404, 'not_found'),
    ((IssueConflict, ClaimConflict, VoidConflict, BenchTicketConflict, MakeConflict,
      ReceiptReplayConflict, JoinEvidenceConflict,
      CustodyActionConflict, CustodyConflict, CustodyOriginalError), 409, 'conflict'),
    ((CustodyPending,), 202, 'pending_review'),
    ((ArchiveUnavailable,), 503, 'archive_unavailable'),
)
HANDLED_ERRORS = tuple(error for group, _, _ in ERRORS for error in group)


def _fields(body, *required, optional=()):
    if not set(required) <= body.keys() or not body.keys() <= (set(required) | set(optional)):
        raise InputError('Expected fields: ' + ', '.join(required))


def _text(body, field):
    value = body[field]
    if not isinstance(value, str) or not value.strip():
        raise InputError(f'{field} must be a nonempty string')
    return value


def _seal(claim, claim_key):
    payload = json.dumps(claim, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hmac.digest(claim_key, payload, 'sha256').hex()


class Issuer:
    def __init__(self, database, claim_key):
        self.database = database
        self.claim_key = claim_key
        self.catalog = CatalogStore(database)
        self.catalog.install_defaults()
        install_proofs(database)
        self.orders = OrderStore(database)

    def dispatch(self, method, path, body):
        if method == 'GET' and path == ('join-custody',):
            return 200, {'commit_at': custody_policy.COMMIT_AT}
        match method, path:
            case 'POST', ('profiles',):
                try:
                    return 201, asdict(self.catalog.put_profile(body))
                except ValueError as error:
                    raise InputError(str(error)) from error
            case 'POST', ('editions',):
                _fields(body, 'pages', 'profile_names')
                return 201, asdict(publish_edition(self.catalog, body['pages'], body['profile_names']))
            case 'POST', ('proofs',):
                _fields(body, 'edition_id')
                return 201, create_proof(self.catalog, _text(body, 'edition_id')).snapshot()
            case 'GET', ('proofs', proof_id):
                return 200, get_proof(self.database, proof_id).snapshot()
            case 'POST', ('pair-orders',):
                _fields(body, 'proof_id', 'style', optional=('custody',))
                custody = body.get('custody', False)
                if not isinstance(custody, bool):
                    raise InputError('custody must be a boolean when provided')
                return 201, issue_fixed_order(
                    self.orders, _text(body, 'proof_id'), _text(body, 'style'), custody=custody,
                )
            case 'POST', ('pair-orders', order_id, 'claim'):
                _fields(body, 'side')
                side = _text(body, 'side')
                if side not in SIDES:
                    raise InputError('side must be left or right')
                claim = asdict(claim_ticket(self.orders, order_id, side))
                return 200, {**claim, 'seal': _seal(claim, self.claim_key)}
            case 'POST', ('pair-orders', order_id, 'void'):
                _fields(body)
                return 200, asdict(void_order(self.orders, order_id))
        raise NoRoute('Unknown issuer route')


class Bench:
    def __init__(self, database, side, claim_key):
        self.store = BenchStore(database, side)
        install_bench_custody(database)
        self.claim_key = claim_key

    def _checked_claim(self, envelope):
        if not isinstance(envelope, dict) or envelope.keys() != {'claim_id', 'ticket', 'seal'}:
            raise BenchTicketConflict('A sealed claim is required')
        value = {'claim_id': envelope['claim_id'], 'ticket': envelope['ticket']}
        seal = envelope['seal']
        if not isinstance(seal, str) or not hmac.compare_digest(
            seal.encode('utf-8'), _seal(value, self.claim_key).encode('ascii'),
        ):
            raise BenchTicketConflict('Claim seal does not match the supplied construction basis')
        return Claim(value['claim_id'], Ticket(**value['ticket']))

    def dispatch(self, method, path, body):
        if method == 'GET' and path == ('join-custody',):
            return 200, {'commit_at': custody_policy.COMMIT_AT}
        if len(path) < 3 or path[:2] != ('bench', self.store.side):
            if len(path) >= 3 and path[0] == 'bench' and path[1] in SIDES:
                raise BenchTicketConflict('Request belongs to the other bench')
            raise NoRoute('Unknown bench route')
        match method, path[2:]:
            case 'POST', ('load',):
                _fields(body, 'claim')
                return 200, asdict(load_claim(self.store, self._checked_claim(body['claim'])))
            case 'POST', ('trial',):
                _fields(body, 'claim_id', 'seam', 'press')
                return 201, asdict(record_trial(self.store, _text(body, 'claim_id'), body['seam'], body['press']))
            case 'POST', ('make',):
                _fields(body, 'ticket_id', 'trial_id', 'request_id')
                return 200, asdict(make_fixed(
                    self.store, _text(body, 'ticket_id'), _text(body, 'trial_id'), _text(body, 'request_id'),
                ))
            case 'GET', ('receipts', receipt_id):
                receipt = get_receipt(self.store, receipt_id)
                if receipt is None:
                    raise UnknownReceipt('Receipt does not exist')
                basis = resolve_loaded_ticket(self.store, receipt.ticket_id)
                return 200, {'receipt': asdict(receipt), 'loaded': asdict(basis)}
            case 'POST', ('custody',):
                return 200, apply_custody_action(self.store.database, self.store.side, self.claim_key, body)
            case 'GET', ('custody', receipt_id):
                return 200, custody_view(self.store.database, self.store.side, receipt_id)
        raise NoRoute('Unknown bench route')


class Intake:
    def __init__(self, database, archive_urls, claim_key=None):
        self.database = database
        self.archive_urls = archive_urls
        self.claim_key = claim_key
        install_joins(database)
        install_intake_custody(database)

    def _archive(self, side, receipt_id):
        base = self.archive_urls[side].rstrip('/')
        url = f'{base}/bench/{side}/receipts/{quote(receipt_id, safe="")}'
        try:
            with build_opener(ProxyHandler({})).open(url, timeout=4) as response:
                return json.load(response)
        except HTTPError as error:
            with error:
                if error.code == 404:
                    return None
            raise ArchiveUnavailable(f'{side} bench archive could not supply its original') from error
        except (URLError, TimeoutError, OSError, ValueError) as error:
            raise ArchiveUnavailable(f'{side} bench archive could not supply its original') from error

    def _custody_archive(self, side, receipt_id):
        base = self.archive_urls[side].rstrip('/')
        url = f'{base}/bench/{side}/custody/{quote(receipt_id, safe="")}'
        try:
            with build_opener(ProxyHandler({})).open(url, timeout=4) as response:
                return json.load(response)
        except HTTPError as error:
            with error:
                if error.code == 404:
                    return None
            raise ArchiveUnavailable(f'{side} bench custody archive could not supply its originals') from error
        except (URLError, TimeoutError, OSError, ValueError) as error:
            raise ArchiveUnavailable(f'{side} bench custody archive could not supply its originals') from error

    def _custody_key(self):
        if not isinstance(self.claim_key, str) or not self.claim_key:
            raise InputError('Custody processing requires the shared studio claim key')
        return self.claim_key

    def dispatch(self, method, path, body):
        match method, path:
            case 'POST', ('joins',):
                _fields(body, 'order_id', optional=('receipts', 'protections'))
                protections = body.get('protections')
                if protections is not None and not isinstance(protections, list):
                    raise InputError('protections must be an array of two original objects')
                joined = finalize_join(
                    self.database, _text(body, 'order_id'), body.get('receipts'), self._archive,
                    protections=protections, custody_archive=self._custody_archive,
                    claim_key=self.claim_key,
                )
                return 200, asdict(joined)
            case 'GET', ('joins', join_id):
                return 200, read_join(self.database, join_id)
            case 'GET', ('joins', 'orders', order_id):
                return 200, get_order_status(self.database, order_id)
            case 'POST', ('joins', order_id, 'stop'):
                _fields(body, 'request_id', optional=('evidence',))
                return 200, stop_order(self.database, self._custody_key(), order_id, body)
            case 'GET', ('join-custody',):
                return 200, {'commit_at': custody_policy.COMMIT_AT}
        raise NoRoute('Unknown intake route')


class WorkshopHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self._handle()

    def do_POST(self):
        self._handle()

    def _body(self):
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size <= 0:
                raise ValueError('Missing request body')
            body = json.loads(self.rfile.read(size))
        except (ValueError, UnicodeError) as error:
            raise InputError('A JSON object body is required') from error
        if not isinstance(body, dict):
            raise InputError('A JSON object body is required')
        return body

    def _handle(self):
        try:
            path = tuple(unquote(segment) for segment in urlsplit(self.path).path.split('/')[1:])
            body = self._body() if self.command == 'POST' else {}
            status, payload = self.server.dispatch(self.command, path, body)
        except HANDLED_ERRORS as error:
            for kinds, status, code in ERRORS:
                if isinstance(error, kinds):
                    if isinstance(error, CustodyPending):
                        status = 202
                        payload = error.body
                    else:
                        payload = {'error': code, 'message': str(error)}
                        if isinstance(error, IssueConflict):
                            payload['details'] = error.details
                    break
        except Exception as error:  # keep the HTTP contract on an unexpected failure
            status = 500
            payload = {'error': 'internal_error', 'message': str(error)}
        data = json.dumps(payload, ensure_ascii=True, allow_nan=False).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            return


def build_workshop(role, database_path, *, port=0, claim_key=None, archive_urls=None):
    database = Database(database_path)
    if role == 'joins':
        if not archive_urls or archive_urls.keys() != set(SIDES) or not all(archive_urls.values()):
            raise ValueError('Intake needs the left and right archive URLs')
        application = Intake(database, archive_urls, claim_key=claim_key)
    elif role == 'issuer' or role in SIDES:
        if not isinstance(claim_key, str) or not claim_key:
            raise ValueError('Issuer and benches need the same nonempty claim key')
        key = claim_key.encode('utf-8')
        application = Issuer(database, key) if role == 'issuer' else Bench(database, role, key)
    else:
        raise ValueError('Unknown workshop role')
    server = ThreadingHTTPServer(('127.0.0.1', port), WorkshopHandler)
    server.dispatch = application.dispatch
    return server


def run_workshop(argv=None):
    parser = argparse.ArgumentParser(description='Run one loopback foldout workshop service')
    parser.add_argument('role', choices=('issuer', *SIDES, 'joins'))
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--claim-key')
    parser.add_argument('--left-url')
    parser.add_argument('--right-url')
    args = parser.parse_args(argv)
    try:
        server = build_workshop(
            args.role, args.db, port=args.port, claim_key=args.claim_key,
            archive_urls={'left': args.left_url, 'right': args.right_url},
        )
    except ValueError as error:
        parser.error(str(error))
    with server:
        print(f'{args.role} listening at http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    run_workshop()
