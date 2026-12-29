"""Machine client for the private UIF Operations API and local credential provisioning."""

import argparse
import getpass
import json
import os
import sys
import warnings
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from uif.ops_auth import NAME, ROLES, Auth


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _endpoint(url: str) -> str:
    address = urlsplit(url)
    if (
        address.scheme not in {"http", "https"}
        or address.hostname is None
        or address.username is not None
        or address.password is not None
        or address.path not in {"", "/"}
        or address.query
        or address.fragment
        or (
            address.scheme == "http"
            and address.hostname not in {"127.0.0.1", "localhost", "::1"}
        )
    ):
        raise ValueError(
            "Operations URL must be an HTTPS origin or a loopback HTTP origin"
        )
    return url.rstrip("/")


class Client:
    def __init__(self, url: str, token: str):
        self.url = _endpoint(url)
        self.token = token
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def request(self, path: str, arguments: dict | None = None) -> dict:
        payload = (
            None
            if arguments is None
            else json.dumps(arguments, allow_nan=False).encode()
        )
        request = Request(
            self.url + path,
            data=payload,
            headers={
                "Authorization": "Bearer " + self.token,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
        )
        with self.opener.open(request, timeout=30) as response:
            data = response.read(8 * 1024**2 + 1)
        if len(data) > 8 * 1024**2:
            raise ValueError("Operations response exceeds the client size limit")
        result = json.loads(data)
        if not isinstance(result, dict):
            raise TypeError("Operations returned a non-object response")
        return result


def _resolve(reference: dict, schema: dict) -> dict:
    target = reference.get("$ref", "")
    if target.startswith("#/components/schemas/"):
        return schema["components"]["schemas"][target.rsplit("/", 1)[1]]
    return reference


def _value_type(field: dict):
    options = field.get("anyOf") or [field]
    kinds = {option.get("type") for option in options}
    if "string" in kinds:
        return str

    def parse(value):
        try:
            result = json.loads(value)
        except ValueError:
            raise argparse.ArgumentTypeError(
                "Expected " + " or ".join(sorted(kinds))
            ) from None
        supported = {
            None: "null",
            str: "string",
            bool: "boolean",
            int: "integer",
            float: "number",
            list: "array",
            dict: "object",
        }
        if supported.get(type(result)) not in kinds and not (
            type(result) is int and "number" in kinds
        ):
            raise argparse.ArgumentTypeError("Expected " + " or ".join(sorted(kinds)))
        return result

    return (
        parse
        if kinds <= {"boolean", "integer", "number", "array", "object", "null"}
        else json.loads
    )


def _operations(schema: dict) -> dict:
    result = {}
    for path, methods in schema["paths"].items():
        operation = methods.get("post", {})
        name = operation.get("operationId", "")
        if NAME.fullmatch(name) and path == f"/api/v1/{name}":
            content = operation["requestBody"]["content"]["application/json"]
            result[name] = _resolve(content["schema"], schema)
    return result


def _provision(parser: argparse.ArgumentParser, arguments: list[str]) -> int:
    settings = parser.add_subparsers(dest="action", required=True)
    secret = settings.add_parser("set-secret")
    secret.add_argument("--role", choices=ROLES, required=True)
    issue = settings.add_parser("issue-token")
    issue.add_argument("--actor", required=True)
    issue.add_argument("--role", choices=ROLES, default="operator")
    issue.add_argument("--scope", action="append", required=True)
    issue.add_argument("--ttl-seconds", type=int, default=3600)
    rotate = settings.add_parser("rotate-token")
    revoke = settings.add_parser("revoke-token")
    for action in (secret, issue, rotate, revoke):
        action.add_argument("--directory", type=Path, required=True)
    options = parser.parse_args(arguments)
    auth = Auth(options.directory)
    if options.action == "set-secret":
        value = _read_secret("Role secret: ")
        if value != _read_secret("Repeat role secret: "):
            raise ValueError("Role secret did not match")
        auth.set_secret(options.role, value)
    elif options.action == "issue-token":
        print(
            auth.issue_token(
                options.actor,
                options.scope,
                role=options.role,
                ttl_seconds=options.ttl_seconds,
            )
        )
    elif options.action == "rotate-token":
        token = auth.rotate_token(_read_secret("Current machine token: "))
        if token is None:
            raise ValueError("Machine token was absent or expired")
        print(token)
    elif not auth.revoke_token(_read_secret("Machine token: ")):
        raise ValueError("Machine token was already absent")
    return 0


def _read_secret(prompt: str) -> str:
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt)
        except (getpass.GetPassWarning, EOFError):
            raise ValueError("Credential entry requires a private terminal") from None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="uif-ops",
        description="Call machine-scoped UIF operations. Use list to discover available commands.",
    )
    parser.add_argument("--url", default=os.environ.get("UIF_OPERATIONS_URL"))
    parser.add_argument(
        "operation", metavar="COMMAND", help="list, a scoped operation, or local-auth"
    )
    parser.add_argument("remaining", nargs=argparse.REMAINDER)
    options = parser.parse_args(argv)
    remaining = options.remaining
    try:
        if options.operation == "local-auth":
            return _provision(
                argparse.ArgumentParser(prog="uif-ops local-auth"), remaining
            )
        token = os.environ.get("UIF_OPERATIONS_TOKEN", "")
        if not token:
            parser.error("UIF_OPERATIONS_TOKEN is required for API calls")
        if not options.url:
            parser.error(
                "An operations URL is required (use --url or UIF_OPERATIONS_URL)"
            )
        client = Client(options.url, token)
        operations = _operations(client.request("/openapi.json"))
        if options.operation == "list":
            if remaining:
                parser.error("list takes no arguments")
            print(json.dumps({"items": sorted(operations)}))
            return 0
        spec = operations.get(options.operation)
        if spec is None:
            print("Operation is unavailable to this token", file=sys.stderr)
            return 4
        command = argparse.ArgumentParser(prog=f"uif-ops {options.operation}")
        for name, field in spec.get("properties", {}).items():
            command.add_argument(
                f"--{name.replace('_', '-')}",
                dest=name,
                required=name in spec.get("required", ()),
                type=_value_type(field),
                default=argparse.SUPPRESS,
            )
        inputs = vars(command.parse_args(remaining))
        result = client.request(f"/api/v1/{options.operation}", inputs)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except HTTPError as exc:
        print(f"Operations request failed with HTTP {exc.code}", file=sys.stderr)
        return {401: 3, 403: 4, 422: 2}.get(exc.code, 1)
    except (ValueError, TypeError, OSError, URLError) as exc:
        print(f"Operations client failed ({type(exc).__name__})", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
