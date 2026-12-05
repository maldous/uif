"""Bounded typed App Server protocol for one guarded no-write review turn.

The privileged helper creates the namespace, privilege drop and App Server
process. This module only speaks the sealed protocol over already-private
stdin/stdout pipes. It cannot select a host App Server or turn exit status
into a verdict.
"""

import argparse
import os
from pathlib import Path
import re
import select
import stat
import subprocess
import sys
import time
import uuid

from ..handoff_store import Hold, decode, require, wire

_SCHEMA = 'uif.ordinary-guarded-stock-turn/1'
_BOUND_SCHEMA = 'uif.ordinary-guarded-stock-turn/2'
NATIVE_REVIEW_TURN = 'uif.ordinary-guarded-stock-turn/3'
_CALLBACK_SCHEMA = 'uif.ordinary-guarded-stock-decision/1'
_BOUND_CALLBACK_SCHEMA = 'uif.ordinary-guarded-stock-decision/2'
NATIVE_REVIEW_EVENT = 'uif.ordinary-guarded-stock-report/1'
_OUTPUT_SCHEMA = {'type':'object', 'additionalProperties':False,
                  'required':['accepted'], 'properties':{'accepted':{'type':'boolean'}}}
_LIMIT = 64 * 1024
_DECISION_LIMIT = 4096
NATIVE_REPORT_LIMIT = 12 * 1024


def check_native_review_binding(binding):
    require(type(binding) is dict and binding.keys() == {'request_sha256', 'candidate'}
            and type(binding['request_sha256']) is str
            and re.fullmatch(r'[0-9a-f]{64}', binding['request_sha256'])
            and type(binding['candidate']) is str
            and re.fullmatch(r'[0-9a-f]{40}', binding['candidate']),
            'ordinary_guarded_stock_child_native_binding')


def check_native_report(report, candidate):
    require(type(report) is dict and len(wire(report)) <= NATIVE_REPORT_LIMIT
            and report.get('verdict') in ('approve', 'blocked')
            and type(report.get('summary')) is str and bool(report['summary'].strip())
            and type(report.get('routing')) is dict and report['routing'].get('candidate') == candidate,
            'ordinary_guarded_stock_child_native_report')
    if report['verdict'] == 'approve':
        claims = report.get('claims')
        require(type(claims) is list and bool(claims)
                and all(type(claim) is dict and all(type(claim.get(key)) is str and claim[key].strip()
                        for key in ('claim', 'evidence', 'source')) for claim in claims),
                'ordinary_guarded_stock_child_native_report_claims')


def _path(value):
    require(type(value) is str and Path(value).is_absolute() and value != '/'
            and '..' not in Path(value).parts, 'ordinary_guarded_stock_child_path')
    return Path(value)


def _request(raw, *, callback_root=None):
    value = decode(raw, limit=_LIMIT)
    fields = {
        'schema', 'request_sha256', 'prompt', 'model', 'effort', 'workspace', 'codex_home',
        'callback_path', 'timeout_seconds', 'expected_user_id', 'expected_plan_type'}
    schema = value.get('schema')
    if schema in (_BOUND_SCHEMA, NATIVE_REVIEW_TURN):
        fields.add('evaluation_sha256')
    if schema == NATIVE_REVIEW_TURN:
        fields.add('native_review')
    require(set(value) == fields and raw == wire(value)
            and schema in (_SCHEMA, _BOUND_SCHEMA, NATIVE_REVIEW_TURN),
            'ordinary_guarded_stock_child_request')
    if schema == NATIVE_REVIEW_TURN:
        check_native_review_binding(value['native_review'])
    pins = [value['request_sha256']]
    if schema in (_BOUND_SCHEMA, NATIVE_REVIEW_TURN):
        pins.append(value['evaluation_sha256'])
    require(all(type(pin) is str and len(pin) == 64 and all(c in '0123456789abcdef' for c in pin)
                for pin in pins) and type(value['prompt']) is str
            and bool(value['prompt'].strip()) and all(type(value[key]) is str and value[key]
            for key in ('model', 'effort', 'expected_user_id', 'expected_plan_type'))
            and type(value['timeout_seconds']) is int and 1 <= value['timeout_seconds'] <= 600,
            'ordinary_guarded_stock_child_request')
    require(value['expected_plan_type'].lower() not in {'free', 'unknown', 'none'},
            'ordinary_guarded_stock_child_paid_entitlement')
    value['workspace'], value['codex_home'], value['callback_path'] = (
        _path(value['workspace']), _path(value['codex_home']), _path(value['callback_path']))
    if callback_root is None:
        require(value['callback_path'].parent.is_relative_to(value['codex_home'].parent),
                'ordinary_guarded_stock_child_callback')
    else:
        require(isinstance(callback_root, Path), 'ordinary_guarded_stock_child_callback_root')
        root = _path(str(callback_root))
        try:
            metadata = os.lstat(root)
        except OSError:
            require(False, 'ordinary_guarded_stock_child_callback_root')
        require(stat.S_ISDIR(metadata.st_mode) and metadata.st_uid == 0
                and stat.S_IMODE(metadata.st_mode) == 0o700,
                'ordinary_guarded_stock_child_callback_root')
        require(value['callback_path'] == root / 'decision-event.json',
                'ordinary_guarded_stock_child_callback_root')
    return value


