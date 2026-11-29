"""HTTP request construction and shared sync/async operation response handling."""

from contextlib import contextmanager
from math import isfinite
from threading import Lock
from types import TracebackType
from typing import (
    Any,
    Callable,
    Iterator,
    Mapping,
    Protocol,
    Sequence,
    TypedDict,
    TypeVar,
    overload,
)
from urllib.parse import unquote_plus, urljoin, urlsplit

import anyio
import httpx
from httpx import AsyncClient, Client, Request, Response
from pydantic import BaseModel, ValidationError
from rfc3986_validator import validate_rfc3986

from open_payments_sdk.errors import (
    ConfigurationError,
    HTTPError,
    InputError,
    ResponseError,
    TransportError,
    TransportTimeoutError,
    _schema_fields,
    _validation_issues,
)
from open_payments_sdk.utils.utils import (
    get_default_covered_components,
    get_default_headers,
)
from open_payments_sdk.utils.urls import validate_request_url

T = TypeVar("T", bound=BaseModel)

_HeaderInput = (
    httpx.Headers
    | Mapping[str, str]
    | Mapping[bytes, bytes]
    | Sequence[tuple[str, str]]
    | Sequence[tuple[bytes, bytes]]
)


class _ResponseSender(Protocol):
    def send(self, request: httpx.Request) -> httpx.Response: ...


class _AsyncResponseSender(Protocol):
    async def send(self, request: httpx.Request) -> httpx.Response: ...


class _ResponseMetadata(TypedDict):
    method: str
    url: httpx.URL
    status: int


def _status_error(
    response: httpx.Response, request: httpx.Request
) -> HTTPError | ResponseError:
    metadata: _ResponseMetadata = dict(
        method=request.method, url=request.url, status=response.status_code
    )
    if not 400 <= response.status_code < 600:
        locations = response.headers.get_list("location")
        return ResponseError(
            **metadata,
            reason="unexpected_status",
            location=(
                locations[0]
                if 300 <= response.status_code < 400 and len(locations) == 1
                else None
            ),
        )
    code = description = details = None
    try:
        payload = response.json()
    except (ValueError, UnicodeError, RecursionError, httpx.ResponseNotRead):
        payload = None
    if isinstance(payload, dict):
        error = payload.get("error")
        if isinstance(error, dict):
            code = error.get("code")
            description = error.get("description")
            details = error.get("details")
        elif isinstance(error, str):
            # GNAP also permits an error-code string (RFC 9635 section 3.6).
            code = error
    return HTTPError(
        **metadata,
        code=code if isinstance(code, str) else None,
        description=description if isinstance(description, str) else None,
        details=details if isinstance(details, dict) else None,
    )


@contextmanager
def _transport_errors(request: httpx.Request) -> Iterator[None]:
    """Normalize transport failures for both synchronous and awaited dispatch."""
    try:
        yield
    except httpx.HTTPStatusError as error:
        raise _status_error(error.response, request) from None
    except httpx.TimeoutException:
        raise TransportTimeoutError(method=request.method, url=request.url) from None
    except httpx.UnsupportedProtocol:
        raise InputError(
            method=request.method, url=request.url, reason="protocol"
        ) from None
    except httpx.DecodingError:
        raise ResponseError(
            method=request.method, url=request.url, reason="encoding"
        ) from None
    except httpx.InvalidURL:
        # HTTPX prepares response.next_request even with redirects disabled.
        # A malformed Location can therefore fail before it returns a response.
        raise ResponseError(
            method=request.method, url=request.url, reason="response_url"
        ) from None
    except httpx.RequestError:
        raise TransportError(method=request.method, url=request.url) from None


def _send(
    client: _ResponseSender, request: httpx.Request, **options: Any
) -> httpx.Response:
    """Normalize native and legacy injected HTTP-client failures once."""
    with _transport_errors(request):
        response = client.send(request=request, **options)
    if not 200 <= response.status_code < 300:
        raise _status_error(response, request)
    return response


async def _async_send(
    client: _AsyncResponseSender, request: httpx.Request, **options: Any
) -> httpx.Response:
    """Await one native send without retrying or swallowing cancellation."""
    with _transport_errors(request):
        response = await client.send(request=request, **options)
    if not 200 <= response.status_code < 300:
        raise _status_error(response, request)
    return response


