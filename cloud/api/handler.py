"""HTTP API payload 2.0 handler for authenticated ThinkAlpha reads."""

from functools import cache
import json
import logging
import os
import re
from time import time_ns
from urllib.parse import parse_qsl
from uuid import uuid4

from botocore.config import Config
from botocore.exceptions import ClientError, ConnectionError, HTTPClientError

from api import serializers
from api.cursor import Cursors
from api.store import ReadStore
from api_index import NANOSECOND_OFFSET, split_order, telemetry_order
from validation_v1 import InvalidData, timestamp_ns, valid_id


LOG = logging.getLogger(__name__)
LOG.setLevel(logging.INFO)
ROOT = "GET /v1/machines"
MACHINE = ROOT + "/{machine_id}"
HEALTH = "GET /v1/health"
STATUS = MACHINE + "/status"
LATEST = MACHINE + "/telemetry/latest"
HISTORY = MACHINE + "/telemetry"
BLOCKS = MACHINE + "/experiments/{experiment_id}/blocks"
ROUTES = {HEALTH, ROOT, STATUS, LATEST, HISTORY, BLOCKS}
MAX_RANGE_NS = 31 * 86400 * serializers.NS
IDENTITY = re.compile(r"(?:AROA|AIDA)[A-Z0-9]{12,32}")
REQUEST_ID = re.compile(r"[A-Za-z0-9_+=/-]{1,128}")
RECOVERABLE = {"ThrottlingException", "ProvisionedThroughputExceededException", "RequestLimitExceeded",
               "Throttling", "RequestTimeout", "InternalServerError", "ServiceUnavailable", "LimitExceededException"}


class ApiError(Exception):
    def __init__(self, status, code, message):
        self.status = status
        self.code = code
        self.message = message


def object_or_empty(value):
    return value if isinstance(value, dict) else {}


def request_id(event):
    candidate = object_or_empty(object_or_empty(event).get("requestContext")).get("requestId")
    return candidate if isinstance(candidate, str) and REQUEST_ID.fullmatch(candidate) else uuid4().hex


def response(status, request, document):
    headers = {"content-type": "application/json", "cache-control": "no-store", "x-request-id": request,
               "x-content-type-options": "nosniff"}
    if status == 503:
        headers["retry-after"] = "1"
    return {"statusCode": status, "headers": headers,
            "body": json.dumps({"api_version": "v1", "request_id": request, **document},
                               separators=(",", ":"), allow_nan=False)}


def query_params(raw, allowed):
    if not isinstance(raw, str) or len(raw) > 2048:
        raise ApiError(400, "INVALID_QUERY", "Invalid query string.")
    try:
        pairs = parse_qsl(raw, keep_blank_values=True, max_num_fields=4, strict_parsing=True, errors="strict")
    except ValueError:
        raise ApiError(400, "INVALID_QUERY", "Invalid query string.") from None
    values = dict(pairs)
    if len(pairs) != len(values) or set(values) - allowed:
        raise ApiError(400, "INVALID_QUERY", "Unknown or repeated query parameter.")
    return values


def period(params):
    try:
        start, end = (timestamp_ns(params.get(key)) for key in ("from", "to"))
    except InvalidData:
        raise ApiError(400, "INVALID_TIMESTAMP", "Provide from and to in UTC ISO 8601 ending in Z.") from None
    if not 0 < end - start <= MAX_RANGE_NS:
        raise ApiError(400, "INVALID_RANGE", "The time range must be positive and at most 31 days.")
    return start, end


def position_as_value(route, position):
    head, tail = split_order(position)
    if route == HISTORY:
        return [int(head) - NANOSECOND_OFFSET, tail]
    return [head, int(tail)]


def value_as_position(route, value):
    head, tail = value
    if route == HISTORY and type(head) is int and valid_id(tail):
        return telemetry_order(head, tail)
    if route == BLOCKS and valid_id(head) and type(tail) is int and 0 <= tail < 2**53:
        return f"{head}#{tail:016d}"
    raise ValueError("Invalid index position")


