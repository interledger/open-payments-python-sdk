# Development type checks

From the repository root, install the development dependencies and check the SDK:

```sh
poetry install
poetry run python -m mypy
```

The strict check covers every SDK module and targets Python 3.10. The Pydantic
plugin preserves the models' validated input coercion and existing aliases.
Only the two `http-message-signatures` facade modules allow implicit re-exports,
matching their public imports. The SDK's own exports remain strict.

The local stub describes the public function in
[`rfc3986-validator` 0.1.1](https://pypi.org/project/rfc3986-validator/0.1.1/),
which does not provide type information. Its implementation returns a regular
expression match or `None`; callers use the match's span to check the complete
URI. Recheck this contract when updating the dependency:

```sh
poetry run python -m mypy.stubtest rfc3986_validator --mypy-config-file pyproject.toml
```

The configuration and stub are included in source distributions. They do not add
a runtime dependency or install a replacement for the validator.
