"""Refresh observed OpenRouter public metadata without granting route admission."""

import asyncio
from copy import deepcopy
from dataclasses import asdict
from email.utils import parsedate_to_datetime
from http.client import HTTPException, HTTPSConnection
from math import isfinite
import re
from time import time
from urllib.parse import quote, unquote, urlsplit

from .handoff_store import Hold, decode
from .provider_discovery import MetadataAdapter, ProviderReadCooldown
from .provider_catalogue_refresh import CatalogueRecord, ProviderCatalogueRefresh, qualification_fingerprint


_ALIASES = {"openrouter/auto", "openrouter/free"}
_PRICE = re.compile(r"(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")
_BASE = "https://openrouter.ai/api/v1/models"
_ALL_MODELS = f"{_BASE}?output_modalities=all"
_MODEL_ID = re.compile(r"~?[A-Za-z0-9][A-Za-z0-9@._-]*/[A-Za-z0-9][A-Za-z0-9@._:-]*")
_MAX_MODELS = 4096
_MAX_ENDPOINTS = 128
_MAX_MODELS_BYTES = 8 * 1024 * 1024
_MAX_ENDPOINT_BYTES = 1024 * 1024
_REQUIRED_PRICES = {"prompt", "completion", "request"}


def _retry_after(value):
    if not value:
        return None
    try:
        if value.isascii() and value.isdigit():
            delay = int(value)
        else:
            retry_time = parsedate_to_datetime(value)
            if retry_time.tzinfo is None:
                return None
            delay = int(retry_time.timestamp() - time())
    except (OSError, OverflowError, TypeError, ValueError):
        return None
    return max(0, delay) if delay <= 2**31 - 1 else None


def _read_public_metadata(url, max_bytes):
    parsed = urlsplit(url)
    prefix, suffix = "/api/v1/models/", "/endpoints"
    endpoints = (parsed.path.startswith(prefix) and parsed.path.endswith(suffix)
                 and _MODEL_ID.fullmatch(unquote(parsed.path[len(prefix):-len(suffix)])))
    if (parsed.scheme != "https" or parsed.netloc != "openrouter.ai" or parsed.fragment
            or (url != _ALL_MODELS and (not endpoints or parsed.query))
            or type(max_bytes) is not int or not 0 < max_bytes <= _MAX_MODELS_BYTES):
        raise ValueError("invalid OpenRouter metadata location")

    connection = HTTPSConnection("openrouter.ai", timeout=5)
    try:
        target = parsed.path + ("?" + parsed.query if parsed.query else "")
        connection.request("GET", target, headers={"Accept": "application/json"})
        with connection.getresponse() as response:
            if response.status in (429, 503):
                delay = _retry_after(response.getheader("Retry-After"))
                if delay is not None:
                    raise ProviderReadCooldown(delay)
            if response.status != 200:
                return {"status": response.status, "body": {}}
            media = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
            if media != "application/json":
                raise Hold("openrouter_catalogue_response_media")
            return {"status": response.status, "body": decode(response.read(max_bytes + 1), limit=max_bytes)}
    except (OSError, HTTPException):
        raise Hold("openrouter_catalogue_unavailable") from None
    finally:
        connection.close()


async def read_openrouter_public_metadata(url, *, max_bytes):
    """Use the official HTTPS endpoints without credentials or redirects."""
    return await asyncio.to_thread(_read_public_metadata, url, max_bytes)


def _string(value):
    return value if type(value) is str and value else None


def _name_list(value):
    if type(value) is list and all(_string(item) is not None for item in value):
        return sorted(set(value))
    return None


def _positive_int(value):
    return value if type(value) is int and value > 0 else None


def _price_field(value):
    if type(value) is not str:
        return {"value": None, "state": "invalid"}
    if not _PRICE.fullmatch(value):
        return {"value": value, "state": "invalid"}
    significand = re.split("[eE]", value, maxsplit=1)[0]
    return {"value": value, "state": "zero" if not significand.strip("0.") else "nonzero"}


