"""Installed public API type contracts and an offline runtime smoke check."""

from pathlib import Path
import importlib
from importlib.resources import files
import pkgutil
import socket
import sys
from typing import NoReturn


def _deny_network(*args: object, **kwargs: object) -> NoReturn:
    raise RuntimeError("Network access is disabled in the installed consumer")


# Apply the guard before importing the SDK. It permits HTTPX's in-memory mock.
for _owner, _name in (
    (socket.socket, "connect"),
    (socket.socket, "connect_ex"),
    (socket, "create_connection"),
    (socket, "getaddrinfo"),
):
    setattr(_owner, _name, _deny_network)

import httpx
import open_payments_sdk as sdk
from typing_extensions import assert_type
from pydantic import AnyUrl
from open_payments_sdk import (
    AsyncOpenPaymentsClient,
    AsyncUnauthenticatedClient,
    OpenPaymentsClient,
    UnauthenticatedClient,
)
from open_payments_sdk.models.auth import (
    AccessToken,
    AccessTokenRotationResponse,
    Grant,
    GrantContinueResponse,
    GrantRequest,
    InteractRef,
)
from open_payments_sdk.models.resource import (
    IncomingPayment,
    IncomingPaymentRequest,
    IncomingPaymentResponse,
    OutgoingPayment,
    OutgoingPaymentGrant,
    OutgoingPaymentRequest,
    OutgoingPaymentWithSpentAmounts,
    PaginatedIncomingPayments,
    PaginatedOutgoingPayments,
    PaymentListQuery,
    PublicIncomingPayment,
    Quote,
    QuoteRequest,
)
from open_payments_sdk.models.wallet import JsonWebKeySet, WalletAddress

URL = "https://wallet.example/resource"
TOKEN = "synthetic-access-token"


def sync_operations(
    client: OpenPaymentsClient,
    public: UnauthenticatedClient,
    incoming: IncomingPaymentRequest,
    outgoing: OutgoingPaymentRequest,
    quote: QuoteRequest,
    grant: GrantRequest,
    ref: InteractRef,
    query: PaymentListQuery,
) -> None:
    assert_type(client.wallet.get(URL), WalletAddress)
    assert_type(client.wallet_address.get_wallet_address(URL), WalletAddress)
    assert_type(client.wallet.get_keys(URL), JsonWebKeySet)
    assert_type(public.wallet.get(URL), WalletAddress)
    assert_type(public.incoming_payments.get(URL), PublicIncomingPayment)
    assert_type(client.grants.request(URL, grant), Grant)
    assert_type(client.grants.continue_grant(URL, TOKEN, ref), GrantContinueResponse)
    assert_type(client.grants.cancel(URL, TOKEN), None)
    assert_type(client.access_tokens.rotate(URL, TOKEN), AccessTokenRotationResponse)
    assert_type(client.access_tokens.revoke(URL, TOKEN), None)
    assert_type(
        client.access_tokens.post_rotate_access_token("id", URL, TOKEN), AccessToken
    )
    assert_type(client.incoming_payments.get_public(URL), PublicIncomingPayment)
    assert_type(
        client.incoming_payments.create(URL, incoming, TOKEN), IncomingPaymentResponse
    )
    assert_type(
        client.incoming_payments.list(URL, query, TOKEN), PaginatedIncomingPayments
    )
    assert_type(client.incoming_payments.get(URL, TOKEN), IncomingPaymentResponse)
    assert_type(client.incoming_payments.complete(URL, TOKEN), IncomingPayment)
    assert_type(
        client.outgoing_payments.create(URL, outgoing, TOKEN),
        OutgoingPaymentWithSpentAmounts,
    )
    assert_type(
        client.outgoing_payments.list(URL, query, TOKEN), PaginatedOutgoingPayments
    )
    assert_type(client.outgoing_payments.get(URL, TOKEN), OutgoingPayment)
    assert_type(
        client.outgoing_payments.get_grant_spent_amounts(URL, TOKEN),
        OutgoingPaymentGrant,
    )
    assert_type(client.quotes.create(URL, quote, TOKEN), Quote)
    assert_type(client.quotes.get(URL, TOKEN), Quote)
    wallet = client.wallet.get(URL)
    assert_type(wallet.id, AnyUrl)
    payment = client.incoming_payments.get(URL, TOKEN)
    assert_type(payment.receivedAmount.value, str)
    assert_type(payment.completed, bool)
    quoted = client.quotes.get(URL, TOKEN)
    assert_type(quoted.expiresAt, str | None)
    with client as entered:
        assert_type(entered, OpenPaymentsClient)
    with public as entered_public:
        assert_type(entered_public, UnauthenticatedClient)
    assert_type(client.close(), None)