@overload
def _request_result(
    client: _ResponseSender,
    request: httpx.Request,
    response_model: type[T],
    *,
    expected_status: int = 200,
) -> T: ...


@overload
def _request_result(
    client: _ResponseSender,
    request: httpx.Request,
    response_model: None,
    *,
    expected_status: int = 200,
) -> None: ...


def _request_result(
    client: _ResponseSender,
    request: httpx.Request,
    response_model: type[T] | None,
    *,
    expected_status: int = 200,
) -> T | None:
    response = _send(client, request)
    return _response_result(
        response, request, response_model, expected_status=expected_status
    )


def _response_result(
    response: httpx.Response,
    request: httpx.Request,
    response_model: type[T] | None,
    *,
    expected_status: int = 200,
) -> T | None:
    """Apply the same status, JSON and schema contract after either kind of I/O."""
    metadata: _ResponseMetadata = dict(
        method=request.method, url=request.url, status=response.status_code
    )
    if response.status_code != expected_status:
        raise ResponseError(**metadata, reason="unexpected_status")
    if response_model is None:
        # 204 acknowledgements have no JSON body to decode.
        return None
    try:
        payload = response.json()
    except (ValueError, UnicodeError, RecursionError, httpx.ResponseNotRead):
        raise ResponseError(**metadata, reason="json") from None
    try:
        return response_model.model_validate(payload)
    except ValidationError as error:
        raise ResponseError(
            **metadata,
            reason="validation",
            validation_errors=_validation_issues(error, _schema_fields(response_model)),
        ) from None


@overload
async def _async_request_result(
    client: _AsyncResponseSender,
    request: httpx.Request,
    response_model: type[T],
    *,
    expected_status: int = 200,
) -> T: ...


@overload
async def _async_request_result(
    client: _AsyncResponseSender,
    request: httpx.Request,
    response_model: None,
    *,
    expected_status: int = 200,
) -> None: ...


async def _async_request_result(
    client: _AsyncResponseSender,
    request: httpx.Request,
    response_model: type[T] | None,
    *,
    expected_status: int = 200,
) -> T | None:
    response = await _async_send(client, request)
    return _response_result(
        response, request, response_model, expected_status=expected_status
    )


class _NotGiven:
    """Distinguish missing call options from invalid explicit null inputs."""


_NOT_GIVEN = _NotGiven()


class _RequestSigner(Protocol):
    def get_auth_header(self, access_token: str) -> dict[str, str]: ...

    def set_content_digest(self, request: Request) -> Request: ...

    def sign_request(
        self, message: Request, covered_component_ids: Sequence[str]
    ) -> Request: ...


def _model_payload(
    value: BaseModel | _NotGiven, kind: str, expected: type[BaseModel]
) -> dict[str, Any]:
    if not isinstance(value, expected):
        raise InputError(reason=kind)
    if kind == "query":
        return value.model_dump(exclude_unset=True, mode="json", by_alias=True)
    return value.model_dump(exclude_unset=True, mode="json")


def _with_query_params(url: str, values: dict[str, Any], model: type[BaseModel]) -> str:
    """Keep provider query bytes while the SDK model owns its declared fields."""
    base, _, query = validate_request_url(url).partition("?")
    names = set(values)
    for name, field in model.model_fields.items():
        names.add(name)
        for alias in (field.alias, field.serialization_alias):
            if alias is not None:
                names.add(alias)
    preserved = [
        part
        for part in (query.split("&") if query else [])
        if unquote_plus(part.partition("=")[0]) not in names
    ]
    encoded = str(httpx.QueryParams(values))
    if encoded:
        preserved.append(encoded)
    return base + "?" + "&".join(preserved)


