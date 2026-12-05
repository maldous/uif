"""One ordinary turn on the installed stock Codex App Server."""

import asyncio
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
import time
import uuid

from ..codex_quota_observation import parse_account_rate_limits
from ..handoff_store import Hold, decode, digest, require, wire
from .budget import BudgetRefused

_REPLY_LIMIT = 256 * 1024
_COOLDOWN = timedelta(minutes=5)
_TURN_PROFILE_EVENTS = frozenset({
    'model/rerouted', 'modelProvider/authRecoveryStarted', 'modelProvider/authRecoveryCompleted',
})
_REVIEWER_DECISION_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'required': ['accepted'],
    'properties': {'accepted': {'type': 'boolean'}},
}
_UNRESOLVED_REASONS = frozenset({
    'connection-lost', 'rpc-shape', 'unmatched-terminal',
    'authenticated-profile-route-changed',
})


class StockCodexUnresolved(Hold):
    """An entered stock turn whose terminal outcome must be reconciled.

    ``Hold``'s public reason deliberately remains stable for existing callers.
    The allowlisted local reason is solely for the private, same-original
    diagnostic retained by the Native composition; it is not a result or a
    permission to submit another turn.
    """

    def __init__(self, reason):
        if reason not in _UNRESOLVED_REASONS:
            raise ValueError('Unknown stock Codex unresolved reason')
        super().__init__('authority_stock_codex_original_unresolved')
        self.reason = reason


@dataclass(frozen=True)
class StockCodexRoute:
    model: str
    user_id: str
    plan_type: str


@dataclass(frozen=True, eq=False)
class StockCodexDispatchReservation:
    """One in-process, non-transferable dispatch place for the stock route.

    This is deliberately not quota evidence or a provider reservation.  It
    closes the gap between the launcher's synchronous admission check and the
    task's later App Server preflight, while the latter remains authoritative.
    Identity, rather than its fields, is the capability.
    """

    issue_id: str
    attempt_id: str
    model: str


