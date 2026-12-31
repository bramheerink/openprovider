# openprovider

Python library and command line tool (`openprovider`) for the
[Openprovider](https://www.openprovider.com) REST API: search and register
domains, and manage nameservers, DNS and contacts. No dependencies, Python 3.12+.

This is not an official Openprovider project.

## Install

```sh
uv tool install .        # from a checkout; or: pipx install .
```

This installs the `openprovider` command. `./openprovider` runs the checkout without
installing. For a shorter name, make an alias; `op` is already the name of 1Password's
CLI.

## Credentials

1. In the Openprovider control panel, enable API access and whitelist the IP you
   call from (or allow all).
2. Run `openprovider login --new`. It asks for your username and password, tries them,
   and stores the username in `~/.config/openprovider/credentials`. The password is only
   stored if you say so.

Without a stored password, `openprovider` asks for it when it has to log in. A login
lasts two days; its token is kept in `~/.cache/openprovider`, readable by you alone.

To use a password manager, put the command that prints the password in the file. The
first line it prints is the password. Your password manager then decides whether to ask
you for permission:

```sh
OPENPROVIDER_PASSWORD_COMMAND=pass show openprovider
```

On a server or in CI, set the environment variables `OPENPROVIDER_USERNAME` and
`OPENPROVIDER_PASSWORD` (or `OPENPROVIDER_PASSWORD_COMMAND`); they override the file, as
do `OPENPROVIDER_IP` and `OPENPROVIDER_API`. In your own code, pass
`Config(username=..., password=...)`, where the password can also be a function that
gets it. See [credentials.example](credentials.example) for every setting.

## Find a short, cheap domain

```sh
openprovider search s2s                          # two-letter extensions, renewal up to 15 a year
openprovider search 's?s' --tld li nl            # ? is a letter, # a digit, * either
openprovider search s2s go2 --max-renew 10 --max-first-year 10
openprovider search s2s --max-tld-length 3       # also .com, .net, .org, ...
openprovider search s2s --json
```

Results are filtered and sorted on the **renewal** price, so a 0.99 first year that
renews at 30 does not show up. Extensions are filtered on price before availability is
checked. Premium names are left out unless you pass `--premium`; their renewal price is
shown as unknown, `openprovider price` looks it up. To register one, agree to its price
with `openprovider register ... --accept-premium 250`. Without the exact price nothing is sent,
also not with `-y`; the same goes for `transfer`, `trade`, `renew` and `restore`. In your own code,
`client.apply()` raises `PremiumNameError` for changes made with the `domains` module. The
`api` module and `openprovider api` and `raw` send what you give them, without this check.

To register what you find, add `--register` and an owner. It asks which names you want, then
checks and shows the cost of each, and asks again before it pays, unless you pass `-y`:

```sh
openprovider search s2s --register --owner XX123456-NL --privacy
```

`openprovider register` shows the live renewal price of that exact name before asking.
With `--max-renew` it refuses when renewal costs more.

Prices are in your account's currency, exclude VAT, and are the ones for
accounts **with an Openprovider membership**. Without one you pay more:
`openprovider tld li` shows both, as `reseller_price` (member) and `create_price`.

The price list takes the API about 20 seconds and is then cached for a day;
`--refresh` fetches it again. Availability and first-year prices are always live.

## Other commands

`openprovider --help` lists everything. `openprovider <command> --help` explains what a
command needs, in which format, with an example; you also get the example when something
is missing.

```sh
openprovider check example.nl example.eu           # availability + registration price
openprovider price example.eu                      # renewal and first year of this exact name
openprovider price eu .co.uk                       # normal prices of an extension
openprovider requirements ca                       # extra data an extension asks for
openprovider register example.ca --owner XX123456-NL --data legal_type=CCO
openprovider register example.eu --owner XX123456-NL --max-renew 10 --ns ns1.example.net

openprovider transfer example.nl --owner XX123456-NL   # asks for the auth code
openprovider transfer-approve example.nl
openprovider trade example.be --owner XX654321-NL  # change of owner through the registry

openprovider domains                               # all domains: status, expiry, autorenew, NS
openprovider domain example.com                    # everything about one domain
openprovider ns example.com ns1.example.net ns2.example.net
openprovider ns example.com ns1.example.com=192.0.2.1 ns2.example.net   # with its address
openprovider nsgroup-add mine ns1.example.net ns2.example.net   # reuse with --ns-group mine
openprovider autorenew example.com on
openprovider privacy example.com on                # hide the contacts from WHOIS
openprovider set example.com owner_handle=XX123456-NL is_private_whois_enabled=true

openprovider delete example.com                    # restorable while in quarantine
openprovider restore example.com                   # shows the price first

openprovider contacts                              # handles, for --owner and the like
openprovider contact-add --first-name Ann --last-name Lee --company "Example BV" \
    --email ann@example.com --phone "+31 20 1234567" \
    --street Dam --number 1 --zipcode 1012JS --city Amsterdam --country NL
openprovider contact-set XX123456-NL --email new@example.com   # for every domain that uses it
openprovider contact-rm XX123456-NL

openprovider dns example.com                       # records (@ is the zone itself)
openprovider dns-add example.com MX @ mx.example.net --prio 10
openprovider dns-set example.com A @ 192.0.2.1     # replace all A records at @, keep the TTL
openprovider dns-rm  example.com TXT _old "value"  # --all removes every match

openprovider api                                   # every operation of the API ...
openprovider api ssl                               # ... or one section
openprovider api domains.suggest_name_domain --describe  # its fields
openprovider api domains.suggest_name_domain name=example limit=5
openprovider api customers.create_customer --template > owner.json   # fill in, then:
openprovider api customers.create_customer - < owner.json
openprovider raw GET domains -p limit=5            # any path, exactly as you type it
```

Every command that changes something prints the request and asks
`Apply? [y/N]`. `-y` skips the question.

`ns`, `set` and `nsgroup-set` refuse other nameservers while DNSSEC is on: the registry would
keep the keys of the old ones, and the domain becomes unreachable. Turn it off first, send the
new `dnssec_keys` along with `set`, or pass `--accept-dnssec` when the new nameservers sign with
the same keys. In your own code that is `accept_dnssec=True`; without it you get a
`DnssecError`.

`--dry-run` (`-n`) sends nothing, but does check whether it would work. The exit
status tells the result. Every change also says what it costs, and the same checks
run before a real change:

```console
$ openprovider register example.li --owner XX123456-NL --max-renew 10 --dry-run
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
`openprovider api` and `openprovider raw` cannot know what an operation costs, and say
so.

Some extensions have a contract that you sign once, on the website of Openprovider. A
dry run fails when it is not signed yet; `openprovider contracts` lists them all.

Openprovider can still refuse for reasons its API does not tell beforehand.

### Output

Lists are tables. Commands that show one thing print a `name: value` line for each field
that has a value, with a dot for nested ones. `openprovider api` and `openprovider raw`
always print JSON.

```console
$ openprovider contact XX123456-NL | grep '^address'
address.street: Dam
address.city: Amsterdam
```

### In scripts

`--json` gives JSON on standard output; messages go to standard error, and any
failure exits with a non-zero status. `check`, `price` and `search` read names from
standard input when you pass `-`.

A password or auth code in the arguments stays in your shell history, so those are refused.
Pass `-` and send them on standard input; in a terminal `--auth-code -` asks for the code.

```sh
openprovider transfer example.nl --owner XX123456-NL --auth-code - < code.txt
openprovider api domains.update_domain - < fields.json
```

Some registries are slow or do not answer. `search` then shows what it did find and names
the rest on standard error; `check` gives those the status `unknown`. You decide how long to
wait for each name: `--timeout 15` skips those without an answer after 15 seconds. The
default is 60. Quite a few registries need 10 to 13 seconds, so a lower limit misses some.
Names of one extension are checked 15 per request, with at most 24 requests at a
time. When a group gets no answer, its names are asked again one by one, with the same limit,
unless Openprovider says that its limit on calls was reached.

In a terminal, `search` counts the checks and shows each free name as soon as it is found.

```sh
openprovider domains --json > domains.json                     # everything about all domains
openprovider domains --json | jq -r '.[] | select(.autorenew != "on") | .domain | "\(.name).\(.extension)"'
openprovider check - < names.txt
openprovider autorenew example.com off -y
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

Every function waits for its answer. To keep your application responsive, call it in
another thread; one `Client` can be shared by all of them. `timeout` limits the wait per
request. To follow a long search, pass `on_progress` to `search.search` or `on_result` to
`domains.check_domain`:

```python
import asyncio
from concurrent.futures import ThreadPoolExecutor

names = [domains.parse_domain("example.li"), domains.parse_domain("example.eu")]

# With threads: show() gets the finished future, and with it the result or the error.
pool = ThreadPoolExecutor()
future = pool.submit(domains.check_domain, client, names, timeout=15)
future.add_done_callback(show)

# With asyncio:
found = await asyncio.to_thread(domains.check_domain, client, names, timeout=15)
```

Every error derives from `openprovider.OpenproviderError`. The package is typed.

The library checks input before it sends anything, and raises `InvalidInputError` (also
a `ValueError`) for what cannot be right: names, handles, nameservers, periods, email
addresses, and DNS values that do not fit their type. Rules that differ per registry are
left to Openprovider. The functions in `openprovider.api` send what you give them; their
types are for your type checker.

`NoAnswerError` means that a request was sent but no usable answer came back. The change may
have been made, so look before you try again: a second renewal costs money.

## Development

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

## License

[MIT](LICENSE)
