"""Provider-neutral failures shared by every AI adapter."""

from __future__ import annotations

from typing import Protocol


class ProviderUnavailable(RuntimeError):
    """The selected provider cannot be launched on this machine."""


class ProviderProtocolError(RuntimeError):
    """The provider violated the expected one-shot result contract."""


class ProviderStoppedEarly(ProviderProtocolError):
    """The provider ended its turn before finishing the Clipen edit."""


class ProviderTimedOut(RuntimeError):
    """The provider exceeded the bounded attempt duration."""


class ProviderCancelled(RuntimeError):
    """The caller cancelled the provider attempt."""


class ProviderAuthenticationError(ProviderUnavailable):
    """The provider login is missing or no longer valid."""


class ProviderUsageLimitError(RuntimeError):
    """The provider rejected the attempt because of an account limit."""


class ProviderModelUnavailable(RuntimeError):
    """The account cannot use the model that was chosen."""


class ProviderNetworkError(RuntimeError):
    """The provider could not reach its service."""


class ProviderPermissionError(RuntimeError):
    """The provider sandbox or permission contract was rejected."""


def code_of(error: Exception) -> str:
    """The word a stopped film is filed under, by what stopped it."""
    for kind, code in (
        (ProviderUsageLimitError, "provider_usage_limit"),
        (ProviderModelUnavailable, "provider_model_unavailable"),
        (ProviderAuthenticationError, "provider_authentication_required"),
        (ProviderNetworkError, "provider_network_error"),
        (ProviderPermissionError, "provider_permission_error"),
        (ProviderCancelled, "provider_cancelled"),
        (ProviderTimedOut, "provider_timed_out"),
        (ProviderUnavailable, "provider_unavailable"),
        (ProviderStoppedEarly, "provider_stopped_early"),
        (ProviderProtocolError, "provider_protocol_error"),
    ):
        if isinstance(error, kind):
            return code
    return "provider_failed"


# What the AI programs print when the internet is gone, whatever else they say with it.
_OFFLINE = (
    "enotfound",
    "eai_again",
    "getaddrinfo",
    "econnrefused",
    "econnreset",
    "etimedout",
    "enetunreach",
    "ehostunreach",
    "enetdown",
    "network is unreachable",
    "network is down",
    "no route to host",
    "no such host",
    "could not resolve host",
    "failed to lookup address",
    "dns error",
    "dial tcp",
)
# What they print when the connection broke, or the service itself could not answer. Some also say this in front of
# an account limit, so a caller looks for that first.
_CONNECTION_LOST = (
    "connection error",
    "connection failed",
    "connection refused",
    "connection reset",
    "connection closed",
    "connection timed out",
    "unable to connect",
    "fetch failed",
    "socket hang up",
    "stream disconnected",
    "error sending request",
    "request timed out",
    "overloaded",
    "service unavailable",
    "bad gateway",
    "gateway timeout",
)


def says_offline(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in _OFFLINE)


def says_connection_lost(text: str) -> bool:
    lowered = text.lower()
    return says_offline(lowered) or any(marker in lowered for marker in _CONNECTION_LOST)


class CancellationToken(Protocol):
    """Minimal cancellation contract accepted by the adapter."""

    def is_set(self) -> bool: ...


class ProviderPicturesUnseen(ProviderProtocolError):
    """It answered without having seen every picture it was given."""

    def __init__(self, pages, count) -> None:
        super().__init__(f"the AI did not see page {', '.join(map(str, pages))} of {count}")
        self.pages, self.count = tuple(pages), count