def _prepare_request(
    client: "_RequestBuilder",
    method: str,
    url: str,
    *,
    body: BaseModel | _NotGiven = _NOT_GIVEN,
    body_model: type[BaseModel] = BaseModel,
    query: BaseModel | _NotGiven = _NOT_GIVEN,
    query_model: type[BaseModel] = BaseModel,
    access_token: str | _NotGiven = _NOT_GIVEN,
    signer: _RequestSigner | None = None,
) -> Request:
    """Serialize once and protect the final request independently of I/O."""
    options: dict[str, Any] = {}
    headers: dict[str, str] = {}
    components: tuple[str, ...] = ()
    if body is not _NOT_GIVEN:
        options["json"] = _model_payload(body, "body", body_model)
        headers.update(get_default_headers())
        components = ("content-type", "content-digest", "content-length")
    if query is not _NOT_GIVEN:
        values = _model_payload(query, "query", query_model)
        if "?" in url:
            # HTTPX params replace an existing URL query. Compose it first so
            # opaque provider parameters survive without decoding/re-encoding.
            url = _with_query_params(url, values, query_model)
        else:
            options["params"] = values
    if access_token is not _NOT_GIVEN:
        if not isinstance(access_token, str):
            raise InputError(reason="access_token")
        if signer is None:
            raise ConfigurationError(reason="signer")
        headers.update(signer.get_auth_header(access_token=access_token))
        components += ("authorization",)
    if body is not _NOT_GIVEN and signer is None:
        raise ConfigurationError(reason="signer")
    if headers:
        options["headers"] = headers
    request = client.build_request(method=method, url=url, **options)
    if signer is not None:
        if body is not _NOT_GIVEN:
            request = signer.set_content_digest(request=request)
        request = signer.sign_request(
            request, (*components, *get_default_covered_components())
        )
    return request


@overload
def _execute_request(
    client: "HttpClientProtocol",
    method: str,
    url: str,
    response_model: type[T],
    *,
    body: BaseModel | _NotGiven = _NOT_GIVEN,
    body_model: type[BaseModel] = BaseModel,
    query: BaseModel | _NotGiven = _NOT_GIVEN,
    query_model: type[BaseModel] = BaseModel,
    access_token: str | _NotGiven = _NOT_GIVEN,
    signer: _RequestSigner | None = None,
    expected_status: int = 200,
) -> T: ...


@overload
def _execute_request(
    client: "HttpClientProtocol",
    method: str,
    url: str,
    response_model: None,
    *,
    body: BaseModel | _NotGiven = _NOT_GIVEN,
    body_model: type[BaseModel] = BaseModel,
    query: BaseModel | _NotGiven = _NOT_GIVEN,
    query_model: type[BaseModel] = BaseModel,
    access_token: str | _NotGiven = _NOT_GIVEN,
    signer: _RequestSigner | None = None,
    expected_status: int = 200,
) -> None: ...


def _execute_request(
    client: "HttpClientProtocol",
    method: str,
    url: str,
    response_model: type[T] | None,
    *,
    body: BaseModel | _NotGiven = _NOT_GIVEN,
    body_model: type[BaseModel] = BaseModel,
    query: BaseModel | _NotGiven = _NOT_GIVEN,
    query_model: type[BaseModel] = BaseModel,
    access_token: str | _NotGiven = _NOT_GIVEN,
    signer: _RequestSigner | None = None,
    expected_status: int = 200,
) -> T | None:
    """Dispatch one prepared request through the shared response boundary."""
    request = _prepare_request(
        client,
        method,
        url,
        body=body,
        body_model=body_model,
        query=query,
        query_model=query_model,
        access_token=access_token,
        signer=signer,
    )
    return _request_result(
        client, request, response_model, expected_status=expected_status
    )


@overload
async def _async_execute_request(
    client: "AsyncHttpClientProtocol",
    method: str,
    url: str,
    response_model: type[T],
    *,
    body: BaseModel | _NotGiven = _NOT_GIVEN,
    body_model: type[BaseModel] = BaseModel,
    query: BaseModel | _NotGiven = _NOT_GIVEN,
    query_model: type[BaseModel] = BaseModel,
    access_token: str | _NotGiven = _NOT_GIVEN,
    signer: _RequestSigner | None = None,
    expected_status: int = 200,
) -> T: ...