def _pricing(value):
    prices = value if type(value) is dict else {}
    fields = {
        name: _price_field(prices[name]) if name in prices else {"value": None, "state": "missing"}
        for name in sorted(_REQUIRED_PRICES | (prices.keys() - {"discount"}))
    }
    states = {item["state"] for item in fields.values()}
    if "nonzero" in states:
        state = "nonzero-reported"
    elif states == {"zero"}:
        state = "explicit-zero"
    else:
        state = "invalid" if "invalid" in states or (value is not None and type(value) is not dict) else "incomplete"
    discount = prices.get("discount")
    return {
        "state": state, "fields": fields,
        "discount": discount if type(discount) in (int, float, str) else None,
    }


def _capabilities(parameters):
    return {
        name: None if parameters is None else name in parameters
        for name in ("tools", "response_format", "structured_outputs")
    }


def _valid_optional_fields(row, *, model=False):
    pricing, parameters = row.get("pricing"), row.get("supported_parameters")
    if pricing is not None and type(pricing) is not dict:
        return False
    if parameters is not None and _name_list(parameters) is None:
        return False
    architecture = row.get("architecture")
    return not model or architecture is None or (
        type(architecture) is dict
        and all(architecture.get(key) is None or _name_list(architecture[key]) is not None
                for key in ("input_modalities", "output_modalities"))
    )


def _endpoint(endpoint):
    name = _string(endpoint.get("name"))
    versioned_model_id = name.rsplit(" | ", maxsplit=1)[-1] if name else None
    parameters = _name_list(endpoint.get("supported_parameters"))
    return {
        "id": _string(endpoint.get("id")),
        "name": name,
        "versioned_model_id": versioned_model_id if _model_id(versioned_model_id) else None,
        "provider_name": _string(endpoint.get("provider_name")),
        "tag": _string(endpoint.get("tag")),
        "model_id": _string(endpoint.get("model_id")),
        "model_name": _string(endpoint.get("model_name")),
        "service_tier": _string(endpoint.get("service_tier")),
        "quantization": _string(endpoint.get("quantization")),
        "context_length": _positive_int(endpoint.get("context_length")),
        "max_completion_tokens": _positive_int(endpoint.get("max_completion_tokens")),
        "max_prompt_tokens": _positive_int(endpoint.get("max_prompt_tokens")),
        "supported_parameters": parameters,
        "capabilities": _capabilities(parameters),
        "pricing": _pricing(endpoint.get("pricing")),
        "status": endpoint.get("status") if type(endpoint.get("status")) in (str, int) else None,
        "deprecated": endpoint.get("deprecated") if type(endpoint.get("deprecated")) is bool else None,
        "expiration_date": _string(endpoint.get("expiration_date")),
    }


def _endpoints(observation, model_id):
    if observation is None:
        return {"state": "unobserved", "http_status": None, "model_id": None, "records": []}
    if type(observation) is not dict:
        return {"state": "malformed", "http_status": None, "model_id": None, "records": []}
    status = observation.get("status")
    if type(status) is not int:
        status = None
    body = observation.get("body", observation)
    data = body.get("data") if type(body) is dict else None
    returned_id = _string(data.get("id")) if type(data) is dict else None
    rows = data.get("endpoints") if type(data) is dict else None
    records = []
    malformed_count = 0
    if status is not None and status != 200:
        state = {404: "not-found", 410: "gone"}.get(status, "unavailable")
    elif returned_id and returned_id != model_id:
        state = "identity-mismatch"
    elif type(rows) is not list or len(rows) > _MAX_ENDPOINTS or not returned_id:
        state = "malformed"
    else:
        unique = {}
        for row in rows:
            try:
                if (
                    type(row) is not dict
                    or not _valid_optional_fields(row)
                    or not any(_string(row.get(field))
                               for field in ("id", "name", "tag", "model_id", "provider_name"))
                ):
                    raise ValueError("Endpoint identity unavailable")
                record = _endpoint(row)
                unique[qualification_fingerprint(record)] = record
            except ValueError:
                malformed_count += 1
        records = [unique[key] for key in sorted(unique)]
        state = (
            ("partial" if records else "malformed") if malformed_count else
            ("observed" if records else "empty")
        )
    result = {"state": state, "http_status": status, "model_id": returned_id, "records": records}
    if malformed_count:
        result["quarantined_rows"] = malformed_count
    return result