class Api:
    def __init__(self, store, project, machines, grants, cursors, stale_seconds=180, max_page=100, clock=time_ns):
        if not (0 < max_page <= 100 and stale_seconds > 0 and machines and all(valid_id(m) for m in machines)):
            raise ValueError("Invalid API configuration")
        if not isinstance(grants, dict) or any(not IDENTITY.fullmatch(key) or not isinstance(values, list)
                                               or any(not isinstance(m, str) or m not in machines for m in values)
                                               for key, values in grants.items()):
            raise ValueError("Invalid API authorization configuration")
        self.store = store
        self.project = project
        self.machines = frozenset(machines)
        self.grants = grants
        self.cursors = cursors
        self.stale_seconds = stale_seconds
        self.max_page = max_page
        self.clock = clock

    def authorize(self, context):
        auth = object_or_empty(object_or_empty(context.get("authorizer")).get("iam"))
        account, user_id, arn, access_key = (auth.get(key) for key in ("accountId", "userId", "userArn", "accessKey"))
        if not all(isinstance(field, str) and field for field in (account, user_id, arn, access_key)):
            raise ApiError(401, "UNAUTHENTICATED", "An AWS SigV4 identity is required.")
        principal = user_id.split(":", 1)[0]
        trusted_arn = arn.startswith((f"arn:aws:sts::{self.project}:assumed-role/", f"arn:aws:iam::{self.project}:user/"))
        if account != self.project or not trusted_arn or principal not in self.grants:
            raise ApiError(403, "FORBIDDEN", "The caller has no API access.")
        # The access-key ID scopes a cursor to the current signing session. It is never logged or returned.
        return (account, user_id, arn, access_key), self.grants[principal]

    def page(self, params, scope, now):
        raw_limit = params.get("limit", str(min(25, self.max_page)))
        if not re.fullmatch(r"[1-9][0-9]{0,2}", raw_limit) or int(raw_limit) > self.max_page:
            raise ApiError(400, "INVALID_LIMIT", "The page limit is outside the allowed range.")
        limit = int(raw_limit)
        scoped_query = [*scope, limit]
        position = None
        if "cursor" in params:
            try:
                value = self.cursors.read(params["cursor"], scoped_query, now)
                position = value_as_position(scope[1], value)
            except (ValueError, TypeError):
                raise ApiError(400, "INVALID_CURSOR", "The cursor is invalid for this request or has expired.") from None
        return limit, scoped_query, position

    def latest(self, machine, now):
        position = None
        for _ in range(4):
            # A delayed TTL removal can leave expired rows at the front of the index.
            items, position = self.store.telemetry(machine, None, now + 1, 50, now // serializers.NS, position)
            if items:
                return serializers.telemetry(items[0], now)
            if position is None:
                raise ApiError(404, "TELEMETRY_MISSING", "No retained telemetry is available.")
        raise ApiError(503, "READ_LIMIT_REACHED", "Telemetry is temporarily unavailable.")

    def dispatch(self, event):
        request = object_or_empty(event)
        context = object_or_empty(request.get("requestContext"))
        if request.get("version") != "2.0" or object_or_empty(context.get("http")).get("method") != "GET":
            raise ApiError(404, "ROUTE_NOT_FOUND", "The route does not exist.")
        caller, machines = self.authorize(context)
        route = request.get("routeKey")
        if not isinstance(route, str) or route not in ROUTES:
            raise ApiError(404, "ROUTE_NOT_FOUND", "The route does not exist.")
        extra = {"from", "to"} if route == HISTORY else set()
        allowed = {"limit", "cursor"} | extra if route in {HISTORY, BLOCKS} else set()
        params = query_params(request.get("rawQueryString", ""), allowed)
        if route == HEALTH:
            return {"status": "ok"}
        if route == ROOT:
            return {"items": [{"machine_id": machine} for machine in sorted(set(machines))]}
        path = object_or_empty(request.get("pathParameters"))
        machine = path.get("machine_id")
        if not valid_id(machine):
            raise ApiError(400, "INVALID_MACHINE", "Invalid machine ID.")
        if machine not in self.machines:
            raise ApiError(404, "MACHINE_NOT_FOUND", "The machine does not exist.")
        if machine not in machines:
            raise ApiError(403, "FORBIDDEN", "The caller has no access to this machine.")
        now = self.clock()
        now_seconds = now // serializers.NS
        if route == STATUS:
            return serializers.status(machine, self.store.status(machine), now, self.stale_seconds)
        if route == LATEST:
            return self.latest(machine, now)
        if route == HISTORY:
            start, end = period(params)
            limit, scope, position = self.page(params, [caller, route, machine, start, end], now_seconds)
            items, next_position = self.store.telemetry(machine, start, end, limit, now_seconds, position)
            data = [serializers.telemetry(item, now) for item in items]
        else:
            experiment = path.get("experiment_id")
            if not valid_id(experiment):
                raise ApiError(400, "INVALID_EXPERIMENT", "Invalid experiment ID.")
            limit, scope, position = self.page(params, [caller, route, machine, experiment], now_seconds)
            items, next_position = self.store.complete_blocks(machine, experiment, limit, position)
            data = [serializers.block(item) for item in items]
        cursor = self.cursors.issue(scope, position_as_value(route, next_position), now_seconds) if next_position else None
        return {"items": data, "next_cursor": cursor}

    def handle(self, event):
        return handle_request(event, lambda: self)


def handle_request(event, make_api):
    correlation = request_id(event)
    route = object_or_empty(event).get("routeKey")
    safe_route = route if isinstance(route, str) and route in ROUTES else "unknown"
    try:
        result = response(200, correlation, {"data": make_api().dispatch(event)})
    except ApiError as error:
        result = response(error.status, correlation, {"error": {"code": error.code, "message": error.message}})
    except ClientError as error:
        details = error.response.get("Error", {})
        transient = details.get("Code") in RECOVERABLE or error.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0) >= 500
        result = service_error(correlation, transient)
    except (ConnectionError, HTTPClientError):
        result = service_error(correlation, True)
    except Exception:
        result = service_error(correlation, False)
    LOG.info(json.dumps({"request_id": correlation, "route": safe_route, "status": result["statusCode"]}))
    return result


def service_error(correlation, transient):
    status, code, message = ((503, "SERVICE_UNAVAILABLE", "The read service is temporarily unavailable.") if transient else
                             (500, "INTERNAL_ERROR", "The request could not be completed."))
    return response(status, correlation, {"error": {"code": code, "message": message}})


@cache
def _api():
    import boto3

    config = Config(connect_timeout=0.5, read_timeout=1.5, retries={"total_max_attempts": 2, "mode": "standard"})
    ddb = boto3.resource("dynamodb", config=config)
    store = ReadStore(*(ddb.Table(os.environ[key]) for key in ("METADATA_TABLE", "EVENT_TABLE", "BLOCK_TABLE")))
    return Api(store, os.environ["PROJECT_ID"], os.environ["MACHINE_IDS"].split(","),
               json.loads(os.environ["READER_GRANTS"]), Cursors(bytes.fromhex(os.environ["CURSOR_KEY"])),
               int(os.environ["OFFLINE_THRESHOLD_SECONDS"]), int(os.environ["MAX_PAGE_SIZE"]))


def lambda_handler(event, context):
    return handle_request(event, _api)