@overload
async def _async_execute_request(
    client: "AsyncHttpClientProtocol",
    method: str,
    url: str,
    response_model: None,
    *,
    body: BaseModel | _NotGiven = _NOT_GIVEN,
    body_model: type[BaseModel] = BaseModel,
    query: BaseModel | _NotGiven = _NOT_GIVEN,
    query_model: type[BaseModel] = BaseModel,
    access_token: str | _NotGiven = _NOT_GIVEN,
    signer: _RequestSigner | None = None,
    expected_status: int = 200,
) -> None: ...


async def _async_execute_request(
    client: "AsyncHttpClientProtocol",
    method: str,
    url: str,
    response_model: type[T] | None,
    *,
    body: BaseModel | _NotGiven = _NOT_GIVEN,
    body_model: type[BaseModel] = BaseModel,
    query: BaseModel | _NotGiven = _NOT_GIVEN,
    query_model: type[BaseModel] = BaseModel,
    access_token: str | _NotGiven = _NOT_GIVEN,
    signer: _RequestSigner | None = None,
    expected_status: int = 200,
) -> T | None:
    """Prepare and sign once, then await the shared response boundary."""
    request = _prepare_request(
        client,
        method,
        url,
        body=body,
        body_model=body_model,
        query=query,
        query_model=query_model,
        access_token=access_token,
        signer=signer,
    )
    return await _async_request_result(
        client, request, response_model, expected_status=expected_status
    )


_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_PUBLIC_CREDENTIAL_HEADERS = (
    "authorization",
    "proxy-authorization",
    "cookie",
    "signature",
    "signature-input",
    "content-digest",
)


def _redirect_target(base: httpx.URL, location: str) -> str:
    # Check the raw reference before URL parsers can repair or strip input.
    match = validate_rfc3986(location, rule="URI_reference")
    if match is None or match.end() != len(location) or not location or "#" in location:
        raise InputError(reason="request_url")
    parts = urlsplit(location)
    if parts.scheme:
        target = validate_request_url(location)
    elif location.startswith("//"):
        target = validate_request_url(f"{base.scheme}:{location}")
    else:
        target = urljoin(str(base), location)
        # urllib.urljoin inherits the old query for an explicitly empty '?'.
        if "?" in location and not parts.query:
            target = target.partition("?")[0] + "?"
        target = validate_request_url(target)
    if httpx.URL(target).scheme != "https":
        raise InputError(reason="request_url")
    return target


def _public_request(
    client: "_RequestBuilder", url: str, crossed_origin: bool
) -> Request:
    request = _prepare_request(client, "GET", url)
    request.headers.setdefault("Accept", "application/json")
    for name in _PUBLIC_CREDENTIAL_HEADERS:
        request.headers.pop(name, None)
    if crossed_origin:
        # Never restore custom defaults after leaving the original origin.
        request.headers = httpx.Headers(
            [
                (name, value)
                for name, value in request.headers.multi_items()
                if name.lower() in ("host", "accept", "user-agent")
            ]
        )
    return request


def _public_redirect(
    request: Request, error: ResponseError, seen: set[httpx.URL], redirects: int
) -> str:
    if error.status not in _REDIRECT_STATUSES:
        raise error
    reason = None
    try:
        if error.location is None:
            raise InputError(reason="request_url")
        target = _redirect_target(request.url, error.location)
    except (InputError, ValueError):
        reason = "redirect_location"
    else:
        if httpx.URL(target) in seen:
            reason = "redirect_loop"
        elif redirects == 5:
            reason = "redirect_limit"
        else:
            return target
    raise ResponseError(
        method=request.method,
        url=request.url,
        status=error.status,
        location=error.location,
        reason=reason,
    ) from None


def _different_origin(first: httpx.URL, second: httpx.URL) -> bool:
    return (first.scheme, first.host, first.port) != (
        second.scheme,
        second.host,
        second.port,
    )


def _public_get(client: "HttpClientProtocol", url: str, response_model: type[T]) -> T:
    """Read public JSON with at most five secure redirects, never signed replay."""
    crossed_origin = False
    seen: set[httpx.URL] = set()
    for redirects in range(6):
        request = _public_request(client, url, crossed_origin)
        seen.add(request.url)
        try:
            return _request_result(client, request, response_model)
        except ResponseError as error:
            url = _public_redirect(request, error, seen, redirects)
            crossed_origin = crossed_origin or _different_origin(
                request.url, httpx.URL(url)
            )
    raise AssertionError("Unreachable discovery redirect state")


