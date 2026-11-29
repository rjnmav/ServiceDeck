"""HTTP transport layer for the ServiceDeck API client."""

from collections.abc import Callable
from typing import TYPE_CHECKING, Any, TypeVar

import httpx

from servicedeck.api_client.exceptions import (
    BackendUnavailableError,
    InvalidServiceNameError,
    PolkitAgentUnavailableError,
    ServiceAuthenticationRequiredError,
    ServiceAuthorizationDeniedError,
    ServiceDeckConnectionError,
    ServiceDeckHTTPError,
    ServiceNotFoundError,
    ServiceOperationError,
    ServicePermissionDeniedError,
)

if TYPE_CHECKING:
    from servicedeck.api_client.streaming import EventStream

T = TypeVar("T")

DEFAULT_TIMEOUT = 10.0
#: Host part used for requests over a Unix socket (any name works; it is never resolved).
UNIX_BASE_URL = "http://servicedeck"
#: Host-key checks and key setup chain several SSH round trips.
ONBOARDING_TIMEOUT = 60.0


def _parse_error_payload(response: httpx.Response) -> tuple[str, str, dict[str, Any]]:
    """Extract (error_type, message, details) from an error response."""
    try:
        data = response.json()
        if isinstance(data, dict):
            error_type = data.get("error", "HTTP_ERROR")
            message = data.get("message") or data.get("detail") or response.text or "HTTP Error"
            details = data.get("details", {})
            return error_type, message, details
    except Exception:
        pass
    return "HTTP_ERROR", response.text or f"HTTP {response.status_code}", {}


def _raise_for_status(response: httpx.Response) -> None:
    """Map HTTP error status codes to typed ServiceDeck exceptions."""
    if response.is_success:
        return

    status_code = response.status_code
    error_type, message, details = _parse_error_payload(response)

    if status_code == 401:
        raise ServiceAuthenticationRequiredError(status_code, message, error_type, details)
    if status_code == 404:
        raise ServiceNotFoundError(status_code, message, error_type, details)
    if status_code == 403:
        if error_type == "PolkitAgentUnavailable":
            raise PolkitAgentUnavailableError(status_code, message, error_type, details)
        if error_type == "AuthorizationDenied":
            raise ServiceAuthorizationDeniedError(status_code, message, error_type, details)
        raise ServicePermissionDeniedError(status_code, message, error_type, details)
    if status_code == 400:
        if error_type in ("InvalidServiceNameError", "INVALID_SERVICE_NAME"):
            raise InvalidServiceNameError(status_code, message, error_type, details)
        raise ServiceOperationError(status_code, message, error_type, details)
    if status_code == 503:
        raise BackendUnavailableError(status_code, message, error_type, details)

    raise ServiceDeckHTTPError(status_code, message, error_type, details)


def resolve_endpoint(url: str | None) -> tuple[str, str | None]:
    """Split a backend URL into ``(http_base_url, unix_socket_path or None)``.

    Accepts ``unix:///run/user/1000/servicedeck/api.sock``, a plain socket path, or
    ``http://host:port``. ``None`` means the default: the user's backend socket.
    """
    if not url:
        from servicedeck.app_info import default_backend_url

        url = default_backend_url()
    if url.startswith("unix://"):
        path = url[len("unix://") :]
        if not path:
            raise ValueError(f"No socket path in backend URL {url!r}")
        return UNIX_BASE_URL, path
    if url.startswith("/"):
        return UNIX_BASE_URL, url
    return url.rstrip("/"), None


class SyncTransport:
    """Synchronous HTTP transport using httpx.Client."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        http_base, socket_path = resolve_endpoint(base_url)
        #: What the user asked for (shown in errors): ``unix:///…`` or ``http://…``.
        self.base_url = f"unix://{socket_path}" if socket_path else http_base
        self.socket_path = socket_path
        self._client = httpx.Client(
            base_url=http_base,
            timeout=timeout,
            headers={"Accept": "application/json"},
            **({"transport": httpx.HTTPTransport(uds=socket_path)} if socket_path else {}),
        )

    def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: Any = None,
        timeout: float | None = None,
    ) -> Any:
        """Send a synchronous HTTP request, returning parsed JSON."""
        clean_path = "/" + path.lstrip("/")
        try:
            response = self._client.request(
                method=method,
                url=clean_path,
                params=params,
                json=json,
                **({} if timeout is None else {"timeout": timeout}),
            )
        except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError) as exc:
            raise ServiceDeckConnectionError(
                f"Failed to connect to ServiceDeck backend at {self.base_url}: {exc}"
            ) from exc

        _raise_for_status(response)
        if response.content:
            return response.json()
        return None

    def stream(
        self,
        path: str,
        parse: "Callable[[str, Any], T | None]",
        params: dict[str, Any] | None = None,
    ) -> "EventStream[T]":
        """Open a Server-Sent Events stream at ``path`` (see :class:`EventStream`)."""
        from servicedeck.api_client.streaming import EventStream

        return EventStream(
            self._client,
            "/" + path.lstrip("/"),
            params,
            parse,
            base_url=self.base_url,
            raise_for_status=_raise_for_status,
        )

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()

    def __enter__(self) -> "SyncTransport":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()


class AsyncTransport:
    """Asynchronous HTTP transport using httpx.AsyncClient."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        http_base, socket_path = resolve_endpoint(base_url)
        #: What the user asked for (shown in errors): ``unix:///…`` or ``http://…``.
        self.base_url = f"unix://{socket_path}" if socket_path else http_base
        self.socket_path = socket_path
        self._client = httpx.AsyncClient(
            base_url=http_base,
            timeout=timeout,
            headers={"Accept": "application/json"},
            **({"transport": httpx.AsyncHTTPTransport(uds=socket_path)} if socket_path else {}),
        )

    async def request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        json: Any = None,
        timeout: float | None = None,
    ) -> Any:
        """Send an asynchronous HTTP request, returning parsed JSON."""
        clean_path = "/" + path.lstrip("/")
        try:
            response = await self._client.request(
                method=method,
                url=clean_path,
                params=params,
                json=json,
                **({} if timeout is None else {"timeout": timeout}),
            )
        except (httpx.ConnectError, httpx.TimeoutException, httpx.NetworkError) as exc:
            raise ServiceDeckConnectionError(
                f"Failed to connect to ServiceDeck backend at {self.base_url}: {exc}"
            ) from exc

        _raise_for_status(response)
        if response.content:
            return response.json()
        return None

    async def aclose(self) -> None:
        """Close the underlying HTTP async client."""
        await self._client.aclose()

    async def close(self) -> None:
        """Close alias for symmetry."""
        await self.aclose()

    async def __aenter__(self) -> "AsyncTransport":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()