class _RPC:
    """A deadline-bound JSON-RPC stream that accepts no unbounded diagnostics."""

    def __init__(self, reader, writer=None, deadline=None, *, clock=time.monotonic,
                 check_live=None):
        # ``_RPC(process)`` remains a small test/qualification compatibility
        # form. Production passes explicit private pipe endpoints.
        if writer is None and hasattr(reader, 'stdin') and hasattr(reader, 'stdout'):
            reader, writer = reader.stdout, reader.stdin
        self.reader, self.writer, self.deadline, self.clock = reader, writer, deadline, clock
        require(check_live is None or callable(check_live), 'ordinary_guarded_stock_child_live')
        self.check_live = check_live
        if self.deadline is None:
            self.deadline = clock() + 600
        self._input = bytearray()
        self._reader_fd = self._descriptor(reader)
        self._writer_fd = self._descriptor(writer)
        if self._reader_fd is not None:
            os.set_blocking(self._reader_fd, False)
        if self._writer_fd is not None:
            os.set_blocking(self._writer_fd, False)
        self.number = 0

    @staticmethod
    def _descriptor(stream):
        try:
            descriptor = stream.fileno()
        except (AttributeError, OSError, TypeError, ValueError):
            return None
        return descriptor if type(descriptor) is int and descriptor >= 0 else None

    def _remaining(self):
        remaining = self.deadline - self.clock()
        require(remaining > 0, 'ordinary_guarded_stock_child_deadline')
        return remaining

    def _live(self):
        # This is a fixed broker-supplied checker, not a process argument. It
        # checks bounded stderr/cancellation against the sealed helper child.
        if self.check_live is not None:
            require(self.check_live() is True, 'ordinary_guarded_stock_child_live')

    def _wait(self, readable=(), writable=()):
        while True:
            self._live()
            remaining = self._remaining()
            try:
                ready = select.select(readable, writable, (), min(remaining, 0.1))
            except (OSError, TypeError, ValueError):
                require(False, 'ordinary_guarded_stock_child_rpc')
            if ready[0] or ready[1]:
                self._live()
                return

    def _write(self, raw):
        if self._writer_fd is None:
            # Compatibility-only path for in-memory qualification streams.
            self._live()
            self.writer.write(raw)
            self.writer.flush()
            self._remaining()
            self._live()
            return
        sent = 0
        while sent < len(raw):
            self._wait(writable=(self._writer_fd,))
            try:
                count = os.write(self._writer_fd, raw[sent:])
            except BlockingIOError:
                continue
            except OSError:
                require(False, 'ordinary_guarded_stock_child_rpc')
            require(count > 0, 'ordinary_guarded_stock_child_rpc')
            sent += count
        self._remaining()

    def _readline(self):
        if self._reader_fd is None:
            # This is retained for small deterministic unit fixtures only;
            # production pipes always take the nonblocking descriptor path.
            self._live()
            raw = self.reader.readline(_LIMIT + 1)
            self._remaining()
            self._live()
            return raw
        while True:
            newline = self._input.find(b'\n')
            if newline >= 0:
                raw = bytes(self._input[:newline + 1])
                del self._input[:newline + 1]
                return raw
            require(len(self._input) < _LIMIT, 'ordinary_guarded_stock_child_rpc')
            self._wait(readable=(self._reader_fd,))
            try:
                chunk = os.read(self._reader_fd, min(8192, _LIMIT + 1 - len(self._input)))
            except BlockingIOError:
                continue
            except OSError:
                require(False, 'ordinary_guarded_stock_child_rpc')
            require(bool(chunk), 'ordinary_guarded_stock_child_rpc')
            self._input.extend(chunk)

    def _send(self, value):
        raw = wire(value) + b'\n'
        require(len(raw) <= _LIMIT, 'ordinary_guarded_stock_child_rpc')
        self._write(raw)

    def _read(self):
        self._live()
        raw = self._readline()
        require(0 < len(raw) <= _LIMIT and raw.endswith(b'\n'), 'ordinary_guarded_stock_child_rpc')
        self._remaining()
        message = decode(raw[:-1], limit=_LIMIT)
        require(type(message) is dict, 'ordinary_guarded_stock_child_rpc')
        self._event_policy(message)
        self._live()
        return message

    @staticmethod
    def _event_policy(message):
        require(message.get('method') not in {
            'model/rerouted', 'modelProvider/authRecoveryStarted',
            'modelProvider/authRecoveryCompleted'}, 'ordinary_guarded_stock_child_reroute')
        if message.get('method') == 'account/updated':
            params = message.get('params')
            require(type(params) is dict and params.get('reason') == 'workspaceRoutingReady'
                    and params.get('authMode') == 'chatgpt',
                    'ordinary_guarded_stock_child_account_changed')

    def notify(self, method, params=None):
        value = {'method':method}
        if params is not None:
            value['params'] = params
        self._send(value)

    def request(self, method, params):
        self.number += 1
        number = self.number
        self._send({'method':method, 'id':number, 'params':params})
        while True:
            event = self._read()
            if event.get('id') != number:
                continue
            require(set(event).issubset({'id', 'result', 'error'})
                    and type(event.get('result')) is dict and 'error' not in event,
                    'ordinary_guarded_stock_child_rpc')
            return event['result']

    def turn(self, thread_id, model, prompt, *, effort=None, native_review=None):
        params = {'threadId':thread_id,
            'input':[{'type':'text','text':prompt,'textElements':[]}], 'approvalPolicy':'never',
            'model':model, 'serviceTierForTurn':'default'}
        if native_review is None:
            params['outputSchema'] = _OUTPUT_SCHEMA
        if effort is not None:
            params['effort'] = effort
        start = self.request('turn/start', params)
        turn = start.get('turn')
        require(type(turn) is dict and type(turn.get('id')) is str and bool(turn['id']),
                'ordinary_guarded_stock_child_turn')
        turn_id = turn['id']
        while True:
            event = self._read()
            params = event.get('params')
            if event.get('method') != 'turn/completed' or type(params) is not dict or params.get('threadId') != thread_id:
                continue
            turn = params.get('turn')
            if type(turn) is not dict or turn.get('id') != turn_id:
                continue
            limit = _DECISION_LIMIT if native_review is None else NATIVE_REPORT_LIMIT
            require(turn.get('status') == 'completed' and turn.get('error') is None
                    and turn.get('itemsView') == 'summary' and type(turn.get('items')) is list
                    and len(turn['items']) == 1 and type(turn['items'][0]) is dict
                    and turn['items'][0].get('type') == 'agentMessage'
                    and type(turn['items'][0].get('text')) is str
                    and len(turn['items'][0]['text'].encode()) <= limit,
                    'ordinary_guarded_stock_child_turn')
            decision = decode(turn['items'][0]['text'].encode(), limit=limit)
            if native_review is not None:
                check_native_report(decision, native_review['candidate'])
                return decision, turn_id
            require(set(decision) == {'accepted'} and type(decision['accepted']) is bool,
                    'ordinary_guarded_stock_child_decision')
            return decision['accepted'], turn_id