async def _async_public_get(
    client: "AsyncHttpClientProtocol", url: str, response_model: type[T]
) -> T:
    """Await public JSON using the same unsigned HTTPS redirect policy."""
    crossed_origin = False
    seen: set[httpx.URL] = set()
    for redirects in range(6):
        request = _public_request(client, url, crossed_origin)
        seen.add(request.url)
        try:
            return await _async_request_result(client, request, response_model)
        except ResponseError as error:
            url = _public_redirect(request, error, seen, redirects)
            crossed_origin = crossed_origin or _different_origin(
                request.url, httpx.URL(url)
            )
    raise AssertionError("Unreachable discovery redirect state")


def _timeout(value: float | httpx.Timeout | None) -> httpx.Timeout:
    if value is not None and (
        isinstance(value, bool) or not isinstance(value, (int, float, httpx.Timeout))
    ):
        raise ConfigurationError(reason="timeout")
    timeout = httpx.Timeout(value)
    for part in timeout.as_dict().values():
        if part is None:
            continue
        try:
            valid = (
                not isinstance(part, bool)
                and isinstance(part, (int, float))
                and isfinite(part)
                and part >= 0
            )
        except OverflowError:
            valid = False
        if not valid:
            raise ConfigurationError(reason="timeout")
    return timeout


def _build_http_request(
    http_timeout: float | httpx.Timeout | None,
    method: str,
    url: str,
    headers: _HeaderInput | None = None,
    data: Any = None,
    json: dict[Any, Any] | None = None,
    params: dict[Any, Any] | None = None,
) -> Request:
    timeout = _timeout(http_timeout)
    try:
        return Request(
            method=method,
            url=url,
            headers=headers,
            json=json,
            data=data,
            params=params,
            extensions={"timeout": timeout.as_dict()},
        )
    except (httpx.InvalidURL, ValueError, TypeError):
        raise InputError(
            method=method if method in ("GET", "POST", "DELETE") else None,
            url=url,
            reason="request",
        ) from None


class _RequestBuilder(Protocol):
    def build_request(
        self,
        method: str,
        url: str,
        headers: _HeaderInput | None = None,
        data: Any = None,
        json: dict[Any, Any] | None = None,
        params: dict[Any, Any] | None = None,
    ) -> Request: ...


class HttpClientProtocol(_RequestBuilder, Protocol):
    """Minimal interface accepted for a caller-owned SDK request transport."""

    def send(self, request: Request) -> Response: ...


class AsyncHttpClientProtocol(_RequestBuilder, Protocol):
    """Synchronous request preparation with a native asynchronous send method."""

    async def send(self, request: Request) -> Response: ...


class HttpClient(HttpClientProtocol):
    """Reusable synchronous transport with owned or borrowed HTTPX connections.

    Owned clients are initialized on first send. Closing this wrapper never
    closes a supplied HTTPX client, but always prevents further wrapper use.
    Finish in-flight calls before closing; close is not cancellation.
    """

    def __init__(
        self,
        http_timeout: float | httpx.Timeout | None,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        _timeout(http_timeout)
        if client is not None and not isinstance(client, httpx.Client):
            raise ConfigurationError(reason="http_client")
        self.http_timeout = http_timeout
        self._client = client
        self._owns_client = client is None
        self._closed = False
        self._lifecycle_lock = Lock()

    @property
    def is_closed(self) -> bool:
        with self._lifecycle_lock:
            return self._closed or (self._client is not None and self._client.is_closed)

    def _check_open(self) -> None:
        if self.is_closed:
            raise ConfigurationError(reason="closed")

    def _get_client(self) -> httpx.Client:
        with self._lifecycle_lock:
            if self._closed or (self._client is not None and self._client.is_closed):
                raise ConfigurationError(reason="closed")
            if self._client is None:
                try:
                    self._client = Client(
                        timeout=_timeout(self.http_timeout), follow_redirects=False
                    )
                except (httpx.InvalidURL, ValueError, TypeError, OSError, ImportError):
                    raise ConfigurationError(reason="http_client") from None
            return self._client

    def close(self) -> None:
        with self._lifecycle_lock:
            if self._closed:
                return
            self._closed = True
            client = self._client if self._owns_client else None
        if client is not None:
            client.close()

    def __enter__(self) -> "HttpClient":
        self._check_open()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        exc_traceback: TracebackType | None,
    ) -> None:
        self.close()

    def build_request(
        self,
        method: str,
        url: str,
        headers: _HeaderInput | None = None,
        data: Any = None,
        json: dict[Any, Any] | None = None,
        params: dict[Any, Any] | None = None,
    ) -> Request:
        self._check_open()
        return _build_http_request(
            self.http_timeout, method, url, headers, data, json, params
        )

    def send(self, request: Request) -> Response:
        client = self._get_client()
        if "timeout" not in request.extensions:
            request.extensions["timeout"] = _timeout(self.http_timeout).as_dict()
        try:
            # A no-op Auth also prevents HTTPX from deriving Basic credentials
            # from URL userinfo. Preserve the exact prepared GNAP request.
            return _send(client, request, auth=httpx.Auth(), follow_redirects=False)
        except RuntimeError:
            if client.is_closed:
                raise ConfigurationError(
                    reason="closed", method=request.method, url=request.url
                ) from None
            raise


