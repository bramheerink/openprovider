# openprovider

Python library and command line tool (`openprovider`) for the
[Openprovider](https://www.openprovider.com) REST API: search and register
domains, and manage nameservers, DNS and contacts. No dependencies, Python 3.12+.

This is not an official Openprovider project.

> [!WARNING]
> **There is no test mode: everything goes to your live account, and registering, renewing,
> transferring and restoring domains costs money.** Try commands with `--dry-run` first: that
> checks and shows the change without sending it. In Python, look at the `Change` before you
> pass it to `client.apply()`. If Openprovider gave you a test environment, put its address in
> `OPENPROVIDER_API` or `Config(api_url=...)`.

## Install

```sh
uv tool install '.[completion]'     # the command, from a checkout; or: pipx install '.[completion]'
uv add git+https://github.com/bramheerink/openprovider    # the library, in your project
```

`[completion]` is for the Tab key, see the [guide](docs/cli.md#the-tab-key); without it the tool
has no dependencies. `./openprovider` runs the checkout without installing. For a shorter name,
make an alias; `op` is already the name of 1Password's CLI.

## On the command line

```sh
openprovider login --new                         # store your username and log in
openprovider search s2s --max-renew 10           # free names that stay cheap
openprovider register example.li --owner XX123456-NL --dry-run
openprovider dns example.com
openprovider register --help                     # every command explains itself
```

Read on in the [command line guide](docs/cli.md): credentials, recipes, output and exit codes.

## In Python

```python
from openprovider import Client, Config, dns, domains

client = Client(Config(username="me", password="secret"))

for found in domains.check_domain(client, [domains.parse_domain("example.li")], timeout=15):
    print(found.name, found.status, found.price)

for record in dns.list_zone_records(client, "example.com"):
    print(record)
```

Read on in the [library guide](docs/library.md): changes, errors and what the library
guarantees.

## More

- [CHANGELOG.md](CHANGELOG.md): what changed, and what breaks
- [CONTRIBUTING.md](CONTRIBUTING.md): run the tests, without an Openprovider account

## License

[MIT](LICENSE)