class StockCodexBinding:
    """The existing protected factory supplies the socket and verified subscription profile."""

    def __init__(self, *, auth_scope_id, route, socket_path, included_only):
        if (type(auth_scope_id) is not str or not auth_scope_id
                or type(route) is not StockCodexRoute
                or any(type(value) is not str or not value for value in
                       (route.model, route.user_id, route.plan_type))
                or route.plan_type in {'free', 'unknown'}
                or not Path(socket_path).is_absolute() or included_only is not True):
            raise ValueError('Expected the verified stock ChatGPT subscription profile')
        from websockets.asyncio.client import unix_connect
        from websockets.exceptions import WebSocketException

        self.auth_scope_id = auth_scope_id
        self.route = route
        self.socket_path = str(socket_path)
        self._cooldown_until = None
        self._busy = False
        self._dispatch_reservation = None
        self._connect = unix_connect
        self._connection_error = WebSocketException

    def ready(self, now, seconds, *, model):
        if (self._busy or model != self.route.model or type(seconds) is not int
                or not 0 < seconds <= 60
                or self._cooldown_until is not None and now < self._cooldown_until):
            return None
        return now + timedelta(seconds=seconds)

    def reserve_dispatch(self, now, seconds, *, model, issue_id, attempt_id):
        """Reserve the one local launch place before a worker task exists."""
        if (type(issue_id) is not str or not issue_id or type(attempt_id) is not str
                or not attempt_id):
            return None
        if self.ready(now, seconds, model=model) is None:
            return None
        reservation = StockCodexDispatchReservation(issue_id, attempt_id, model)
        self._busy = True
        self._dispatch_reservation = reservation
        return reservation

    def reservation_ready(self, reservation, seconds, *, model, issue_id, attempt_id):
        """Validate the inherited reservation without reopening availability."""
        if (reservation is not self._dispatch_reservation or reservation.model != model
                or reservation.issue_id != issue_id or reservation.attempt_id != attempt_id
                or type(seconds) is not int or not 0 < seconds <= 60):
            return None
        return True

    def release_dispatch(self, reservation):
        """Release an unconsumed or terminal reservation; never release another's."""
        if reservation is not self._dispatch_reservation:
            return False
        self._dispatch_reservation = None
        self._busy = False
        return True

    def original_clear(self, issue_id, attempt_id):
        # The native composition owns the durable intent, result and hold.
        return True

    async def pool_provider_proof(self, *, session_ceiling, limit_id, account_sha256):
        """Read current included allowance on the already authenticated Native route."""
        require(type(session_ceiling) is int and session_ceiling > 0,
                'authority_stock_codex_pool_policy')
        async with asyncio.timeout(5):
            async with self._connect(self.socket_path, uri='ws://localhost/rpc', proxy=None,
                                     max_size=_REPLY_LIMIT, close_timeout=1) as socket:
                rpc = _StockRPC(socket, self.route.plan_type)
                await rpc.request('initialize', {
                    'clientInfo': {'name': 'uif-pool-review', 'version': '1'},
                    'capabilities': {'experimentalApi': False},
                })
                await socket.send(wire({'method': 'initialized'}).decode())
                self._verify_account(await rpc.request('account/read', {'refreshToken': False}))
                limits = await rpc.request('account/rateLimits/read', {})
                self._verify_account(await rpc.request('account/read', {'refreshToken': False}))
        checked = time.time()
        # The quota response identifies the subscription account, while
        # account/read proves the user on either side of the same observation.
        account = limits.get('accountId')
        require(type(account) is str and bool(account) and digest(account) == account_sha256,
                'authority_stock_codex_pool_quota_account')
        observation = parse_account_rate_limits(
            wire(limits), account=account,
            limit_id=limit_id, now_epoch_seconds=int(checked))
        require(observation is not None and observation.ordinary_usage_allowed is True
                and observation.spend_control_reached is False
                and all(window.used_percent < 100 for window in observation.windows),
                'authority_stock_codex_pool_allowance')
        return {'route': 'codex-chatgpt', 'available': True, 'checked_at': checked,
                'session_ceiling': session_ceiling}

    async def dispatch(self, *, clock, seconds, model, claim, journal, attempt, attempt_id,
                       prompt, workspace, project_active, on_unresolved=None, reservation=None,
                       issue=None):
        if reservation is None:
            deadline = self.ready(clock(), seconds, model=model)
            if deadline is None or deadline.timestamp() > claim.lease.expires_at:
                raise BudgetRefused('Stock Codex admission unavailable')
            self._busy = True
        else:
            if (reservation is not self._dispatch_reservation
                    or reservation.model != model or reservation.attempt_id != attempt_id
                    or issue is None or reservation.issue_id != issue.id):
                # A foreign inherited context can observe neither capacity nor
                # the release capability belonging to the rightful task.
                raise BudgetRefused('Stock Codex admission unavailable')
            deadline = clock() + timedelta(seconds=seconds)
            if deadline.timestamp() > claim.lease.expires_at:
                self.release_dispatch(reservation)
                raise BudgetRefused('Stock Codex admission unavailable')
        entered = False
        preflight_done = False
        turn_started = False
        try:
            async with asyncio.timeout(seconds) as submission:
                async with self._connect(self.socket_path, uri='ws://localhost/rpc', proxy=None,
                                         max_size=_REPLY_LIMIT, close_timeout=1) as socket:
                    rpc = _StockRPC(socket, self.route.plan_type)
                    await rpc.request('initialize', {
                        'clientInfo': {'name': 'uif', 'version': '1'},
                        'capabilities': {'experimentalApi': False},
                    })
                    await socket.send(wire({'method': 'initialized'}).decode())
                    account = await rpc.request('account/read', {'refreshToken': False})
                    self._verify_account(account)
                    thread = await rpc.request('thread/start', {
                        'model': model, 'modelProvider': 'openai', 'cwd': str(workspace),
                        'approvalPolicy': 'never', 'sandbox': 'read-only', 'ephemeral': True,
                        'serviceTier': None,
                        # Stokowski schedules author concurrency. An ephemeral
                        # turn has no saved rollout for a nested collaborator.
                        'config': {
                            'features.multi_agent': False,
                            'features.multi_agent_v2': False,
                            'agents.enabled': False,
                        },
                    })
                    require(thread.get('modelProvider') == 'openai' and thread.get('model') == model
                            and thread.get('serviceTier') in (None, 'default')
                            and thread.get('approvalPolicy') == 'never'
                            and thread.get('cwd') == str(workspace)
                            and thread.get('thread', {}).get('ephemeral') is True
                            and thread.get('thread', {}).get('modelProvider') == 'openai'
                            and thread.get('sandbox', {}).get('type') == 'readOnly'
                            and thread.get('sandbox', {}).get('networkAccess') is False,
                            'authority_stock_codex_effective_profile')
                    thread_id = str(uuid.UUID(thread['thread']['id']))
                    self._verify_account(await rpc.request('account/read', {'refreshToken': False}))

                    def started():
                        nonlocal turn_started
                        turn_started = True
                        attempt.session_id = attempt_id
                        attempt.turn_count += 1
                        attempt.model = model
                        attempt.status = 'running'

                    async def invoke():
                        nonlocal entered
                        require(project_active(), 'authority_stock_codex_project_paused')
                        require(clock() < deadline, 'authority_stock_codex_submission_expired')
                        # The original is recorded and validated before this
                        # callback. Codex now owns the timing of its completion.
                        submission.reschedule(None)
                        entered = True
                        try:
                            result, exhausted = await rpc.turn(thread_id, model, prompt, on_started=started)
                        except (OSError, ValueError, KeyError, TypeError, AttributeError,
                                self._connection_error) as error:
                            # Only an actual RPC-turn failure after its accepted
                            # start response gets a private transport diagnostic.
                            # Journal, result-retention and custody failures can
                            # remain generically unresolved but cannot masquerade
                            # as an App Server connection outcome.
                            if turn_started:
                                unresolved = StockCodexUnresolved(self._unresolved_reason(error))
                                if callable(on_unresolved):
                                    try:
                                        await on_unresolved(unresolved)
                                    except (OSError, Hold, ValueError, TypeError, AttributeError):
                                        pass
                                raise unresolved from None
                            raise
                        if exhausted:
                            self._cooldown_until = clock() + _COOLDOWN
                        attempt.status = 'failed' if exhausted else 'succeeded'
                        attempt.result_text = result
                        attempt.completed_at = clock()
                        if exhausted:
                            attempt.error = 'Codex subscription exhausted'
                        return attempt

                    if not project_active():
                        raise BudgetRefused('Native project is paused')
                    preflight_done = True
                    return await journal(invoke=invoke, stock_thread_id=thread_id)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, self._connection_error) as error:
            if entered:
                if isinstance(error, StockCodexUnresolved):
                    raise
                # Preserve the historical public hold for journal, result
                # retention and custody uncertainty.  None is an RPC terminal
                # observation unless ``invoke`` classified it above.
                raise Hold('authority_stock_codex_original_unresolved') from None
            if preflight_done:
                raise
            raise BudgetRefused('Stock Codex refused before turn submission') from None
        finally:
            if reservation is None:
                self._busy = False
            else:
                self.release_dispatch(reservation)

    def _unresolved_reason(self, error):
        if isinstance(error, (OSError, self._connection_error)):
            return 'connection-lost'
        if isinstance(error, Hold):
            code = str(error)
            if code in {
                'authority_stock_codex_turn_profile_changed',
                'authority_stock_codex_account_changed',
                'authority_stock_codex_subscription',
            }:
                return 'authenticated-profile-route-changed'
            if code.startswith('authority_stock_codex_terminal_'):
                return 'unmatched-terminal'
        return 'rpc-shape'

    async def dispatch_reviewer_decision(self, *, clock, seconds, model, prompt, workspace,
                                         project_active, capture_decision):
        """Capture one structured no-write review decision from a live turn event.

        This path is deliberately separate from ordinary author dispatch.  It
        requests a boolean-only final response from the authenticated App
        Server and hands the typed result to the guarded producer immediately
        from the matching ``turn/completed`` event.  The producer must wait for
        its independently observed same-run terminal projection before it calls
        the enrolled author.  This method never opens, parses, or writes a
        legacy stdout or final-message artifact.
        """
        require(callable(project_active) and callable(capture_decision)
                and type(prompt) is str and bool(prompt.strip())
                and isinstance(workspace, Path), 'authority_stock_codex_reviewer_binding')
        deadline = self.ready(clock(), seconds, model=model)
        if deadline is None:
            raise BudgetRefused('Stock Codex reviewer admission unavailable')
        self._busy = True
        entered = False
        try:
            async with asyncio.timeout(seconds):
                async with self._connect(self.socket_path, uri='ws://localhost/rpc', proxy=None,
                                         max_size=_REPLY_LIMIT, close_timeout=1) as socket:
                    rpc = _StockRPC(socket, self.route.plan_type)
                    await rpc.request('initialize', {
                        'clientInfo': {'name': 'uif-reviewer', 'version': '1'},
                        'capabilities': {'experimentalApi': False},
                    })
                    await socket.send(wire({'method': 'initialized'}).decode())
                    self._verify_account(await rpc.request('account/read', {'refreshToken': False}))
                    thread = await rpc.request('thread/start', {
                        'model': model, 'modelProvider': 'openai', 'cwd': str(workspace),
                        'approvalPolicy': 'never', 'sandbox': 'read-only', 'ephemeral': True,
                        'serviceTier': None,
                    })
                    require(thread.get('modelProvider') == 'openai' and thread.get('model') == model
                            and thread.get('approvalPolicy') == 'never'
                            and thread.get('cwd') == str(workspace)
                            and thread.get('thread', {}).get('ephemeral') is True
                            and thread.get('thread', {}).get('modelProvider') == 'openai'
                            and thread.get('sandbox', {}).get('type') == 'readOnly'
                            and thread.get('sandbox', {}).get('networkAccess') is False,
                            'authority_stock_codex_reviewer_profile')
                    thread_id = str(uuid.UUID(thread['thread']['id']))
                    self._verify_account(await rpc.request('account/read', {'refreshToken': False}))
                    require(project_active(), 'authority_stock_codex_project_paused')
                    entered = True
                    accepted, turn_id = await rpc.reviewer_decision(
                        thread_id, model, prompt, _REVIEWER_DECISION_SCHEMA)
                    # Capture only ephemeral, authenticated current-turn input.
                    # It is not yet a reviewer decision: guard terminal and
                    # projection evidence are verified by the producer later.
                    capture_decision(accepted=accepted, thread_id=thread_id, turn_id=turn_id)
                    return {'accepted': accepted, 'thread_id': thread_id, 'turn_id': turn_id}
        except (OSError, ValueError, KeyError, TypeError, AttributeError, self._connection_error):
            if entered:
                raise Hold('authority_stock_codex_reviewer_original_unresolved') from None
            raise BudgetRefused('Stock Codex reviewer refused before turn submission') from None
        finally:
            self._busy = False

    def _verify_account(self, response):
        account = response.get('account')
        require(type(account) is dict and account.get('type') == 'chatgpt'
                and account.get('planType') == self.route.plan_type
                and response.get('userId') == self.route.user_id,
                'authority_stock_codex_subscription')