class AsyncHttpClient(AsyncHttpClientProtocol):
    """Reusable native async transport with owned or borrowed HTTPX connections.

    The owned pool is allocated on first send. Use this transport within one
    async backend/event loop and finish active sends before awaiting aclose().
    The task initiating owned cleanup joins it before cancellation propagates.
    Borrowed clients remain open. Closing never replays requests.
    """

    def __init__(
        self,
        http_timeout: float | httpx.Timeout | None,
        *,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        _timeout(http_timeout)
        if client is not None and not isinstance(client, httpx.AsyncClient):
            raise ConfigurationError(reason="http_client")
        self.http_timeout = http_timeout
        self._client = client
        self._owns_client = client is None
        self._closed = False
        self._lifecycle_lock = Lock()
        self._close_done: anyio.Event | None = None
        self._close_error: BaseException | None = None

    @property
    def is_closed(self) -> bool:
        with self._lifecycle_lock:
            return self._closed or (self._client is not None and self._client.is_closed)

    def _check_open(self) -> None:
        if self.is_closed:
            raise ConfigurationError(reason="closed")

    def _get_client(self) -> httpx.AsyncClient:
        # No await while constructing the pool or updating lifecycle state.
        with self._lifecycle_lock:
            if self._closed or (self._client is not None and self._client.is_closed):
                raise ConfigurationError(reason="closed")
            if self._client is None:
                try:
                    self._client = AsyncClient(
                        timeout=_timeout(self.http_timeout), follow_redirects=False
                    )
                except (httpx.InvalidURL, ValueError, TypeError, OSError, ImportError):
                    raise ConfigurationError(reason="http_client") from None
            return self._client

    def _discard_unopened(self) -> None:
        """Release a failed facade's wrapper before it could allocate a pool."""
        with self._lifecycle_lock:
            if self._owns_client and self._client is not None:
                raise ConfigurationError(reason="async_cleanup")
            self._closed = True

    async def _finish_close(self, client: httpx.AsyncClient, done: anyio.Event) -> None:
        # A structured child lets its parent receive direct asyncio task
        # cancellation while still joining this shielded cleanup on exit.
        with anyio.CancelScope(shield=True):
            try:
                await client.aclose()
            except BaseException as error:
                self._close_error = error
            finally:
                done.set()

    async def aclose(self) -> None:
        """Close an owned pool once; concurrent callers join the same cleanup."""
        client = None
        with self._lifecycle_lock:
            if not self._closed:
                self._closed = True
                if self._owns_client and self._client is not None:
                    client = self._client
                    self._close_done = anyio.Event()
            done = self._close_done
        if done is None:
            return
        with anyio.CancelScope(shield=True):
            if client is not None:
                async with anyio.create_task_group() as tasks:
                    tasks.start_soon(self._finish_close, client, done)
            else:
                await done.wait()
        if self._close_error is not None:
            raise self._close_error

    async def __aenter__(self) -> "AsyncHttpClient":
        self._check_open()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        exc_traceback: TracebackType | None,
    ) -> None:
        await self.aclose()

    def build_request(
        self,
        method: str,
        url: str,
        headers: _HeaderInput | None = None,
        data: Any = None,
        json: dict[Any, Any] | None = None,
        params: dict[Any, Any] | None = None,
    ) -> Request:
        self._check_open()
        return _build_http_request(
            self.http_timeout, method, url, headers, data, json, params
        )

    async def send(self, request: Request) -> Response:
        client = self._get_client()
        if "timeout" not in request.extensions:
            request.extensions["timeout"] = _timeout(self.http_timeout).as_dict()
        try:
            return await _async_send(
                client, request, auth=httpx.Auth(), follow_redirects=False
            )
        except RuntimeError:
            if client.is_closed:
                raise ConfigurationError(
                    reason="closed", method=request.method, url=request.url
                ) from None
            raise


