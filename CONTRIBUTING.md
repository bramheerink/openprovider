# Contributing

## Development

You need [uv](https://docs.astral.sh/uv/), but no Openprovider account.

```sh
uv sync
uv run ruff format --check && uv run ruff check && uv run mypy && uv run pytest
```

`src/openprovider/api` is generated. To update it, download the specification and
run `uv run tools/generate_api.py`.

The tests run against a local fake server and never contact Openprovider.
`tests/test_e2e.py` runs every `openprovider` command through the whole library, and
fails when a command or public library function is not covered.

`uv run pytest -m live` runs the read-only commands against the real API, with
your own credentials. It never changes anything.

## Rules

- The library does not know the command line tool. Outside `src/openprovider/cli`, nothing
  prints, asks, exits, or imports from `cli`. `tests/test_layers.py` checks that.
- No dependencies: the standard library only. `argcomplete` is optional, for the Tab key.
- Never put credentials, real contact handles or auth codes in code, tests, issues or logs.
  Examples use `XX123456-NL`, `example.com` and `192.0.2.1`.
- Write American English.
- Describe what users notice in [CHANGELOG.md](CHANGELOG.md), under the version in
  `pyproject.toml`. Say so when it breaks code or scripts.

## API notes

- The full OpenAPI 2.0 spec is at <https://docs.openprovider.com/swagger.json>.
  Download it to `openprovider-swagger.json` (ignored by git) and look up any
  endpoint with `jq '.paths | keys' openprovider-swagger.json`.
- Responses are wrapped as `{code, desc, data, warnings}`. `code != 0` means
  an error, sometimes even with HTTP 200. An invalid token gives HTTP 500 with
  code 196, not 401.
- Domain endpoints take the numeric domain **id**, not the name. The library
  looks up the id via `GET domains?domain_name_pattern=&extension=`.
- Domains are `{name, extension}` pairs. `x.co.uk` is split at the first dot.
- DNS changes go through `PUT dns/zones/{name}` with
  `records: {add, remove, replace, update}`. A record removal must match the
  stored record, with a relative name and without `ttl`: with `ttl` the API
  reports success but removes nothing.
- `domains/check` accepts 15 domains per request, not 20 (code 701).
- Lists are paged with `limit`/`offset`, and `data.total` gives the count.
  `Client.list_all()` follows the pages, and logs a warning when it gets fewer results than
  the API reports.
