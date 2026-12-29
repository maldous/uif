"""Optional private FastAPI operations surface."""

import asyncio
import json
import re
import secrets
import time
from collections import deque
from contextlib import asynccontextmanager, suppress
from copy import deepcopy
from pathlib import Path
from threading import Event
from typing import get_args
from urllib.parse import urlsplit

import anyio
import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, create_model
from starlette.datastructures import Headers
from starlette.routing import Route

from uif.ops_auth import CONFIRMATIONS, COOKIE, NAME, bearer, permitted
from uif.ops_mcp import OperationsMCP

MAX_BODY = 64 * 1024
MAX_PAGE = 100
MAX_STREAMS = 8
SHUTDOWN_WATCH_SECONDS = 0.2
SHUTDOWN_GRACE_SECONDS = 5
SHUTDOWN_DETAIL = "Operations listener is shutting down"
RATE_WINDOW_SECONDS = 60
RATES = {"login": 12, "events": 30, "machine": 360, "assets": 360}
LOOPBACK_HOSTS = {
    "127.0.0.1",
    "127.0.0.1:*",
    "localhost",
    "localhost:*",
    "[::1]",
    "[::1]:*",
}
REQUEST_ERRORS = {
    ValueError: (422, "Operation parameters rejected"),
    PermissionError: (403, "Operation is outside the actor's authority"),
    LookupError: (404, "Operation target not found"),
    RuntimeError: (409, "Operation unavailable or target changed"),
}
SECURITY = [{"BrowserSession": [], "CSRF": []}, {"MachineToken": []}]
ASSET_SUFFIXES = {
    ".js",
    ".css",
    ".ttf",
    ".woff",
    ".woff2",
    ".svg",
    ".png",
    ".avif",
    ".jpg",
    ".jpeg",
    ".webp",
    ".ico",
}


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    secret: str = Field(min_length=16, max_length=1024)


class SessionInfo(BaseModel):
    actor: str
    role: str
    csrf: str


class Failure(BaseModel):
    detail: str


def _private_origins(origins: list[str]) -> tuple[set[str], set[str]]:
    hosts: set[str] = set(LOOPBACK_HOSTS)
    for origin in origins:
        target = urlsplit(origin)
        loopback = (
            target.scheme == "http"
            and target.hostname in {"localhost", "127.0.0.1"}
            and target.port is not None
        )
        if (
            not (target.scheme == "https" or loopback)
            or not target.hostname
            or target.username is not None
            or target.path
            or target.query
            or target.fragment
            or origin != f"{target.scheme}://{target.netloc}"
            or not origin.isascii()
            or "*" in origin
        ):
            raise ValueError(
                "Browser origins must be exact HTTPS or loopback HTTP origins"
            )
        hosts.add(target.netloc.lower())
    return hosts, set(origins)


def _host_allowed(host: str, hosts: set[str]) -> bool:
    if host in hosts:
        return True
    base, _, port = host.rpartition(":")
    return (
        base + ":*" in hosts and port.isascii() and port.isdecimal() and len(port) <= 5
    )


def _rate_group(path: str) -> str:
    if path == "/api/v1/login":
        return "login"
    if path == "/api/v1/events":
        return "events"
    if path.startswith("/api/") or path in {"/mcp", "/openapi.json"}:
        return "machine"
    return "assets"


