# openprovider

Python library and command line tool (`op`) for the
[Openprovider](https://www.openprovider.com) REST API: search and register
domains, and manage nameservers, DNS and contacts. No dependencies, Python 3.12+.

This is not an official Openprovider project.

## Install

```sh
uv tool install .        # from a checkout; or: pipx install .
```

This installs `op`, and the same command as `openprovider` in case `op` is
already taken (1Password's CLI has that name too). `./op` runs the checkout
without installing.

## Credentials

1. In the Openprovider control panel, enable API access and whitelist the IP you
   call from (or allow all).
2. Run `op login --new`. It asks for your username and password, tries them, and stores
   the username in `~/.config/openprovider/credentials`. The password is only stored if
   you say so.

Without a stored password, `op` asks for it when it has to log in. A login lasts two
days; its token is kept in `~/.cache/openprovider`, readable by you alone.

To use a password manager, put the command that prints the password in the file. Your
password manager then decides whether to ask you for permission:

```sh
OP_PASSWORD_COMMAND=pass show openprovider
```

On a server or in CI, set the environment variables `OP_USERNAME` and `OP_PASSWORD` (or
`OP_PASSWORD_COMMAND`); they override the file, as do `OP_IP` and `OP_API`. In your own
code, pass `Config(username=..., password=...)`, where the password can also be a function
that gets it. See [credentials.example](credentials.example) for every setting.

## Find a short, cheap domain

```sh
op search s2s                          # two-letter extensions, renewal up to 15 a year
op search 's?s' --tld li nl            # ? is a letter, # a digit, * either
op search s2s go2 --max-renew 10 --max-first-year 10
op search s2s --max-tld-length 3       # also .com, .net, .org, ...
op search s2s --json
```

Results are filtered and sorted on the **renewal** price, so a 0.99 first year
that renews at 30 does not show up. Extensions are filtered on price before
availability is checked. Premium names are left out unless you pass
`--premium`; their renewal price is shown as unknown, `op price` looks it up.
To register one, agree to its price with `op register ... --accept-premium 250`.

`op register` shows the live renewal price of that exact name before asking. With
`--max-renew` it refuses when renewal costs more.

Prices are in your account's currency, exclude VAT, and are the ones for
accounts **with an Openprovider membership**. Without one you pay more:
`op tld li` shows both, as `reseller_price` (member) and `create_price`.

The price list takes the API about 20 seconds and is then cached for a day;
`--refresh` fetches it again. Availability and first-year prices are always live.

## Other commands

`op --help` lists everything. `op <command> --help` explains what a command needs, in
which format, with an example; you also get the example when something is missing.

```sh
op check example.nl example.eu           # availability + registration price
op price example.eu                      # live renewal and first-year price
op requirements ca                       # extra data an extension asks for
op register example.ca --owner XX123456-NL --data legal_type=CCO
op register example.eu --owner XX123456-NL --max-renew 10 --ns ns1.example.net

op transfer example.nl --owner XX123456-NL   # asks for the auth code
op transfer-approve example.nl
op trade example.be --owner XX654321-NL  # change of owner through the registry

op domains                               # all domains: status, expiry, autorenew, NS
op domain example.com                    # everything about one domain
op ns example.com ns1.example.net ns2.example.net
op nsgroup-add mine ns1.example.net ns2.example.net   # reuse with --ns-group mine
op autorenew example.com on
op privacy example.com on                # hide the contacts from WHOIS
op set example.com owner_handle=XX123456-NL is_private_whois_enabled=true

op delete example.com                    # restorable while in quarantine
op restore example.com                   # shows the price first

op contacts                              # handles, for --owner and the like
op contact-add --first-name Ann --last-name Lee --company "Example BV" \
    --email ann@example.com --phone "+31 20 1234567" \
    --street Dam --number 1 --zipcode 1012JS --city Amsterdam --country NL
op contact-set XX123456-NL --email new@example.com   # for every domain that uses it
op contact-rm XX123456-NL

op dns example.com                       # records (@ is the zone itself)
op dns-add example.com MX @ mx.example.net --prio 10
op dns-set example.com A @ 192.0.2.1     # replace all A records at @
op dns-rm  example.com TXT _old "value"  # --all removes every match

op api                                   # every operation of the API ...
op api ssl                               # ... or one section
op api domains.suggest_name_domain --describe  # its fields
op api domains.suggest_name_domain name=example limit=5
op api customers.create_customer --template > owner.json   # fill in, then:
op api customers.create_customer - < owner.json
op raw GET domains -p limit=5            # any path, exactly as you type it
```

Every command that changes something prints the request and asks
`Apply? [y/N]`. `-y` skips the question.

`--dry-run` (`-n`) sends nothing, but does check whether it would work. The exit
status tells the result. Every change also says what it costs, and the same checks
run before a real change:

```console
$ op register example.li --owner XX123456-NL --max-renew 10 --dry-run
ok      availability: free
ok      renewal: 6.56 EUR a year, within 10
ok      cost: 6.56 EUR excluding VAT, 7.94 EUR including 21%; balance 137.70, 129.76 afterwards
ok      extra data: complete
ok      contact XX123456-NL: Example BV
POST domains
...
(dry run, nothing sent)
```

The VAT rate is the one of your Openprovider account; without VAT it is left out.
`op api` and `op raw` cannot know what an operation costs, and say so.

Some extensions have a contract that you sign once, on the website of Openprovider. A dry
run fails when it is not signed yet; `op contracts` lists them all.

Openprovider can still refuse for reasons its API does not tell beforehand.

### Output

Lists are tables. Commands that show one thing print a `name: value` line for each field
that has a value, with a dot for nested ones. `op api` and `op raw` always print JSON.

```console
$ op contact XX123456-NL | grep '^address'
address.street: Dam
address.city: Amsterdam
```

### In scripts

`--json` gives JSON on standard output; messages go to standard error, and any
failure exits with a non-zero status. `check`, `price` and `search` read names from
standard input when you pass `-`.

```sh
op domains --json > domains.json                     # everything about all domains
op domains --json | jq -r '.[] | select(.autorenew != "on") | .domain | "\(.name).\(.extension)"'
op check - < names.txt
op autorenew example.com off -y
```

## Library

```python
from decimal import Decimal
from openprovider import Client, dns, domains, preflight, search

client = Client()  # credentials as above, or Client(Config(username=..., password=...))

criteria = search.Criteria(max_tld_length=2, max_renew=Decimal(10))
for offer in search.search(client, ["s2s"], criteria):
    print(offer.name, offer.renew, offer.first_year)

settings = domains.Settings(owner="XX123456-NL", ns_group="mine")
print(preflight.registration(client, "example.li", settings))  # would it work?
client.apply(domains.create_domain("example.li", settings))

# Functions that modify something return a Change. Nothing is sent until you apply it.
change = dns.add_records("example.com", [dns.make_record("example.com", "A", "www", "192.0.2.1")])
print(change.method, change.path, change.body)
client.apply(change)
```

The modules `domains`, `dns`, `customers`, `additional_data` and `tlds` make common
tasks easy, `search` finds domains and `preflight` tells whether a change would work
and what it costs.

The `openprovider.api` package has every operation of the API, typed and documented,
with one module per section. Names come straight from the
[API documentation](https://docs.openprovider.com): `CreateDomain` is
`create_domain`, in every module.

```python
from openprovider import Client, api

client = Client()
orders = api.ssl.list_orders(client, status="ACT")  # all pages
client.apply(api.customers.update_customer("XX123456-NL", vat="NL123456789B01"))
```

Every error derives from `openprovider.OpenproviderError`. The package is typed.

The library checks input before it sends anything, and raises `InvalidInputError` (also
a `ValueError`) for what cannot be right: names, handles, nameservers, periods, email
addresses, and DNS values that do not fit their type. Rules that differ per registry are
left to Openprovider. The functions in `openprovider.api` send what you give them; their
types are for your type checker.

`NoAnswerError` means that a request was sent but no answer came back. The change may
have been made, so look before you try again: a second renewal costs money.

## Development

```sh
uv sync
uv run ruff format --check && uv run ruff check && uv run mypy && uv run pytest
```

`src/openprovider/api` is generated. To update it, download the specification and
run `uv run tools/generate_api.py`.

The tests run against a local fake server and never contact Openprovider.
`tests/test_e2e.py` runs every `op` command through the whole library, and fails
when a command or public library function is not covered.

`uv run pytest -m live` runs the read-only commands against the real API, with
your own credentials. It never changes anything.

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
  `Client.list_all()` follows the pages.

## License

[MIT](LICENSE)