class _ClientSession(HttpClientProtocol):
    """Isolate SDK configuration and lifecycle from a borrowed transport."""

    def __init__(
        self,
        transport: HttpClientProtocol,
        headers: httpx.Headers,
        close_transport: Callable[[], None] | None = None,
    ) -> None:
        self._transport = transport
        self._headers = headers.copy()
        self._close_transport = close_transport
        self._closed = False
        self._lifecycle_lock = Lock()

    @property
    def is_closed(self) -> bool:
        with self._lifecycle_lock:
            return self._closed or getattr(self._transport, "is_closed", False) is True

    def _check_open(self) -> None:
        if self.is_closed:
            raise ConfigurationError(reason="closed")

    def build_request(
        self,
        method: str,
        url: str,
        headers: _HeaderInput | None = None,
        data: Any = None,
        json: dict[Any, Any] | None = None,
        params: dict[Any, Any] | None = None,
    ) -> Request:
        self._check_open()
        try:
            merged = self._headers.copy()
            if headers is not None:
                merged.update(headers)
        except (ValueError, TypeError):
            raise InputError(method=method, url=url, reason="request") from None
        return self._transport.build_request(
            method=method, url=url, headers=merged, data=data, json=json, params=params
        )

    def send(self, request: Request) -> Response:
        self._check_open()
        return self._transport.send(request=request)

    def close(self) -> None:
        with self._lifecycle_lock:
            if self._closed:
                return
            self._closed = True
        if self._close_transport is not None:
            self._close_transport()


class _AsyncClientSession(AsyncHttpClientProtocol):
    """Capture facade configuration while preserving caller-owned async I/O."""

    def __init__(
        self,
        transport: AsyncHttpClientProtocol,
        headers: httpx.Headers,
        owned_transport: AsyncHttpClient | None = None,
    ) -> None:
        self._transport = transport
        self._headers = headers.copy()
        self._owned_transport = owned_transport
        self._closed = False
        self._lifecycle_lock = Lock()

    @property
    def is_closed(self) -> bool:
        with self._lifecycle_lock:
            return self._closed or getattr(self._transport, "is_closed", False) is True

    def _check_open(self) -> None:
        if self.is_closed:
            raise ConfigurationError(reason="closed")

    def build_request(
        self,
        method: str,
        url: str,
        headers: _HeaderInput | None = None,
        data: Any = None,
        json: dict[Any, Any] | None = None,
        params: dict[Any, Any] | None = None,
    ) -> Request:
        self._check_open()
        try:
            merged = self._headers.copy()
            if headers is not None:
                merged.update(headers)
        except (ValueError, TypeError):
            raise InputError(method=method, url=url, reason="request") from None
        return self._transport.build_request(
            method=method, url=url, headers=merged, data=data, json=json, params=params
        )

    async def send(self, request: Request) -> Response:
        self._check_open()
        return await self._transport.send(request=request)

    async def aclose(self) -> None:
        with self._lifecycle_lock:
            self._closed = True
        if self._owned_transport is not None:
            # Owned wrappers already join exactly one native cleanup.
            await self._owned_transport.aclose()

    def _discard_unopened(self) -> None:
        with self._lifecycle_lock:
            self._closed = True
        if self._owned_transport is not None:
            self._owned_transport._discard_unopened()