class RequestLimits:
    """Bound requests before parsing and enforce same-origin and host rules."""

    def __init__(self, app, *, hosts, origins, stopping):
        self.app = app
        self.hosts = hosts
        self.origins = origins
        self.stopping = stopping
        self.usage = {category: deque() for category in RATES}

    def _rate_limited(self, path: str) -> bool:
        category = _rate_group(path)
        calls = self.usage[category]
        now = time.monotonic()
        while calls and now - calls[0] >= RATE_WINDOW_SECONDS:
            calls.popleft()
        if len(calls) >= RATES[category]:
            return True
        calls.append(now)
        return False

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def secure_send(message):
            if message["type"] == "http.response.start":
                headers = message.setdefault("headers", [])
                headers.extend(
                    [
                        (b"cache-control", b"no-store"),
                        (b"x-content-type-options", b"nosniff"),
                        (b"referrer-policy", b"no-referrer"),
                        (
                            b"content-security-policy",
                            (
                                b"default-src 'self'; object-src 'none'; base-uri 'none'; "
                                b"frame-ancestors 'none'; form-action 'self'; style-src 'self' 'unsafe-inline'"
                            ),
                        ),
                    ]
                )
            await send(message)

        async def reject(code, detail, headers=None):
            await JSONResponse({"detail": detail}, status_code=code, headers=headers)(
                scope,
                receive,
                secure_send,
            )

        if self.stopping():
            return await reject(503, SHUTDOWN_DETAIL)

        headers = Headers(scope=scope)
        if any(
            len(headers.getlist(name)) > 1
            for name in (
                "host",
                "origin",
                "authorization",
                "content-length",
                "content-type",
                "last-event-id",
            )
        ):
            return await reject(400, "Repeated request header")
        if not _host_allowed(headers.get("host", "").lower(), self.hosts):
            return await reject(403, "Host is outside the private interface")
        if "origin" in headers and headers["origin"] not in self.origins:
            return await reject(403, "Origin is outside the private interface")
        if self._rate_limited(scope["path"]):
            return await reject(429, "Request rate exceeded", {"Retry-After": "60"})

        length = headers.get("content-length")
        if length is not None:
            if not length.isascii() or not length.isdecimal() or len(length) > 10:
                return await reject(400, "Invalid body size")
            if int(length) > MAX_BODY:
                return await reject(413, "Request body exceeds the size limit")

        if scope["method"] == "POST":
            content_type = (
                headers.get("content-type", "").partition(";")[0].strip().lower()
            )
            bodyless_logout = scope["path"] == "/api/v1/logout" and not content_type
            if not bodyless_logout and content_type != "application/json":
                return await reject(415, "Request requires application/json")
            body = bytearray()
            try:
                with anyio.fail_after(5):
                    while True:
                        message = await receive()
                        if message["type"] == "http.disconnect":
                            return
                        chunk = message.get("body", b"")
                        if len(body) + len(chunk) > MAX_BODY:
                            return await reject(
                                413, "Request body exceeds the size limit"
                            )
                        body.extend(chunk)
                        if not message.get("more_body"):
                            break
            except TimeoutError:
                return await reject(408, "Request body timed out")
            if bodyless_logout and body:
                return await reject(415, "Request requires application/json")

            async def replay():
                nonlocal body
                if body is not None:
                    payload, body = bytes(body), None
                    return {"type": "http.request", "body": payload, "more_body": False}
                return await receive()

            await self.app(scope, replay, secure_send)
            return
        await self.app(scope, receive, secure_send)


def _call_models(specs: dict) -> dict[str, type[BaseModel]]:
    models = {}
    for name, arguments in specs.items():
        if not NAME.fullmatch(name) or name in {"events", "login", "logout", "session"}:
            raise ValueError("Invalid shared operation name")
        fields = {
            param: (kind, None if type(None) in get_args(kind) else ...)
            for param, kind in arguments.items()
        }
        models[name] = create_model(
            name.title().replace("_", "") + "Inputs",
            __config__=ConfigDict(strict=True, extra="forbid"),
            **fields,
        )
    return models


def _event_cursor(raw: str | None) -> int:
    if raw is None:
        return 0
    if not re.fullmatch(r"[0-9]{1,19}", raw) or int(raw) > 2**63 - 1:
        raise HTTPException(422, "Invalid event cursor")
    return int(raw)


def _encoded_event(
    data: dict, *, seq: int | None = None, kind: str | None = None
) -> str:
    identifier = f"id: {seq}\n" if seq is not None else ""
    event = f"event: {kind}\n" if kind is not None else ""
    return f"{identifier}{event}data: {json.dumps(data, separators=(',', ':'))}\n\n"


