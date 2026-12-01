# Peer-to-peer Open Payments example

This example adapts the [Node.js peer-to-peer example](https://github.com/interledger/open-payments-node/tree/main/examples/peer-to-peer) to the Python SDK. It discovers two wallets, creates an incoming payment and quote, requests an interactive outgoing payment grant, verifies the callback, and submits one outgoing payment.

Running it against configured wallets creates provider records and can send funds after approval in the sender's browser. The requested incoming amount is currently `"1000"` in the recipient asset's smallest units, set in [run.py](run.py). Change that value in the script before running if you need a different amount. The quote determines the sender's debit amount.

## Setup

Use Python 3.10 or newer and Poetry; see the [SDK installation instructions](../../README.md#installation). From the repository root:

```bash
poetry install --with examples
cd examples/peer-to-peer
cp .env.example .env
```

Get wallet addresses and a registered signing key from a compatible provider. The [Open Payments setup guide](https://openpayments.dev/sdk/before-you-begin/) describes the [Interledger test wallet](https://wallet.interledger-test.dev). The client identity's public key must match the private Ed25519 PEM and registered key ID you configure. The sender and recipient must use a connected ILP network.

Edit the `.env` file you just created with your values. These are placeholders:

```env
OP_WALLET_ADDRESS_URL=https://client-wallet.example/client
OP_KEY_ID=your-registered-key-id
OP_PRIVATE_KEY_PATH=/absolute/path/to/private-key.pem

SENDING_WALLET_ADDRESS_URL=https://sender-wallet.example/sender
RECEIVING_WALLET_ADDRESS_URL=https://recipient-wallet.example/recipient
```

| Variable | Meaning |
| --- | --- |
| `OP_WALLET_ADDRESS_URL` | Client identity used when signing and requesting grants |
| `OP_KEY_ID` | Public key's registered `kid` |
| `OP_PRIVATE_KEY_PATH` | Matching private PEM file; use an absolute host path for Docker |
| `SENDING_WALLET_ADDRESS_URL` | Sender's wallet address |
| `RECEIVING_WALLET_ADDRESS_URL` | Recipient's wallet address |
| `CALLBACK_SERVER_URL` | Optional relay URL used by the script; defaults to `http://localhost:3999` |

Use complete HTTPS wallet address URLs. The script loads `.env` beside `run.py`; existing environment variables take precedence. For native runs from the example directory, a relative private-key path is resolved from that directory. Docker mounts the configured host key at `/app/private.key` and sets the container's key-path variable accordingly.

The incoming-payment and quote grants must issue access tokens without interaction. The outgoing payment grant must return redirect interaction instructions. The script stops if these expected grant forms are not returned, or if a newly issued access token has a nonpositive `expires_in`.

## Run with Python

Open two terminals in `examples/peer-to-peer`. In the first, start the callback relay:

```bash
poetry run python callback_server.py
```

In the second, run the payment example:

```bash
poetry run python run.py
```

The script prints an interaction URL and attempts to open it. If automatic browser launch is unavailable, open that URL in your browser and approve the outgoing payment grant on the sender's wallet.

The browser must be able to reach `http://localhost:3999`. The script uses a callback URI of the form `http://localhost:3999/callback/<session-id>`. `CALLBACK_SERVER_URL` changes the script's relay connection, while the browser callback remains on localhost port 3999.

## Run with Docker Compose

With Docker Compose available, run from `examples/peer-to-peer` after configuring `.env` and an absolute host path for the private key:

```bash
docker compose run --rm --build example
```

Compose starts `callback-server`, waits for its health check, and launches the `example` service in an interactive terminal. It publishes the relay on host port 3999. The script connects internally through `http://callback-server:3999`; open the printed interaction URL in your host browser so the redirect reaches `http://localhost:3999`.

The image uses an explicit allowlist of SDK files, package metadata and the two example scripts. Rebuild it after changing the source. Compose passes `.env` values only to `example` and mounts its private key read-only; a missing host key fails instead of creating a directory. The callback relay receives no host file mounts or wallet configuration, and its published port binds to `127.0.0.1`.

From the same directory, stop the relay and remove this Compose project's containers when finished:

```bash
docker compose down
```

## Interaction and payment results

The relay accepts one active session for up to five minutes. Each session has a fresh identifier, one callback and one result retrieval. Duplicate, missing or stale callback values are rejected. Run one example process at a time.

The script verifies the callback against its original client nonce, the server's finish nonce, the interaction reference and the exact initial grant endpoint. It uses the SDK's padded standard Base64 hash encoding. For other integrations, see the [explicit hash-encoding profiles](../../README.md#grant-continuation-and-cancellation).

After verification, the script respects the outgoing grant's remaining continuation wait, accounting for time spent approving the grant. It makes one continuation request and requires an issued access token before outgoing creation. A pending or subject-only continuation stops the example; it does not start a polling loop. The client closes on success or failure, and the callback session is removed or allowed to expire. Grant cancellation and access-token revocation are separate operations.

Outgoing creation reports a payment ID. It does not by itself confirm that the recipient received the intended amount. Check the outgoing payment and recipient's received amount with the provider before treating the payment as complete; sender fees can make sent and debit amounts differ.

This demo keeps its grant and payment context in memory. Each run starts a new flow. After a failure, interruption or uncertain response, reconcile the provider's state before starting another attempt. For saved-state recovery, use the [processor guide](../../src/open_payments_sdk/process/README.md) or persist the necessary context in your application.

Progress logs include resource IDs and the interaction URL needed for approval. Grant objects, access tokens, callback values and full exception details are omitted. CLI failures report the error type and stop.

## Offline checks

From the repository root, run the example and relay tests without provider credentials or a browser:

```bash
poetry install --with examples
poetry run python -m pytest tests/unit/test_example_consent.py -ra
```

These checks use synthetic HTTP responses, test keys and a simulated clock. They cover callback verification, session isolation, continuation waits, issued-token checks, failure cleanup and the nine-request flow. They provide no live settlement evidence. CI runs the optional Flask relay routes on Ubuntu/Python 3.12; see the separate [live-test instructions](../../README.md#running-tests) for provider and browser scenarios.
