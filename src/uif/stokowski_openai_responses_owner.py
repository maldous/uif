"""Fixed Responses transport, called only inside the enrolled credential owner."""
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from http.client import HTTPSConnection
import re
from typing import Callable

from .native_model_adapter import Unavailable
from .openai_quota_admission import ApiCreditEvidence, ApiRoute, allows_openai_api
from .stokowski_openai_responses_sender import (
    ENDPOINT, ResponsesRequest, ResponsesReply, ResponsesReservation,
)

LIMIT = 1024 * 1024
HOST = "api.openai.com"
PATH = "/v1/responses"
_ID = re.compile(r"[A-Za-z0-9_-]{1,240}")
_SHA = re.compile(r"[a-f0-9]{64}")


@dataclass(frozen=True)
class OwnerReservation:
    request: ResponsesRequest
    evidence: ApiCreditEvidence
    unsettled_upper_microusd: int
    request_upper_microusd: int
    # The existing owner implements create-only send-intent after verifying the
    # exact request. False (including unknown) means no network action.
    mark_first_send: Callable
    # Existing protected result custody must save the complete HTTP outcome
    # under the same original before returning it to Core; never log the body.
    persist_response: Callable


@dataclass(frozen=True)
class OwnerBinding:
    route: ApiRoute
    expected_issue_id: str
    run: int
    attempt: int
    payload_sha256: str
    deadline: datetime
    request_upper_microusd: int
    # OpenAPI token is resolved inside this protected role and never returned.
    # This resolver must substantiate the credential epoch independently.
    resolve_owner_credential: Callable
    reserve_original: Callable
    now: Callable = lambda: datetime.now(timezone.utc)

    def __post_init__(self):
        if (
            type(self.route) is not ApiRoute or self.route.operation != "responses.create"
            or not all(type(x) is str and _ID.fullmatch(x)
                       for x in (self.route.organization, self.route.project, self.route.model,
                                 self.expected_issue_id))
            or not _SHA.fullmatch(self.route.credential_epoch)
            or not _SHA.fullmatch(self.payload_sha256)
            or type(self.run) is not int or self.run < 1
            or type(self.attempt) is not int or self.attempt < 0
            or type(self.request_upper_microusd) is not int or self.request_upper_microusd < 1
            or type(self.deadline) is not datetime or self.deadline.tzinfo is None
            or not callable(self.resolve_owner_credential) or not callable(self.reserve_original)
        ):
            raise ValueError("Missing exact protected Responses owner binding")

    def _matches(self, request):
        return (type(request) is ResponsesRequest and request.route == self.route
                and request.method == "POST" and request.endpoint == ENDPOINT
                and type(request.body) is bytes and 0 < len(request.body) <= LIMIT
                and sha256(request.body).hexdigest() == self.payload_sha256
                and request.deadline == self.deadline
                and (request.turn.issue_id, request.turn.run, request.turn.attempt,
                     request.turn.stage, request.turn.runner, request.turn.model)
                == (self.expected_issue_id, self.run, self.attempt,
                    "assess", "responses", self.route.model)
                and type(request.turn.invocation) is str and _ID.fullmatch(request.turn.invocation))

    @asynccontextmanager
    async def reserve(self, request):
        if not self._matches(request):
            raise Unavailable("Unbound Responses original")
        async with self.reserve_original(request) as owner:
            if (type(owner) is not OwnerReservation or owner.request != request
                    or owner.request_upper_microusd != self.request_upper_microusd
                    or not callable(owner.mark_first_send) or not callable(owner.persist_response)):
                raise Unavailable("Unbound protected Responses custody")
            entered = False

            async def send_once(original):
                nonlocal entered
                if entered or original != request:
                    raise Unavailable("Responses send is original-only")
                entered = True
                def current():
                    return allows_openai_api(self.route, owner.evidence, intent="new",
                        now=self.now(), deadline=request.deadline,
                        unsettled_upper_microusd=owner.unsettled_upper_microusd,
                        request_upper_microusd=owner.request_upper_microusd)
                if not current():
                    raise Unavailable("Included-only Responses proof unavailable")
                key = self.resolve_owner_credential(self.route)
                if type(key) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{16,512}", key):
                    raise Unavailable("Protected Responses credential is not configured")
                if await owner.mark_first_send(request) is not True:
                    raise Unavailable("Responses original already reserved or unresolved")
                if not current():
                    raise Unavailable("Included Responses proof expired after reservation")
                timeout = (request.deadline - self.now()).total_seconds()
                if timeout <= 0:
                    raise Unavailable("Responses original expired after reservation")
                # Single fixed HTTPS request, no redirects, no proxy lookup
                # and no retry. No secret or response passed to diagnostics.
                link = HTTPSConnection(HOST, timeout=timeout)
                try:
                    link.request("POST", PATH, body=request.body, headers={
                        "Authorization": "Bearer " + key, "Content-Type": "application/json",
                        "OpenAI-Organization": self.route.organization,
                        "OpenAI-Project": self.route.project,
                    })
                    reply = link.getresponse()
                    body = reply.read(LIMIT + 1)
                    if len(body) > LIMIT:
                        raise Unavailable("Responses outcome exceeds retained bound")
                    result = ResponsesReply(request, reply.status, body)
                finally:
                    link.close()
                if await owner.persist_response(result) is not True:
                    raise Unavailable("Original Responses outcome not durably retained")
                return result

            yield ResponsesReservation(request, owner.evidence, "new",
                                       owner.unsettled_upper_microusd,
                                       owner.request_upper_microusd, send_once)