def _model_id(value):
    return type(value) is str and len(value) <= 192 and _MODEL_ID.fullmatch(value) is not None


def _bare_zero_priced(row):
    prices = _pricing(row.get("pricing"))
    fields = prices["fields"]
    return (
        prices["state"] in {"explicit-zero", "incomplete"}
        and fields["prompt"]["state"] == fields["completion"]["state"] == "zero"
    )


def normalize_openrouter_catalogue(models, *, endpoint_observations=None, exclusions=None):
    """Return metadata-only records keyed by the exact advertised OpenRouter ID.

    Accept a Models API body, optional separate model-keyed endpoint bodies
    (or observations of the form {"status": 404, "body": ...}), and explicit
    exclusion reasons keyed by model ID. Excluded IDs absent from this response
    are retained with advertised=False. This API makes no network requests.
    """
    records, _ = _project_catalogue(models, endpoint_observations, exclusions)
    return records


def _project_catalogue(models, endpoint_observations, exclusions):
    if type(models) is not dict or type(models.get("data")) is not list or len(models["data"]) > _MAX_MODELS:
        raise ValueError("OpenRouter catalogue requires an observed models data list")
    endpoint_observations = {} if endpoint_observations is None else endpoint_observations
    exclusions = {} if exclusions is None else exclusions
    if type(endpoint_observations) is not dict or type(exclusions) is not dict or any(
        not _model_id(key) or not _string(reason) for key, reason in exclusions.items()
    ):
        raise ValueError("Endpoint observations and explicit model exclusions require object mappings")

    records = {}
    source = {}
    seen = set()
    quarantined = 0
    for row in models["data"]:
        if type(row) is not dict or not _model_id(row.get("id")):
            quarantined += 1
            continue
        model_id = row["id"]
        if model_id in seen:
            source.pop(model_id, None)
            quarantined += 1
            continue
        seen.add(model_id)
        if not _valid_optional_fields(row, model=True):
            quarantined += 1
            continue
        if model_id in _ALIASES or model_id.endswith(":free") or model_id in exclusions or _bare_zero_priced(row):
            source[model_id] = row

    for model_id in sorted(source.keys() | exclusions.keys()):
        row = source.get(model_id, {})
        alias = model_id in _ALIASES
        architecture = row.get("architecture")
        architecture = architecture if type(architecture) is dict else {}
        inputs = _name_list(architecture.get("input_modalities"))
        outputs = _name_list(architecture.get("output_modalities"))
        parameters = _name_list(row.get("supported_parameters"))
        capabilities = _capabilities(parameters)
        stage_hints = []
        if inputs is not None and outputs is not None and "text" in inputs and "text" in outputs:
            stage_hints.append("assess")
            if capabilities["tools"]:
                stage_hints.append("investigate")
            if capabilities["response_format"] or capabilities["structured_outputs"]:
                stage_hints.append("independent-review")

        exclusion = exclusions.get(model_id)
        if not exclusion:
            if model_id == "openrouter/auto":
                exclusion = "dynamic-router-may-select-paid-models"
            elif model_id == "openrouter/free":
                exclusion = "dynamic-router-no-exact-model"
            elif row.get("deprecated") is True:
                exclusion = "model-deprecated"
            elif (inputs is not None and "text" not in inputs) or (outputs is not None and "text" not in outputs):
                exclusion = "outside-current-text-runner"

        record = {
            "id": model_id,
            "advertised": model_id in source,
            "kind": (
                "router-alias" if alias else "variant-alias" if model_id.startswith("~")
                else "free-variant" if model_id.endswith(":free") else "zero-token-pricing"
                if _bare_zero_priced(row) else "explicit-exclusion"
            ),
            "exclusion": exclusion,
            "canonical_slug": _string(row.get("canonical_slug")),
            "hugging_face_id": _string(row.get("hugging_face_id")),
            "created": _positive_int(row.get("created")),
            "version": _string(row.get("version")),
            "alias_target": _string(row.get("alias_target")),
            "api_endpoints": _name_list(row.get("endpoints")),
            "deprecated": row.get("deprecated") if type(row.get("deprecated")) is bool else None,
            "expiration_date": _string(row.get("expiration_date")),
            "input_modalities": inputs,
            "output_modalities": outputs,
            "context_length": _positive_int(row.get("context_length")),
            "supported_parameters": parameters,
            "capabilities": capabilities,
            "pricing": _pricing(row.get("pricing")),
            "stage_hints": stage_hints,
        }
        model_fingerprint = qualification_fingerprint(record)
        record["endpoints"] = _endpoints(endpoint_observations.get(model_id), model_id)
        records[model_id] = {
            **record, "model_fingerprint": model_fingerprint, "fingerprint": qualification_fingerprint(record),
        }
    return records, quarantined


