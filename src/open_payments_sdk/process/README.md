# One-off Open Payments workflows

`OpenPaymentsProcessor` is a synchronous convenience interface for a one-off payment with redirect interaction. It coordinates incoming-payment, quote and outgoing-payment grants and resources. Your application supplies the callback endpoint, protected transaction storage and payment-result reconciliation.

Use the [standard clients](https://github.com/interledger/open-payments-python-sdk#client-quick-start) for native async I/O or application workflows involving recurring, conditional or split payments. The pause for sender interaction spans application requests; it does not make this processor a Python async interface.

## Payment stages

The processor follows these stages:

1. Get the sender's and recipient's wallet address information
2. Request an _Incoming Payment Grant_
3. Create an _Incoming Payment_
4. Request a _Quote Grant_
5. Create a _Quote_
6. Request an interactive _Outgoing Payment Grant_
7. Start interaction with the sender
8. Finish interaction with the sender
9. Request a _Grant Continuation_
10. Create an _Outgoing Payment_

Save the state before redirecting the sender. A later callback handler restores that same transaction and completes it after validating its session and interaction context. The SDK retains state in memory; durable storage belongs to your application.

## Application responsibilities

Before starting a payment:

1. Configure the recipient signing account with its wallet address, matching private Ed25519 PEM and registered key ID.
2. Provide a protected store that can save partial state and coordinate attempts across workers and restarts.
3. Provide a callback endpoint and a session deadline, and bind each callback to the expected stored transaction.
4. Apply your grant, access-token and quote expiry policy, and schedule continuation according to the returned wait metadata.

`complete_payment` verifies the callback's hash against the original client nonce, server finish nonce, interaction reference and initial grant endpoint. It uses the existing padded standard Base64 encoding. See the [interaction-hash profiles](https://github.com/interledger/open-payments-python-sdk#grant-continuation-and-cancellation) for explicit low-level helpers when a provider uses unpadded Base64url.

Outgoing creation is an acknowledgement, not proof of receipt. Check the provider's outgoing status and the recipient's received amount before considering the payment complete. Sender fees can make sent and debit amounts differ.

### Sender and recipient names

Use `OpenPaymentAccount` for signing-account configuration and `PendingPayment` for saved workflow state. After registering the public key, load its matching private PKCS8 PEM. Replace the wallet address and key ID below with your values:

```python
from pathlib import Path
from open_payments_sdk.process.models import OpenPaymentAccount

account = OpenPaymentAccount(
    walletAddressUrl="https://wallet.example/recipient",
    privateKey=Path("privkey.pem").read_text(encoding="utf-8"),
    keyId="my-signing-key",
)
```

The processor exposes `sender`, `recipient`, `sender_wallet` and `recipient_wallet`. Its pending state accepts `sender` and `recipient` when constructed and exposes those attributes. The specified resource field `receiver` still identifies an incoming-payment resource.

`SellerOpenPaymentAccount` and `PendingIncomingPaymentTransaction` remain exact aliases for the new class names. Existing `buyer`/`seller` constructor arguments, processor attributes and state attributes remain supported, referring to the same values. Supply one name for each actor; competing constructor arguments or duplicate actor keys in saved input are rejected. Default state dumps keep the existing `buyer` and `seller` keys, so existing serialized records remain readable without migration.

### Processor lifetime

Call `processor.close()` when finished, or use the processor as a context manager as shown below. The processor closes its default HTTP transport, including after a constructor failure. A caller-supplied SDK transport, minimal synchronous transport or native `httpx.Client` remains owned by the caller and stays open after processor cleanup. Closing is idempotent, and `processor.is_closed` reports whether its client is closed.

Constructing a new processor fetches the recipient's and sender's wallet metadata. Restoring through `pending_payment=` uses the saved wallet metadata without discovery. This differs from ordinary client construction, which performs no network I/O.

Finish in-flight calls before closing; closing does not cancel them. A closed processor rejects further payment operations before claiming an initiation or completion attempt. Closing does not discard or persist `pending_payment`; save that state separately, including when an operation raises.

### Start and save a payment

This application function takes the configured `account`, sender wallet address, callback prefix, amount in the recipient asset's smallest units, and a `save_state` function. The callback prefix must include its intended path separator or query key, for example `https://app.example/callback/`. Set `http_client` only when supplying a transport you own.

`save_state` must durably store the JSON in the transaction's protected record and report storage failures. The `finally` block saves partial state after initiation errors too. Return the interaction URI to the sender only after state has been saved successfully.

```python
from open_payments_sdk.process.crud import OpenPaymentsProcessor

def start_payment(
    account,
    sender_wallet_address,
    callback_prefix,
    amount,
    save_state,
    http_client=None,
):
    with OpenPaymentsProcessor(
        recipient=account,
        sender=sender_wallet_address,
        redirect_uri=callback_prefix,
        http_client=http_client,
    ) as processor:
        try:
            return processor.initiate_payment(amount=amount)
        finally:
            save_state(processor.pending_payment.model_dump_json(exclude_unset=True))
```

### Stored consent and completion attempts

`initiate_payment(amount=...)` creates the incoming payment and quote, requests an outgoing payment grant, and returns its interaction redirect URI. It generates a fresh unpredictable `client_nonce` and records the exact `grant_endpoint` used for initiation. These values, the server's `finish_id`, continuation credentials and payment/quote references are part of `pending_payment`. Persist that model before handing the redirect to the sender. Its serialized data contains credentials and must be kept in your protected transaction store.

The existing `get_purchase_endpoint(amount=...)` name remains a compatibility alias for `initiate_payment`. Both names use the same state and initiation guard.

The claimed initiation records `incoming_amount` from the validated request using the recipient's assets. As each stage succeeds, it snapshots the full `incoming_payment`, `quote` and `outgoing_grant` responses, retaining their resource IDs and setting `quoted_amount` to the sender's quoted debit amount. Sending and receiving assets remain independent. Quote expiry strings and grant continuation waits are preserved for application decisions. Persist partial state when initiation raises; a missing response does not establish that the provider created no resource, and the same transaction cannot be restarted implicitly.

This redirect helper requires interaction instructions from the outgoing grant. If the server issues an access token without requiring interaction, the helper raises `ValueError` and retains that approved response and its continuation credentials in `outgoing_grant`, `continue_url` and `continue_id`. The application can use the stored quote and token with the standard API for explicit outgoing creation. The processor does not force another consent request or create a payment automatically while preparing a redirect.

`complete_payment` verifies the callback against that stored context and checks that its sender and recipient match the processor. Missing, malformed or mismatched callbacks and incomplete records are rejected before continuation or outgoing creation. Old records without the original nonce and endpoint cannot be resumed by guessing them from the transaction ID or current wallet metadata.

Each transaction allows one initiation and one completion attempt. The processor sets `completion_started` before sending the continuation and keeps it set on success or failure, including an uncertain HTTP outcome. Persist the mutated state even when completion raises; reconcile uncertain outcomes with the provider before considering another payment attempt.

The incoming-payment and quote helpers validate their resource inputs before requesting a grant. Payment initiation also validates its amount before generating a nonce or claiming the initiation attempt. It validates the interaction finish request before claiming the attempt or requesting any grants, using the same URI contract as the standard grant API. An invalid callback leaves the pending state unchanged, so the application can correct it before starting the payment. Integer amounts are converted to decimal strings; booleans, negative or overflowing amounts and invalid quote receivers are rejected by the existing resource models.

The `redirect_uri` constructor argument remains a callback prefix: the processor appends its transaction ID without inserting a separator. Include the intended path separator or query key in that prefix. Initiation captures the validated callback URI and nonce before creating resources and uses that same finish request for the outgoing grant.

Validated grant responses are retained as snapshots in `pending_payment.incoming_grant` and `pending_payment.quote_grant` before resource creation. Each helper requires an issued access token; a pending grant raises `ValueError` without attempting the incoming payment or quote. Its interaction instructions, continuation credentials and wait remain available in the saved grant for explicit application handling through the standard API. Approved grants retain their token management and expiry metadata even if resource creation fails. These snapshots are omitted from ordinary representations and included in explicit protected state dumps. The helpers do not fall back to a token from an earlier response.

Newly issued access tokens with a nonpositive `expires_in` are rejected before the next resource write. The low-level clients retain the schema's raw expiry metadata; the application tracks elapsed lifetime and schedules any later rotation. The processor preserves continuation waits but does not sleep before `complete_payment`; schedule that call only when the wait has elapsed.

After a validated continuation, `pending_payment.continuation_response` retains a snapshot of the full result, including any issued token and its management URI, permissions and expiry, subject data, and continuation wait. `continue_url` and `continue_id` are updated to the replacement credentials before outgoing creation. These updates are in memory; persist the mutated model when the call returns or raises, including when creation fails. A pending or subject-only continuation raises `ValueError` before creating a payment; its response and replacement continuation credentials remain available for the application's explicit handling. Respect the returned wait before any further continuation request.

Successful creation also stores a snapshot in `pending_payment.outgoing_payment` before returning the payment. Its ID and amounts survive JSON serialization and recovery, and changing the returned payment does not change that snapshot. Old records without these two optional fields still load. These snapshots are omitted from ordinary model representations; explicit dumps contain credentials and payment data and belong in protected storage.

Retaining a result does not reset `completion_started` or make a repeated callback safe to replay. After an HTTP or validation failure, an absent outgoing result does not establish that the provider created no payment. Use the stored context for reconciliation. The processor does not poll pending grants, rotate tokens automatically or restart a failed completion.

The in-process guard synchronizes calls sharing the same pending model. Your application must atomically claim the persisted record before completion to coordinate separate workers, reloaded records or copied models, and retain that durable claim across crashes. Use a separate storage claim or lock; `complete_payment` sets the SDK model's `completion_started` flag after validation and before dispatch. The SDK does not provide a database transaction or replay store.

### Restore saved payment state

Pass a validated `PendingPayment` through the constructor's `pending_payment` argument to continue or reconcile a saved transaction. The example uses the signing `account` above, `saved_state_json` from your protected store, and the callback's once-decoded `interact_ref` and `received_hash`. Supply your `save_state` function and either a borrowed `http_client` or `None` for the default transport. Bind the callback to the expected session, check its deadline and waits, and atomically claim the durable transaction before entering completion.

```python
from open_payments_sdk.process.crud import OpenPaymentsProcessor
from open_payments_sdk.process.models import PendingPayment

restored = PendingPayment.model_validate_json(saved_state_json)
with OpenPaymentsProcessor(
    recipient=account,
    sender=str(restored.sender.id),
    redirect_uri=callback_prefix,
    http_client=http_client,
    pending_payment=restored,
) as processor:
    try:
        outgoing = processor.complete_payment(
            interact_ref=interact_ref,
            received_hash=received_hash,
            pending_payment=processor.pending_payment,
        )
    finally:
        save_state(restored.model_dump_json(exclude_unset=True))
```

Use the saved canonical wallet IDs for the expected sender and recipient, and supply currently authorized signing credentials in `account`. Restoration verifies those wallet identities and uses copies of the stored wallet metadata. It makes no discovery requests and generates no new transaction ID or nonce. Callback verification still uses the original stored grant endpoint and interaction context. Signing credentials may be updated by supplying a new account configuration; the pending state contains no private signing key.

`processor.pending_payment` is the same model passed by the application, so completion claims and validated response snapshots are available for persistence on success or failure. Incomplete or already-claimed records retain the existing completion checks. Both initiation entry points reject a restored transaction, including partial records; use its saved context for reconciliation rather than starting over. The application remains responsible for validating its session deadline and grant expiry policy before completion and for respecting continuation wait values.

## Reference IDs

`PendingPayment.id` is a ULID transaction reference. The unpredictable client nonce is generated separately with `secrets.token_urlsafe(32)` and stored as `client_nonce`. A reference ID does not replace the original nonce in callback verification.

## Offline checks

From the repository root, run the processor tests and complete payment-flow scenarios:

```bash
poetry install
poetry run python -m pytest tests/unit -k processor -ra
poetry run python -m pytest tests/process/test_payment_flow.py -ra
```

These checks use mock HTTP responses and synthetic keys. They cover initiation, callback rejection, partial-state retention, restoration, completion claims, uncertain outcomes and transport ownership. They provide no live settlement evidence. See the [separate live-test instructions](https://github.com/interledger/open-payments-python-sdk#running-tests) for configured-provider and browser scenarios.