def create_app(core, auth, assets: Path, origins: list[str]) -> FastAPI:
    hosts, approved_origins = _private_origins(origins)
    root = Path(assets).resolve()
    models = _call_models(core.specs)

    def stopping() -> bool:
        return app.state.stop.is_set()

    def require_running() -> None:
        if stopping():
            raise HTTPException(503, SHUTDOWN_DETAIL)

    def run_admitted(function, *arguments):
        require_running()
        return function(*arguments)

    async def work(function, *arguments):
        require_running()
        return await anyio.to_thread.run_sync(
            run_admitted, function, *arguments, limiter=app.state.work
        )

    async def machine_actor(request: Request) -> dict | None:
        return await work(auth.machine, bearer(request.headers.get("authorization")))

    async def browser_session(request: Request):
        return await work(auth.browser, request.cookies.get(COOKIE, ""))

    def require_origin(request: Request) -> None:
        if request.headers.get("origin") not in approved_origins:
            raise HTTPException(403, "Browser request requires an approved origin")

    def require_csrf(request: Request, session) -> None:
        require_origin(request)
        supplied = request.headers.get("x-csrf-token", "")
        if not supplied.isascii() or not secrets.compare_digest(supplied, session.csrf):
            raise HTTPException(403, "Browser request requires a valid CSRF token")

    async def actor_for(request: Request, *, csrf: bool = False) -> dict:
        if "authorization" in request.headers:
            actor = await machine_actor(request)
            if actor is not None:
                return actor
        else:
            session = await browser_session(request)
            if session is not None:
                if csrf:
                    require_csrf(request, session)
                return session.actor
        raise HTTPException(
            401,
            "Operations authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    async def invoke(actor: dict, name: str, arguments: dict) -> dict:
        if name not in models:
            raise HTTPException(404, "Unknown operation")
        if not permitted(actor, name):
            raise HTTPException(403, "Operation is outside the actor's authority")
        try:
            values = (
                models[name].model_validate(arguments).model_dump(exclude_unset=True)
            )
        except ValidationError:
            raise HTTPException(422, "Invalid operation parameters") from None
        try:
            return await work(core.call, actor, name, values)
        except HTTPException:
            raise
        except tuple(REQUEST_ERRORS) as exc:
            for exception, (code, detail) in REQUEST_ERRORS.items():
                if isinstance(exc, exception):
                    raise HTTPException(code, detail) from None
            raise
        except Exception:  # noqa: BLE001 - Keep arbitrary adapter errors out of responses and logs.
            raise HTTPException(500, "Operation failed") from None

    mcp = OperationsMCP(
        models,
        machine_actor,
        invoke,
        hosts=hosts,
        origins=approved_origins,
        max_body=MAX_BODY,
        private_validation=True,
    )

    @asynccontextmanager
    async def lifespan(app):
        app.state.work = anyio.CapacityLimiter(8)
        app.state.streams = 0
        async with mcp.run():
            yield

    app = FastAPI(
        title="UIF Operations",
        version="1.0.0",
        lifespan=lifespan,
        openapi_url=None,
        docs_url=None,
        redoc_url=None,
        redirect_slashes=False,
        responses={
            status: {"model": Failure}
            for status in (400, 401, 403, 404, 408, 409, 413, 415, 422, 429, 500, 503)
        },
    )
    app.state.stop = Event()
    app.add_middleware(
        RequestLimits, hosts=hosts, origins=approved_origins, stopping=stopping
    )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request, _exc):
        return JSONResponse({"detail": "Invalid request parameters"}, status_code=422)

    @app.post("/api/v1/login", response_model=SessionInfo)
    async def login(payload: Login, request: Request, response: Response):
        require_origin(request)
        result = await work(auth.login, payload.secret)
        if result is None:
            raise HTTPException(
                401, "Invalid operations credentials or session capacity reached"
            )
        token, session = result
        await work(auth.logout, request.cookies.get(COOKIE, ""))
        response.set_cookie(
            COOKIE,
            token,
            max_age=auth.session_seconds,
            path="/",
            secure=True,
            httponly=True,
            samesite="strict",
        )
        return session.public

    @app.get(
        "/api/v1/session",
        response_model=SessionInfo,
        openapi_extra={"security": [{"BrowserSession": []}]},
    )
    async def session_info(request: Request):
        session = await browser_session(request)
        if session is None:
            raise HTTPException(401, "Browser session required")
        return session.public

    @app.post(
        "/api/v1/logout",
        status_code=204,
        openapi_extra={"security": [{"BrowserSession": [], "CSRF": []}]},
    )
    async def logout(request: Request):
        session = await browser_session(request)
        if session is None:
            raise HTTPException(401, "Browser session required")
        require_csrf(request, session)
        await work(auth.logout, request.cookies.get(COOKIE, ""))
        response = Response(status_code=204)
        response.delete_cookie(
            COOKIE, path="/", secure=True, httponly=True, samesite="strict"
        )
        return response

    @app.get(
        "/api/v1/events",
        response_class=StreamingResponse,
        responses={
            200: {
                "description": "Private event stream",
                "content": {"text/event-stream": {}},
            },
        },
        openapi_extra={"security": [{"BrowserSession": []}, {"MachineToken": []}]},
    )
    async def events(request: Request, after: str | None = None):
        actor = await actor_for(request)
        if not permitted(actor, "events"):
            raise HTTPException(403, "Event stream is outside the actor's authority")
        last = request.headers.get("last-event-id", after)
        cursor = _event_cursor(last)
        if app.state.streams >= MAX_STREAMS:
            raise HTTPException(
                429, "Event stream capacity reached", headers={"Retry-After": "5"}
            )

        async def stream():
            nonlocal cursor
            started = heartbeat = time.monotonic()
            yield "retry: 2000\n\n"
            while not stopping() and time.monotonic() - started < 300:
                try:
                    if not permitted(await actor_for(request), "events"):
                        return
                    items = await work(core.events, cursor)
                    if items and not permitted(await actor_for(request), "events"):
                        return
                except HTTPException:
                    return
                except Exception:  # noqa: BLE001 - Report source failure without exposing its contents.
                    yield _encoded_event(
                        {"detail": "Event source unavailable"}, kind="unavailable"
                    )
                    return
                for event in items[:MAX_PAGE]:
                    if stopping():
                        return
                    seq = event.get("seq")
                    if event.get("outcome") == "gap" and isinstance(
                        event.get("gap"), dict
                    ):
                        yield _encoded_event(
                            {"after": cursor, "next": seq, "gap": event["gap"]},
                            kind="gap",
                        )
                        return
                    if type(seq) is not int or seq <= cursor:
                        continue
                    if cursor and seq != cursor + 1:
                        yield _encoded_event({"after": cursor, "next": seq}, kind="gap")
                        return
                    cursor = seq
                    yield _encoded_event(event, seq=seq)
                now = time.monotonic()
                if now - heartbeat >= 15:
                    heartbeat = now
                    yield ": keepalive\n\n"
                await anyio.sleep(0.5)

        class EventStream(StreamingResponse):
            async def __call__(self, scope, receive, send):
                try:
                    await super().__call__(scope, receive, send)
                finally:
                    app.state.streams -= 1

        app.state.streams += 1
        return EventStream(
            stream(),
            media_type="text/event-stream",
            headers={"X-Accel-Buffering": "no"},
        )

    @app.post("/api/v1/review_uif_draft", include_in_schema=False)
    async def review_uif_draft(request: Request, payload: dict):
        from uif.ops_drafts import review

        actor = await actor_for(request, csrf=True)
        if actor.get("human") is not True or actor.get("role") != "admin":
            raise HTTPException(403, "Private administrator required")
        if payload.keys() != {"document"}:
            raise HTTPException(422, "Expected a review document")
        try:
            return review(payload["document"], core.project, core.revision)
        except (ValueError, TypeError, OverflowError, RecursionError):
            raise HTTPException(422, "Invalid or mismatched UIF draft") from None

    def endpoint_for(name: str, model: type[BaseModel]):
        async def operation(payload, request: Request) -> dict:
            actor = await actor_for(request, csrf=True)
            values = payload.model_dump(exclude_unset=True)
            if name != "ask" or not actor.get("conversation"):
                return await invoke(actor, name, values)
            from .ops_inference import browser_active

            cookie = request.cookies.get(COOKIE, "")

            def active():
                session = auth.browser(cookie)
                return session is not None and session.conversation == actor["conversation"]

            binding = browser_active.set(active)
            try:
                result = await invoke(actor, name, values)
                if not await work(active):
                    raise HTTPException(401, "Browser session required")
                return result
            finally:
                browser_active.reset(binding)

        operation.__annotations__["payload"] = model
        return operation

    for name, model in models.items():
        security = SECURITY[:1] if name in CONFIRMATIONS else SECURITY
        app.post(
            f"/api/v1/{name}",
            operation_id=name,
            openapi_extra={"security": security},
        )(endpoint_for(name, model))

    @app.post("/api/v1/{name}", include_in_schema=False)
    async def unknown_operation(name: str, request: Request):
        await actor_for(request, csrf=True)
        raise HTTPException(404, "Unknown operation")

    app.router.routes.append(Route("/mcp", mcp, methods=["GET", "POST", "DELETE"]))

    @app.get("/openapi.json", include_in_schema=False)
    async def openapi(request: Request):
        actor = await actor_for(request)
        schema = deepcopy(app.openapi())
        schema.setdefault("components", {})["securitySchemes"] = {
            "BrowserSession": {"type": "apiKey", "in": "cookie", "name": COOKIE},
            "CSRF": {"type": "apiKey", "in": "header", "name": "X-CSRF-Token"},
            "MachineToken": {"type": "http", "scheme": "bearer"},
        }
        for path in list(schema["paths"]):
            name = path.rsplit("/", 1)[-1]
            if name in models or name == "events":
                if not permitted(actor, name):
                    del schema["paths"][path]
            elif not actor["human"]:
                del schema["paths"][path]
        return schema

    @app.get("/{path:path}", include_in_schema=False)
    async def asset(path: str = ""):
        file = (root / (path or "index.html")).resolve()
        shell = path in ("", "index.html") and file == root / "index.html"
        static = path.startswith("assets/") and file.is_relative_to(root / "assets")
        if not (shell or static and file.suffix.lower() in ASSET_SUFFIXES):
            raise HTTPException(404, "Asset not found")
        if not file.is_file():
            raise HTTPException(404, "Asset not found")
        return FileResponse(file)

    return app


def serve(app: FastAPI, port: int, stop: Event) -> None:
    """Run one bounded listener as part of the existing coordinator process."""
    if not 0 <= port <= 65535:
        raise ValueError("Invalid operations port")
    app.state.stop = stop
    server = uvicorn.Server(
        uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            workers=1,
            proxy_headers=False,
            access_log=False,
            server_header=False,
            ws="none",
            lifespan="on",
            http="h11",
            h11_max_incomplete_event_size=16 * 1024,
            limit_concurrency=32,
            backlog=32,
            timeout_keep_alive=5,
            timeout_graceful_shutdown=SHUTDOWN_GRACE_SECONDS,
        )
    )

    async def monitor():
        while not stop.is_set():
            await asyncio.sleep(SHUTDOWN_WATCH_SECONDS)
        server.should_exit = True

    async def run():
        watcher = asyncio.create_task(monitor())
        try:
            await server.serve()
            if not server.started and not stop.is_set():
                raise RuntimeError("Operations listener failed to start")
        finally:
            watcher.cancel()
            with suppress(asyncio.CancelledError):
                await watcher

    if not stop.is_set():
        asyncio.run(run())
