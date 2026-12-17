PY ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)

.PHONY: verify contract-test test

verify:
	$(PY) -m unittest discover -s tests
	$(PY) validate.py

contract-test:
	cargo test --locked --manifest-path contracts/receipt_registry/Cargo.toml

test: verify contract-test