class _StockRPC:
    def __init__(self, socket, plan_type):
        self.socket = socket
        self.plan_type = plan_type
        self.next_id = 0
        self.early_events = []

    async def receive(self):
        raw = await self.socket.recv()
        require(type(raw) is str, 'authority_stock_codex_wire')
        message = decode(raw.encode(), limit=_REPLY_LIMIT)
        if message.get('method') == 'account/updated':
            params = message.get('params')
            require(type(params) is dict and params.get('reason') == 'workspaceRoutingReady'
                    and params.get('authMode') == 'chatgpt' and params.get('planType') == self.plan_type,
                    'authority_stock_codex_account_changed')
        return message

    async def request(self, method, params):
        self.next_id += 1
        await self.socket.send(wire({'method': method, 'id': self.next_id, 'params': params}).decode())
        while True:
            message = await self.receive()
            if 'id' in message:
                require(type(message['id']) is int and message['id'] == self.next_id
                        and type(message.get('result')) is dict and 'method' not in message,
                        'authority_stock_codex_reply')
                return message['result']
            event_params = message.get('params')
            matching_early_thread = (type(event_params) is dict and method == 'turn/start'
                                     and event_params.get('threadId') == params.get('threadId'))
            early_author_final = (matching_early_thread and 'outputSchema' not in params
                and self._author_final_event(message, thread_id=params.get('threadId')))
            if matching_early_thread and (message.get('method') in _TURN_PROFILE_EVENTS
                    or message.get('method') == 'turn/completed' or early_author_final):
                require(len(self.early_events) < 32, 'authority_stock_codex_early_events')
                self.early_events.append(message)

    @staticmethod
    def _author_final_event(message, *, thread_id):
        params = message.get('params')
        item = params.get('item') if type(params) is dict else None
        return (type(params) is dict and message.get('method') == 'item/completed'
                and type(thread_id) is str
                and params.get('threadId') == thread_id and type(params.get('turnId')) is str
                and bool(params['turnId']) and type(item) is dict
                and item.get('type') == 'agentMessage' and item.get('phase') == 'final_answer')

    @staticmethod
    def _agree_author_finals(current, candidate):
        current_id, current_text = current
        candidate_id, candidate_text = candidate
        require(current_text == candidate_text
                and (current_id is None or candidate_id is None or current_id == candidate_id),
                'authority_stock_codex_terminal_result')
        return candidate if current_id is None else current

    async def turn(self, thread_id, model, prompt, *, on_started, on_turn_id=None):
        start = await self.request('turn/start', {
            'threadId': thread_id, 'input': [{'type': 'text', 'text': prompt, 'textElements': []}],
            'approvalPolicy': 'never', 'model': model, 'serviceTierForTurn': 'default',
        })
        turn_id = start['turn']['id']
        require(type(turn_id) is str and bool(turn_id), 'authority_stock_codex_turn_identity')
        on_started()
        if on_turn_id is not None:
            on_turn_id(turn_id)
        item_final = None
        while True:
            message = self.early_events.pop(0) if self.early_events else await self.receive()
            require('id' not in message, 'authority_stock_codex_unexpected_server_request')
            method = message.get('method')
            params = message.get('params')
            if type(params) is not dict or params.get('threadId') != thread_id:
                continue
            if method in _TURN_PROFILE_EVENTS:
                require(type(params.get('turnId')) is str and params['turnId'] != turn_id,
                        'authority_stock_codex_turn_profile_changed')
            if method == 'item/completed':
                if params.get('turnId') != turn_id:
                    continue
                item = params.get('item')
                if type(item) is not dict or item.get('type') != 'agentMessage':
                    continue
                if item.get('phase') != 'final_answer':
                    continue
                item_id, final = item.get('id'), item.get('text')
                require(type(item_id) is str and bool(item_id)
                        and type(final) is str and bool(final.strip()),
                        'authority_stock_codex_terminal_result')
                if item_final is None:
                    item_final = (item_id, final)
                else:
                    item_final = self._agree_author_finals(item_final, (item_id, final))
                continue
            if method != 'turn/completed':
                continue
            turn = params.get('turn', {})
            if turn.get('id') != turn_id:
                continue
            if (turn.get('status') == 'failed' and turn.get('itemsView') == 'notLoaded'
                    and turn.get('items') == []
                    and (turn.get('error') or {}).get('codexErrorInfo') == 'usageLimitExceeded'):
                return '', True
            require(turn.get('status') == 'completed' and turn.get('error') is None,
                    'authority_stock_codex_terminal_unverified')
            items_view, items = turn.get('itemsView'), turn.get('items')
            if items_view is None:
                require('itemsView' not in turn and item_final is not None and type(items) is list,
                        'authority_stock_codex_terminal_result')
                items_view = 'full'
            require((items_view == 'notLoaded' and items == [])
                    or (items_view in {'summary', 'full'} and type(items) is list),
                    'authority_stock_codex_terminal_result')
            terminal_final = None
            if type(items) is list:
                for item in items:
                    if not (type(item) is dict and item.get('type') == 'agentMessage'
                            and item.get('phase') == 'final_answer'):
                        continue
                    item_id, final = item.get('id'), item.get('text')
                    require((item_id is None or type(item_id) is str and bool(item_id))
                            and type(final) is str and bool(final.strip()),
                            'authority_stock_codex_terminal_result')
                    candidate = (item_id, final)
                    terminal_final = (candidate if terminal_final is None else
                                      self._agree_author_finals(terminal_final, candidate))
            summary_final = None
            if (items_view == 'summary' and type(items) is list and len(items) == 1
                    and type(items[0]) is dict and items[0].get('type') == 'agentMessage'
                    and items[0].get('phase') in (None, 'final_answer')
                    and type(items[0].get('text')) is str and bool(items[0]['text'].strip())):
                summary_final = (items[0].get('id'), items[0]['text'])
            if item_final is not None:
                if terminal_final is not None:
                    item_final = self._agree_author_finals(item_final, terminal_final)
                if summary_final is not None:
                    item_final = self._agree_author_finals(item_final, summary_final)
                return item_final[1], False
            require(summary_final is not None, 'authority_stock_codex_terminal_result')
            return summary_final[1], False

    async def reviewer_decision(self, thread_id, model, prompt, output_schema):
        """Return only the current turn's schema-constrained explicit verdict."""
        require(type(output_schema) is dict and output_schema == _REVIEWER_DECISION_SCHEMA,
                'authority_stock_codex_reviewer_schema')
        start = await self.request('turn/start', {
            'threadId': thread_id, 'input': [{'type': 'text', 'text': prompt, 'textElements': []}],
            'approvalPolicy': 'never', 'model': model, 'serviceTierForTurn': 'default',
            'outputSchema': output_schema,
        })
        turn_id = start['turn']['id']
        require(type(turn_id) is str and bool(turn_id), 'authority_stock_codex_turn_identity')
        while True:
            message = self.early_events.pop(0) if self.early_events else await self.receive()
            require('id' not in message, 'authority_stock_codex_unexpected_server_request')
            params = message.get('params')
            if type(params) is not dict or params.get('threadId') != thread_id:
                continue
            if message.get('method') != 'turn/completed':
                continue
            turn = params.get('turn', {})
            if turn.get('id') != turn_id:
                continue
            require(turn.get('status') == 'completed' and turn.get('error') is None,
                    'authority_stock_codex_reviewer_terminal')
            items = turn.get('items')
            require(turn.get('itemsView') == 'summary' and type(items) is list and len(items) == 1
                    and type(items[0]) is dict and items[0].get('type') == 'agentMessage'
                    and items[0].get('phase') in (None, 'final_answer'),
                    'authority_stock_codex_reviewer_terminal')
            raw = items[0].get('text')
            require(type(raw) is str and bool(raw.strip()), 'authority_stock_codex_reviewer_decision')
            decision = decode(raw.encode(), limit=4096)
            require(type(decision) is dict and set(decision) == {'accepted'}
                    and type(decision['accepted']) is bool,
                    'authority_stock_codex_reviewer_decision')
            return decision['accepted'], turn_id