def _callback(path, value):
    raw = wire(value)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    except BaseException:
        try: os.unlink(path)
        except OSError: pass
        raise
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(directory)
    finally: os.close(directory)


def _verify_account(account, request):
    enrolled = account.get('account')
    require(type(enrolled) is dict and account.get('userId') == request['expected_user_id']
            and enrolled.get('type') == 'chatgpt'
            and enrolled.get('planType') == request['expected_plan_type']
            and enrolled['planType'].lower() not in {'free', 'unknown', 'none'},
            'ordinary_guarded_stock_child_account')


def run_stream(*, reader, writer, raw, clock=time.monotonic, close_input=True,
               callback_root=None, check_live=None):
    """Run one sealed review over existing helper-private App Server pipes.

    The single deadline covers every RPC. This creates no process and returns
    only after fsyncing a structured callback from the matching current turn.
    ``callback_root`` binds production output to its exact root-owned 0700
    ``decision-event.json`` witness. ``check_live`` is a fixed no-argument
    broker checker and must return exactly ``True`` on every poll.
    """
    request = _request(raw, callback_root=callback_root)
    require(not request['callback_path'].exists() and request['workspace'].is_dir()
            and request['codex_home'].is_dir(), 'ordinary_guarded_stock_child_custody')
    rpc = _RPC(reader, writer, clock() + request['timeout_seconds'], clock=clock,
               check_live=check_live)
    rpc.request('initialize', {'clientInfo':{'name':'uif-guarded-review','version':'1'},
                               'capabilities':{'experimentalApi':False}})
    rpc.notify('initialized')
    _verify_account(rpc.request('account/read', {'refreshToken':False}), request)
    thread = rpc.request('thread/start', {'model':request['model'],'modelProvider':'openai',
        'cwd':str(request['workspace']),'approvalPolicy':'never','sandbox':'read-only',
        'ephemeral':True,'serviceTier':None})
    require(thread.get('model') == request['model'] and thread.get('modelProvider') == 'openai'
            and thread.get('serviceTier') in (None, 'default') and thread.get('approvalPolicy') == 'never'
            and thread.get('cwd') == str(request['workspace'])
            and thread.get('sandbox',{}).get('type') == 'readOnly'
            and thread['sandbox'].get('networkAccess') is False
            and thread.get('thread',{}).get('ephemeral') is True
            and thread['thread'].get('modelProvider') == 'openai',
            'ordinary_guarded_stock_child_profile')
    thread_id = str(uuid.UUID(thread['thread']['id']))
    _verify_account(rpc.request('account/read', {'refreshToken':False}), request)
    native_review = request.get('native_review')
    result, turn_id = rpc.turn(thread_id, request['model'], request['prompt'],
                               effort=request['effort'], native_review=native_review)
    decision_fields = {'thread_id':thread_id, 'turn_id':turn_id}
    if native_review is None:
        decision_fields['accepted'] = result
    else:
        _verify_account(rpc.request('account/read', {'refreshToken':False}), request)
        decision_fields.update(native_review=native_review, report=result)
    callback = {'schema':_CALLBACK_SCHEMA, 'request_sha256':request['request_sha256'], **decision_fields}
    if request['schema'] == _BOUND_SCHEMA:
        callback.update(schema=_BOUND_CALLBACK_SCHEMA, evaluation_sha256=request['evaluation_sha256'])
    elif native_review is not None:
        callback.update(schema=NATIVE_REVIEW_EVENT, evaluation_sha256=request['evaluation_sha256'])
    _callback(request['callback_path'], callback)
    if close_input:
        writer.close()
    return decision_fields


def run(*, codex, raw):
    """Local qualification wrapper; guarded production uses :func:`run_stream`."""
    request = _request(raw)
    env = {'PATH':'/usr/bin:/bin', 'HOME':str(request['codex_home']),
           'CODEX_HOME':str(request['codex_home']), 'LANG':'C.UTF-8'}
    with subprocess.Popen([str(codex), 'app-server', '-c', 'forced_login_method="chatgpt"', '--stdio'],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          cwd=request['workspace'], env=env, close_fds=True) as process:
        result = run_stream(reader=process.stdout, writer=process.stdin, raw=raw)
        require(process.wait(timeout=5) == 0, 'ordinary_guarded_stock_child_shutdown')
        return result


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--codex', required=True, type=Path)
    args = parser.parse_args(argv)
    try: run(codex=args.codex, raw=sys.stdin.buffer.read(_LIMIT + 1))
    except (Hold, OSError, KeyError, TypeError, ValueError, subprocess.SubprocessError): return 78
    return 0


if __name__ == '__main__': raise SystemExit(main())