async def async_operations(
    client: AsyncOpenPaymentsClient,
    public: AsyncUnauthenticatedClient,
    incoming: IncomingPaymentRequest,
    outgoing: OutgoingPaymentRequest,
    quote: QuoteRequest,
    grant: GrantRequest,
    ref: InteractRef,
    query: PaymentListQuery,
) -> None:
    assert_type(await client.wallet.get(URL), WalletAddress)
    assert_type(await client.wallet_address.get_wallet_address(URL), WalletAddress)
    assert_type(await client.wallet.get_keys(URL), JsonWebKeySet)
    assert_type(await public.wallet.get(URL), WalletAddress)
    assert_type(await public.incoming_payments.get(URL), PublicIncomingPayment)
    assert_type(await client.grants.request(URL, grant), Grant)
    assert_type(
        await client.grants.continue_grant(URL, TOKEN, ref), GrantContinueResponse
    )
    assert_type(await client.grants.cancel(URL, TOKEN), None)
    assert_type(
        await client.access_tokens.rotate(URL, TOKEN), AccessTokenRotationResponse
    )
    assert_type(await client.access_tokens.revoke(URL, TOKEN), None)
    assert_type(
        await client.access_tokens.post_rotate_access_token("id", URL, TOKEN),
        AccessToken,
    )
    assert_type(await client.incoming_payments.get_public(URL), PublicIncomingPayment)
    assert_type(
        await client.incoming_payments.create(URL, incoming, TOKEN),
        IncomingPaymentResponse,
    )
    assert_type(
        await client.incoming_payments.list(URL, query, TOKEN),
        PaginatedIncomingPayments,
    )
    assert_type(await client.incoming_payments.get(URL, TOKEN), IncomingPaymentResponse)
    assert_type(await client.incoming_payments.complete(URL, TOKEN), IncomingPayment)
    assert_type(
        await client.outgoing_payments.create(URL, outgoing, TOKEN),
        OutgoingPaymentWithSpentAmounts,
    )
    assert_type(
        await client.outgoing_payments.list(URL, query, TOKEN),
        PaginatedOutgoingPayments,
    )
    assert_type(await client.outgoing_payments.get(URL, TOKEN), OutgoingPayment)
    assert_type(
        await client.outgoing_payments.get_grant_spent_amounts(URL, TOKEN),
        OutgoingPaymentGrant,
    )
    assert_type(await client.quotes.create(URL, quote, TOKEN), Quote)
    assert_type(await client.quotes.get(URL, TOKEN), Quote)
    wallet = await client.wallet.get(URL)
    assert_type(wallet.id, AnyUrl)
    payment = await client.incoming_payments.get(URL, TOKEN)
    assert_type(payment.receivedAmount.value, str)
    assert_type(payment.completed, bool)
    quoted = await client.quotes.get(URL, TOKEN)
    assert_type(quoted.expiresAt, str | None)
    async with client as entered:
        assert_type(entered, AsyncOpenPaymentsClient)
    async with public as entered_public:
        assert_type(entered_public, AsyncUnauthenticatedClient)
    assert_type(await client.aclose(), None)


def runtime_check(expected: Path) -> None:
    if not __debug__:
        raise RuntimeError("Consumer checks require assertions")
    assert Path(sdk.__file__).resolve().parent == expected.resolve()
    assert (expected / "py.typed").read_bytes() == b""
    for module in pkgutil.walk_packages(sdk.__path__, sdk.__name__ + "."):
        imported = importlib.import_module(module.name)
        assert imported.__file__ is not None
        assert Path(imported.__file__).resolve().is_relative_to(expected)
    resources = files(sdk).joinpath("_specs")
    for name in (
        "manifest.json",
        "auth-server.yaml",
        "resource-server.yaml",
        "wallet-address-server.yaml",
    ):
        assert resources.joinpath(name).read_bytes()
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        assert request.method == "GET" and str(request.url) == URL
        return httpx.Response(
            200,
            json={
                "id": URL,
                "assetCode": "USD",
                "assetScale": 2,
                "authServer": "https://wallet.example/auth",
                "resourceServer": "https://wallet.example/resources",
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as native:
        with UnauthenticatedClient(http_client=native) as client:
            wallet = client.wallet.get(URL)
            assert str(wallet.id) == URL and wallet.assetScale == 2
        assert client.is_closed and not native.is_closed
    assert len(requests) == 1
    print(
        "Installed modules, resources, wallet response and borrowed-client lifetime verified"
    )


if __name__ == "__main__":
    runtime_check(Path(sys.argv[1]))
