# Change log

## 1.0.0 (unreleased)

These are the prepared release notes for 1.0.0. The package has not been published; the release date remains unset.

These changes build on the contributed payment workflows and tests in [#12](https://github.com/interledger/open-payments-python-sdk/pull/12), [#14](https://github.com/interledger/open-payments-python-sdk/pull/14) and [#15](https://github.com/interledger/open-payments-python-sdk/pull/15).

### Added

- Key-free public clients and authenticated clients with matching synchronous and native async operations. Async clients support asyncio and Trio, with explicit transport ownership and cleanup.
- Complete-URL operations for grants, grant continuation, access token management, incoming payments, quotes, outgoing payments and outgoing grant-spent amounts.
- Explicit Ed25519 key-format helpers, prepared-request signature verification, structured SDK errors and typed installed-package metadata.
- Bundled Open Payments v1.5.1 specifications with immutable commit/checksum provenance and explicit synchronization tooling.

### Corrected

- Grant identities, subject requests, continuation variants and access token rotation envelopes; incoming, quote and outgoing payment contracts; uint64 amounts, URI validation and pagination query serialization.
- HTTP connection reuse, configured client behavior, per-call credentials, response validation and redacted diagnostics. Signed operations reject redirects and make no automatic retries.
- Interaction callback verification, session isolation, continuation waits, replacement credentials, saved-state restoration and uncertain payment outcomes in the contributed workflows and examples.
- Dependency constraints and Python selection in CI; optional test dependencies, offline test isolation and explicit live/browser test opt-ins.
- Package metadata, bundled resources, public annotations, wheel/sdist checks and installed-consumer type checks. Docker example inputs and runtime mounts now use explicit file boundaries.

### Compatibility and verification

The distribution remains `open-payments-sdk`, with imports under `open_payments_sdk` and an SDK minimum of Python 3.10. Only optional notebook tooling requires Python 3.11.5 or newer. Cryptography platform restrictions apply; see [installation](https://github.com/interledger/open-payments-python-sdk#installation).

Existing module imports, resource helpers, payment-workflow aliases and saved `buyer`/`seller` fields remain supported. Corrected response models, stricter input validation, SDK errors and reusable client lifetimes can require application changes; follow the [migration guide](docs/migration.md).

The documented public API follows the [versioning and compatibility policy](https://github.com/interledger/open-payments-python-sdk#versioning-and-compatibility) from 1.0.0 onward. Validation fixes can reject messages that violate the pinned Open Payments contracts; release notes describe their integration impact.

Offline tests exercise protocol contracts, independent signature/hash checks, both async backends and payment recovery under mocked HTTP. Live-provider and browser scenarios require explicit configuration and opt-in. Passing offline tests does not establish settlement with a live provider.

The [dated live verification record](docs/live-verification.md) documents nine guide scenarios and eleven funded test-wallet payments using SDK 0.1.0, including observed incoming-payment response and consent-page limitations. Those historical executions are separate from the final 1.0.0 artifact checks.

See [release preparation](docs/releasing.md) for the artifact and publication procedure.
