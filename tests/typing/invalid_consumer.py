"""Deliberately invalid calls: mypy must reject ten arguments and two assignments."""

from open_payments_sdk import AsyncOpenPaymentsClient, OpenPaymentsClient
from open_payments_sdk.models.auth import GrantRequest
from open_payments_sdk.models.resource import PaymentListQuery

URL = "https://wallet.example/resource"
TOKEN = "synthetic-access-token"


def invalid_sync(
    client: OpenPaymentsClient, grant: GrantRequest, query: PaymentListQuery
) -> None:
    client.wallet.get(123)
    client.grants.request(URL, 123)
    client.grants.continue_grant(URL, 123)
    client.incoming_payments.create(URL, {}, TOKEN)
    client.incoming_payments.list(URL, query, 123)
    client.outgoing_payments.get(URL, 123)
    client.quotes.get(URL, 123)
    client.access_tokens.rotate(URL, 123)
    wrong: int = client.wallet.get(URL)
    print(wrong)


async def invalid_async(client: AsyncOpenPaymentsClient) -> None:
    await client.wallet.get(123)
    await client.incoming_payments.create(URL, {}, TOKEN)
    wrong: str = await client.quotes.get(URL, TOKEN)
    print(wrong)