def _aggregate(observation):
    if type(observation) is not dict:
        raise ValueError("OpenRouter aggregate observation is missing")
    if "status" in observation and observation["status"] != 200:
        raise ValueError("OpenRouter aggregate GET did not succeed")
    data = observation.get("body", observation)
    if type(data) is not dict or any(data.get(key) for key in ("has_more", "next", "next_cursor")):
        raise ValueError("OpenRouter aggregate observation is partial")
    return data


class OpenRouterCatalogueReader:
    """An existing discovery-cycle reader. The injected GET enforces byte limits.

    `get_json(url, max_bytes=...)` returns a Models or Endpoints JSON object, or
    an HTTP observation `{"status": int, "body": ...}`. It may raise the existing
    `ProviderReadCooldown`. Endpoint data remains diagnostic during a refresh or
    read failure. Only the owning stage's qualification proves dispatch.
    """

    def __init__(
        self, get_json=read_openrouter_public_metadata, *, clock, planner, exclusions=None,
        aggregate_seconds=300, endpoint_seconds=1800, endpoint_batch=4,
    ):
        if (
            not callable(get_json) or not callable(clock)
            or type(planner) is not ProviderCatalogueRefresh
            or any(type(value) not in (int, float) or not isfinite(value) or value <= 0
                   for value in (aggregate_seconds, endpoint_seconds))
            or type(endpoint_batch) is not int or not 1 <= endpoint_batch <= 16
        ):
            raise ValueError("Invalid bounded OpenRouter catalogue reader")
        self._get_json, self._clock, self._planner = get_json, clock, planner
        self._exclusions = deepcopy(exclusions)
        self._aggregate_seconds, self._endpoint_seconds = aggregate_seconds, endpoint_seconds
        self._endpoint_batch = endpoint_batch
        self._next_aggregate = self._endpoint_resume = float("-inf")
        self._aggregate_observed_at = None
        self._aggregate_state = "unobserved"
        self._models, self._model_delta = {}, None
        self._planner_records = {record.identity: record for record in planner.status(now=clock()).records}
        self._last_good, self._attempts = {}, {}
        self._fresh_models, self._partial_endpoints = set(), {}
        self._quarantined_models = 0

    def metadata_adapter(self, route_id):
        """Mount via NormalProviderDiscovery.diagnostics, under its existing poll."""
        return MetadataAdapter(route_id, self.read, self.describe)

    async def _refresh_aggregate(self, now):
        self._next_aggregate = now + self._aggregate_seconds
        try:
            observation = await self._get_json(_ALL_MODELS, max_bytes=_MAX_MODELS_BYTES)
            models, quarantined = _project_catalogue(_aggregate(observation), None, self._exclusions)
        except ProviderReadCooldown as cooldown:
            self._next_aggregate = max(self._next_aggregate, now + cooldown.delay_seconds)
            self._endpoint_resume = max(self._endpoint_resume, now + cooldown.delay_seconds)
            self._aggregate_state = "throttled"
        except (Hold, OSError, ValueError, TimeoutError):
            self._aggregate_state = "latched"
        else:
            self._fresh_models = {key for key, model in models.items() if model["advertised"]}
            self._quarantined_models = quarantined
            if quarantined:
                # Unknown or duplicate rows do not establish any absence.
                # Keep original rows while ingesting valid new and changed neighbors.
                models = {
                    **self._models,
                    **{key: model for key, model in models.items()
                       if model["advertised"] or key not in self._models},
                }
            self._models = models
            self._aggregate_observed_at = now
            self._aggregate_state = "partial" if quarantined else "observed"
            self._last_good = {key: value for key, value in self._last_good.items() if key in models}
            self._attempts = {key: value for key, value in self._attempts.items() if key in models}
            self._partial_endpoints = {key: value for key, value in self._partial_endpoints.items() if key in models}

    def _endpoint_due(self, now):
        candidates = []
        for model_id, model in self._models.items():
            if model_id not in self._fresh_models or model_id == "openrouter/auto":
                continue
            fingerprint = model["model_fingerprint"]
            last_attempt = self._attempts.get(model_id)
            if last_attempt is None or last_attempt[0] != fingerprint:
                candidates.append((float("-inf"), model_id))
            elif now - last_attempt[1] >= (
                self._endpoint_seconds if last_attempt[2] in ("observed", "empty") else self._aggregate_seconds
            ):
                candidates.append((last_attempt[1], model_id))
        return [model_id for _, model_id in sorted(candidates)[:self._endpoint_batch]]

    async def _refresh_endpoint(self, model_id, now):
        fingerprint = self._models[model_id]["model_fingerprint"]
        # Record the attempt before yielding: cancellation must not cause a tight retry loop.
        self._attempts[model_id] = (fingerprint, now, "interrupted", None)
        author, slug = model_id.split("/")
        url = f"{_BASE}/{quote(author, safe='')}/{quote(slug, safe='')}/endpoints"
        try:
            response = await self._get_json(url, max_bytes=_MAX_ENDPOINT_BYTES)
            latest = _endpoints(response, model_id)
        except ProviderReadCooldown as cooldown:
            self._endpoint_resume = max(self._endpoint_resume, now + cooldown.delay_seconds)
            self._next_aggregate = max(self._next_aggregate, now + cooldown.delay_seconds)
            self._attempts[model_id] = (fingerprint, now, "throttled", None)
            return False
        except (Hold, OSError, ValueError, TimeoutError):
            latest = {"state": "unavailable", "http_status": None, "model_id": None, "records": []}
        self._attempts[model_id] = (fingerprint, now, latest["state"], latest["http_status"])
        if latest["state"] in ("observed", "empty"):
            self._last_good[model_id] = (fingerprint, now, latest)
            self._partial_endpoints.pop(model_id, None)
        elif latest.get("quarantined_rows"):
            self._partial_endpoints[model_id] = (fingerprint, {**latest, "observed_at": now})
        return True

    async def read(self):
        now = self._clock()
        if now >= self._next_aggregate:
            await self._refresh_aggregate(now)
        if now >= self._endpoint_resume and self._aggregate_state in ("observed", "partial"):
            for model_id in self._endpoint_due(now):
                if not await self._refresh_endpoint(model_id, now):
                    break
        self._update_planner(now)
        return self._snapshot(now)

    def _update_planner(self, now):
        if self._aggregate_state not in ("observed", "partial"):
            self._model_delta = self._planner.observe(None, now=now)
            return
        snapshot = self._snapshot(now)
        if snapshot["aggregate_state"] == "latched":
            self._model_delta = self._planner.observe(None, now=now)
            return
        if snapshot["aggregate_state"] == "observed":
            self._planner_records = {
                key: record for key, record in self._planner_records.items()
                if key in snapshot["records"] and snapshot["records"][key]["advertised"]
                and snapshot["records"][key]["exclusion"] is None
            }
        for model_id, model in snapshot["records"].items():
            if (
                model["exclusion"] is None
                and model["endpoint_evidence"]["state"] == "observed"
                and model["endpoints"]["state"] == "observed"
            ):
                self._planner_records[model_id] = CatalogueRecord(model_id, model["fingerprint"])
        self._model_delta = self._planner.observe(tuple(self._planner_records.values()), now=now)

    def _snapshot(self, now):
        records = {}
        aggregate_state = self._aggregate_state
        if aggregate_state in ("observed", "partial") and now - self._aggregate_observed_at >= self._aggregate_seconds:
            aggregate_state = "latched"
        for model_id, model in self._models.items():
            record = dict(model)
            last_good = self._last_good.get(model_id)
            last_attempt = self._attempts.get(model_id)
            if last_good:
                fingerprint, observed_at, endpoints = last_good
                record["endpoints"] = endpoints
                record["fingerprint"] = qualification_fingerprint({
                    key: value for key, value in record.items() if key not in ("model_fingerprint", "fingerprint")
                })
                usable = (
                    aggregate_state in ("observed", "partial") and model_id in self._fresh_models
                    and fingerprint == model["model_fingerprint"]
                    and now - observed_at < self._endpoint_seconds
                    and last_attempt[2] in ("observed", "empty")
                )
                state = "observed" if usable else "latched"
            else:
                observed_at, state = None, "unobserved"
            record["endpoint_evidence"] = {
                "state": state, "observed_at": observed_at,
                "last_attempt_at": last_attempt[1] if last_attempt else None,
                "last_attempt_state": last_attempt[2] if last_attempt else None,
                "last_http_status": last_attempt[3] if last_attempt else None,
            }
            record["endpoint_valid_until"] = observed_at + self._endpoint_seconds if state == "observed" else None
            partial = self._partial_endpoints.get(model_id)
            if partial and partial[0] == model["model_fingerprint"]:
                record["partial_endpoint_observation"] = partial[1]
            records[model_id] = record
        return {
            "aggregate_state": aggregate_state,
            "aggregate_observed_at": self._aggregate_observed_at,
            "aggregate_valid_until": (
                self._aggregate_observed_at + self._aggregate_seconds
                if aggregate_state in ("observed", "partial") else None
            ),
            "quarantined_model_rows": self._quarantined_models,
            "catalogue_delta": self._model_delta,
            "records": deepcopy(records),
        }

    def describe(self, evidence, *, now):
        # A cancelled delivery poll may clear its external observation. Our
        # in-memory diagnostic still identifies retained data as such.
        snapshot = self._snapshot(now)
        if evidence is None and snapshot["aggregate_state"] in ("observed", "partial"):
            snapshot["aggregate_state"] = "latched"
            for record in snapshot["records"].values():
                if record["endpoint_evidence"]["state"] == "observed":
                    record["endpoint_evidence"]["state"] = "latched"
        if snapshot["catalogue_delta"] is not None:
            snapshot["catalogue_delta"] = asdict(snapshot["catalogue_delta"])
        return {
            **snapshot, "provider": "openrouter", "account_observation": None,
            "metadata_state": "catalogue-" + snapshot["aggregate_state"],
            "dispatch_hold": "metadata-only-catalogue-refresh",
        }
