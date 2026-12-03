# Live Open Payments verification

This records verification against Interledger Test Wallet on **2 December 2026**, using SDK **0.1.0** at commit [`30b82e6`](https://github.com/interledger/open-payments-python-sdk/commit/30b82e6fc4aa9bdaf9ae09b8dc54575bfc03e66d) and the bundled Open Payments **v1.5.1** contracts. Tests used play-money balances, a GBP sender wallet address and two distinct EUR recipient wallet addresses, all with asset scale 2.

The results describe that SDK revision and deployment on that date. Check each release candidate separately using the [release procedure](releasing.md).

## Guide scenarios

The nine scenarios follow the Open Payments guides reviewed with the [Elixir snippets contribution](https://github.com/interledger/open-payments/pull/865). The payment phase ran from approximately **11:57 to 12:11 Europe/Bucharest** (09:57–10:11 UTC).

| Scenario | Result | Outgoing payments | Total debit, GBP | Total received, EUR |
| --- | --- | ---: | ---: | ---: |
| Verify wallet-address ownership | Passed | 0 | — | — |
| Request a grant for future outgoing payments | Passed | 0 | — | — |
| Accept a one-time payment | Passed | 1 | 2.60 | 3.10 |
| One-time remittance, fixed debit amount | Passed | 1 | 3.10 | 3.70 |
| One-time remittance, fixed receive amount | Passed | 1 | 2.60 | 3.10 |
| Recurring remittance, fixed debit amount | Passed | 2 | 6.20 | 7.40 |
| Recurring remittance, fixed receive amount | Passed | 2 | 5.20 | 6.20 |
| Recurring subscription, fixed incoming amount | Passed | 2 | 5.20 | 6.20 |
| Split payments to distinct recipient wallet addresses | Passed | 2 | 5.20 | 6.20 |
| **Total** | **Passed** | **11** | **30.10** | **35.90** |

Amounts reflect the test wallet's conversion during these executions. Ordinary fixed-receive scenarios received EUR 3.10 per payment; fixed-debit scenarios debited GBP 3.10 and received EUR 3.70. The split used **50/50, EUR 3.10 per recipient**, adapting the guide's 99/1 example so both payments exceeded EUR 3.00.

### Payment and grant checks

- All eleven outgoing-payment creation requests returned HTTP 201. Subsequent GETs confirmed receipt, the intended incoming-payment receiver and matching scenario metadata. Each final outgoing payment had `failed: false`; its observed `sentAmount` equalled its `debitAmount`.
- All eleven incoming payments ended with `completed: true`. Five were already marked completed by the resource server. The remaining six were explicitly completed through the incoming-payment API **after** the received funds and expected amounts had been verified.
- Both quote-based outgoing-payment creation and the `incomingPayment`/`debitAmount` creation form were exercised.
- Interactive grant flows verified the callback hash before grant continuation. Each recurring scenario made two payments in distinct **two-minute intervals**, using the same access token, and verified that grant-spent amounts reset between intervals.
- Incoming and outgoing payment metadata descriptions began with `Open Payments Python SDK integration test` and identified the scenario, payment number and recipient role.
- All 26 grants issued during the seven payment scenarios were cancelled successfully with HTTP 204. The two scenarios without outgoing payments also completed grant cancellation. Callback listeners and test workers stopped; no recurring scheduler remained running.

Wallet-address ownership verification checked the returned subject. The future-payments scenario requested a grant without a receiver, checked its initially unspent amounts, and cancelled it without creating an outgoing payment.

### Coverage boundaries

The recurring scenarios covered two accelerated intervals rather than a calendar-month subscription. The split covered two recipients with equal amounts rather than the guide's 99/1 allocation. Earlier unfunded incoming payments used for preflight checks later expired and are excluded from the eleven funded-payment results.

The guide scenarios used a separate finite Python SDK harness with consent through the test wallet's browser interface. They were not executions of the repository's Selenium browser test. The committed offline suites, opt-in API integration tests and browser tests have their own [running instructions](../README.md#running-tests). Native async clients have offline asyncio/Trio coverage; the funded guide batch above used the synchronous client.

## Observed resource-server compatibility

### GET incoming payment without an access token

Fresh active incoming payments reproduced a response-contract mismatch at `ilp.interledger-test.dev`. On **2 December 2026, 13:05–13:06 Europe/Bucharest** (11:05–11:06 UTC), two new unfunded incoming payments were read both with and without an access token, before and after the shorter expiry.

All four successful GET responses **without an access token**, captured before the relevant expiry, returned HTTP 200 with only `receivedAmount` and `authServer`. Their bodies had this shape, with the authorization-server URL anonymized:

```json
{
  "receivedAmount": {
    "value": "0",
    "assetCode": "EUR",
    "assetScale": 2
  },
  "authServer": "https://authorization-server.example/"
}
```

The [v1.5.1 response schema](https://github.com/interledger/open-payments-specifications/blob/e09424bb04bab698a79e4f76a4022322de9709f2/openapi/resource-server.yaml#L924-L1028) requires `id`, `completed`, `receivedAmount`, `createdAt`, `methods` and `authServer`. Four fields were therefore missing: `id`, `completed`, `createdAt` and `methods`. The published schema bytes matched the SDK's bundled schema.

The SDK raised `ResponseError(reason="validation", status=200)` for these incomplete responses. GET with an access token validated normally and confirmed that the incoming payments were incomplete and unfunded. Where a grant authorizes the incoming-payment `read` action, that authenticated operation was usable on this deployment. The SDK retains the specified response requirements for GET without an access token.

An earlier lifecycle investigation observed the same two-field response after grant cancellation, access-token revocation and explicit incoming-payment completion, and on a previously funded/completed incoming payment. The fresh reproduction establishes that the mismatch also occurs before those transitions.

### Incoming-payment expiry

The incoming payment with a sixty-second expiry returned HTTP 401 after expiry for GET both with and without an access token. A newly issued access token for the incoming-payment `read` action also received 401 for that expired incoming payment, while successfully reading the separate ten-minute active control before and afterward. The original access token still read the active control successfully as well. A previously expired incoming payment from the earlier investigation again returned 401.

The retest comprised seven GETs without an access token and nine with an access token. Requests without an access token also omitted HTTP message signatures and cookies. Both temporary grants were cancelled with HTTP 204; no quote or outgoing payment was created.

The [specification's expiry rule](https://github.com/interledger/open-payments-specifications/blob/e09424bb04bab698a79e4f76a4022322de9709f2/openapi/resource-server.yaml#L100-L102) requires rejection of further payments after `expiresAt`; it does not explicitly define a retention period or continued GET availability after expiry. Rafiki's [reviewed expiry handler](https://github.com/interledger/rafiki/blob/4f0b65edccfb012065a8e5a27691b77fffedbc47/packages/backend/src/open_payments/payment/incoming/service.ts#L357-L386) soft-deletes expired incoming payments that never received funds and retains those that received funds. This is consistent with the observed expired, unfunded incoming payment becoming unreadable; the deployed Rafiki version was not verified.

The [GET operation](https://github.com/interledger/open-payments-specifications/blob/e09424bb04bab698a79e4f76a4022322de9709f2/openapi/resource-server.yaml#L497-L568) documents HTTP 404 for an incoming payment not found and [HTTP 401 for authorization being required](https://github.com/interledger/open-payments-specifications/blob/e09424bb04bab698a79e4f76a4022322de9709f2/openapi/resource-server.yaml#L1474-L1503), without an expiry-specific mapping. The intended status for an expired incoming payment removed from retrieval remains a clarification. The missing fields in HTTP 200 responses before expiry are independently confirmed.

## Observed consent-page behavior

The test wallet's consent page displayed Accept/Decline without an explanatory message for one-time and recurring outgoing-payment grants limited only by `receiveAmount`. A debit-amount-limited grant displayed an amount message. The requested and granted access contained the receive-amount limit, and subsequent payments succeeded.

This concerns the grant-consent explanation; scenario metadata remained present on both incoming and outgoing payments. The UI finding was reported as [interledger/testnet#2297](https://github.com/interledger/testnet/issues/2297).

## Release interpretation

The successful funded scenarios establish interoperability for the tested flows on this deployment. They do not establish that every response from that resource server conforms to Open Payments v1.5.1. In particular, applications using GET incoming payment without an access token must account for the response-validation failure observed above until the resource server returns the specified fields.

No wallet identifiers, access tokens, grant continuation credentials, callback capabilities or payment-method secrets are included in this verification record.
