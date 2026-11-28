# Updating an existing Open Payments integration

This guide covers code written against earlier checkouts of this SDK. Existing imports and helper names remain supported. Corrected protocol models, validation, errors and client lifetimes can require application changes. The contract baseline is the bundled [Open Payments v1.5.1 specifications](../spec/README.md).

## Imports and client selection

The distribution name is `open-payments-sdk`; its Python namespace remains `open_payments_sdk`. Python 3.10 remains the SDK minimum. Only the optional notebook tools require Python 3.11.5 or newer; see [installation and platform support](../README.md#installation).

Import clients and shared helpers from `open_payments_sdk`. Imports from `open_payments_sdk.client.client` and other existing modules remain valid. Request and response models retain their modules under `open_payments_sdk.models`.

| Purpose | Synchronous | Native async |
| --- | --- | --- |
| Public wallet metadata, keys and incoming payments | `UnauthenticatedClient` | `AsyncUnauthenticatedClient` |
| Grants, access tokens and authenticated payment resources | `OpenPaymentsClient` | `AsyncOpenPaymentsClient` |
| Exact authenticated-client alias | `AuthenticatedClient` | `AsyncAuthenticatedClient` |

Public clients need no key or access token. Authenticated clients take the registered key ID and matching Ed25519 private PEM. Ordinary client construction performs no requests or key generation. The private-key constructor argument remains PEM text; explicit key loaders return native keys for use by the standalone cryptography helpers.

## Operations and URL inputs

The following resource attributes are available on authenticated clients. Public clients expose `wallet` and public `incoming_payments` operations. Async resource methods have the same arguments and result models and must be awaited.

| Resource | Methods | URL supplied by the application |
| --- | --- | --- |
| `wallet` | `get`, `get_keys` | Wallet address URL or payment pointer; `get_keys` appends `/jwks.json` |
| Public `incoming_payments` | `get`, `get_public` | Complete incoming-payment URL |
| `grants` | `request` | Complete initial grant endpoint |
| `grants` | `continue_grant`, `cancel` | Latest returned continuation URI |
| `access_tokens` | `rotate`, `revoke` | Current access token's management URI |
| `incoming_payments` | `create`, `list` | Resource-server base URL |
| `incoming_payments` | `get`, `get_public`, `complete` | Complete returned incoming-payment URL; `complete` appends `/complete` |
| `quotes` | `create` / `get` | Resource-server base URL / complete returned quote URL |
| `outgoing_payments` | `create`, `list`, `get_grant_spent_amounts` | Resource-server base URL; spending uses `/outgoing-payment-grant` |
| `outgoing_payments` | `get` | Complete returned outgoing-payment URL |

Use returned resource, continuation and management URLs directly, including opaque paths and query data. Pass access tokens explicitly on the call that needs them. For example, the inputs to this application function are the signing credentials, the payment's complete returned `id`, and an access token authorized to read it:

```python
from open_payments_sdk import OpenPaymentsClient

def read_outgoing_payment(key_id, private_key, payment_url, access_token):
    with OpenPaymentsClient(keyid=key_id, private_key=private_key) as client:
        return client.outgoing_payments.get(
            url=payment_url,
            access_token=access_token,
        )
```

`wallet_address` remains an alias of the `wallet` resource. Wallet methods resolve payment pointers; payment-resource methods require complete HTTP(S) URLs. See [wallet URLs and payment pointers](../README.md#wallet-urls-and-payment-pointers) for normalization and development-URL rules.

## Existing method names

The existing helpers delegate to the same request, signing and validation paths. Their parameter names and order remain available; some take a body or query before the server endpoint, while the URL-based methods take `url` first. Use keyword arguments when moving a call.

| Existing helper | URL-based operation |
| --- | --- |
| `wallet.get_wallet_address` | `wallet.get` |
| `grants.post_grant_request` | `grants.request` |
| `grants.post_grant_continuation_request` | `grants.continue_grant` |
| `grants.delete_grant` | `grants.cancel` |
| `access_tokens.post_rotate_access_token` | `access_tokens.rotate` |
| `access_tokens.delete_access_token` | `access_tokens.revoke` |
| `incoming_payments.post_create_payment` | `incoming_payments.create` |
| `incoming_payments.get_incoming_payment` | `incoming_payments.get` |
| `incoming_payments.get_incoming_payments` | `incoming_payments.list` |
| `incoming_payments.post_complete_incoming_payment` | `incoming_payments.complete` |
| `quotes.post_create_quote` | `quotes.create` |
| `quotes.get_quote` | `quotes.get` |
| `outgoing_payments.post_create_payment` | `outgoing_payments.create` |
| `outgoing_payments.get_outgoing_payment` | `outgoing_payments.get` |
| `outgoing_payments.get_outgoing_payments` | `outgoing_payments.list` |

ID-based helpers construct conventional collection, continuation or token paths from a base URL and ID. Move to the URL-based operations when the provider returns a different path or opaque URL.

The following return-shape differences matter when moving calls:

- `access_tokens.rotate` returns the complete `AccessTokenRotationResponse` envelope. `post_rotate_access_token` retains its nested `AccessToken` result. Persist replacement management data before another operation.
- `outgoing_payments.get` returns `OutgoingPayment`. `get_outgoing_payment` retains `OutgoingPaymentWithSpentAmounts` as its Python return type while validating the specified plain outgoing-payment GET response.
- `incoming_payments.create` and authenticated `get` return `IncomingPaymentResponse`, including required payment methods. `get_public` returns `PublicIncomingPayment`; `complete` returns `IncomingPayment`.
- Initial grant results retain the `Grant` wrapper, `.root`, and forwarded attributes such as `.cont`. Continuation returns `GrantContinueResponse`, including pending and subject-only results. Check for an issued access token before using payment resources.
- Grant cancellation and access-token revocation return `None` after the HTTP 204 acknowledgement.

## Model and serialization changes

Use SDK request/query models for resource operations. The canonical `grants.request` method also accepts a mapping; it fills an omitted identity from `client_wallet_address` before validation. Its `post_grant_request` adapter still requires a `GrantRequest`. Prefer a wallet-address identity object for new requests; the specification marks the supported wallet-string identity deprecated.

Grant models also cover directed public-JWK identities, subject requests and card-authorization fields; see [grant models](../README.md#grants).

| Area | Application change to check |
| --- | --- |
| Amounts | Use decimal strings within uint64 bounds and integer asset scales from 0 through 255. Cross-type coercions are rejected. |
| Listing queries | Keep the Python `walletAddress` field. The SDK exports the required `wallet-address` query key; omit absent values and choose one pagination direction. |
| Pagination responses | Cursor fields are optional; the two boolean page flags remain required. Empty pages are valid. Each list call returns one page. |
| Wallet metadata | `publicName` is optional. `cardService` remains a supported optional provider extension beyond the pinned wallet schema. |
| Grant aliases | Read `.cont` in Python. Dumps use wire `continue` by default; `by_alias=False` selects Python field names. Input may use one name, but supplying both is invalid. |
| Optional fields | Omitted values stay absent where required by the schema. Explicit null is accepted only where the contract permits it. |
| Quotes | Supply `receiveAmount`, `debitAmount`, or neither; supplying both is invalid. Response amounts are required. Optional `expiresAt` retains the schema's string contract. |
| Outgoing creation | Choose `quoteId`, or `incomingPayment` plus `debitAmount`. The forms are exclusive. A response may omit `quoteId`. |
| Grant spending | `OutgoingPaymentGrant` requires both spent-amount keys; each can be null. Null is preserved and does not become zero. |

Related-amount and payment-state inconsistencies in successful server responses now raise `ResponseError`. Direct model construction retains Pydantic exceptions. See the README's [amounts and pagination](../README.md#amounts-and-pagination-models), [payment models](../README.md#incoming-payment-models), and [SDK errors](../README.md#sdk-operation-errors) for the precise contracts and safe diagnostics.

## Client ownership, errors and uncertain outcomes

Use `with` or `close()` for synchronous clients and `async with` or `await aclose()` for async clients. SDK-created pools are reused and closed by their owner. Caller-supplied transports and native HTTPX clients remain owned by the caller. Closed facades reject subsequent resource calls; finish active requests before closing.

Configuration is captured at client construction. Create a new client to apply changed configuration. Access tokens remain per-call inputs. Keep each async client within one backend/event loop; asyncio and Trio are supported, and applications choosing Trio install it separately.

Operations now expose structured `OpenPaymentsError` subclasses. Handle the SDK error type and selected diagnostic fields; untrusted server fields and suppressed exception context require deliberate access. Public discovery follows the documented bounded HTTPS redirect policy. Signed operations reject redirects and add no automatic retries.

A timeout or cancellation after dispatch can leave an unknown server outcome. Retain the transaction state and reconcile with the provider before another mutation. Client cleanup does not cancel a grant or revoke an access token. Callback verification, continuation waits, replacement-credential persistence and durable replay prevention remain application responsibilities; see [grant continuation](../README.md#grant-continuation-and-cancellation).

## Contributed payment workflows and saved state

The synchronous `OpenPaymentsProcessor` remains available from `open_payments_sdk.process.crud`. Use these Open Payments names for new code:

| Current name | Supported compatibility name |
| --- | --- |
| `OpenPaymentAccount` | `SellerOpenPaymentAccount` |
| `PendingPayment` | `PendingIncomingPaymentTransaction` |
| `recipient` / `sender` | `seller` / `buyer` |
| `initiate_payment(amount=...)` | `get_purchase_endpoint(amount=...)` |

The two model-name pairs are exact class aliases. Constructor and state actor aliases remain supported, but competing names for the same actor are rejected. Default pending-state dumps retain the existing `buyer` and `seller` keys, so saved records do not need an actor-key rewrite. The protocol's `receiver` field continues to identify an incoming-payment resource.

Pass restored state through `pending_payment=`; the processor retains that same model and uses its saved wallet metadata. Persist partial state on success and failure, including `completion_started`, the original callback context and replacement continuation credentials. Records missing the original nonce or grant endpoint cannot resume interactive completion by guessing those values. Reconcile already-started or uncertain transactions before any new attempt. Protected pending state contains credentials; it does not contain the private signing key.

See the [processor guide](../src/open_payments_sdk/process/README.md) for restoration and application persistence requirements, and [test instructions](../README.md#running-tests) for the distinction between offline checks and explicit live-provider runs.
