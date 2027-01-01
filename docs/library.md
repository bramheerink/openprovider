# Library guide

The package is typed, so your editor and type checker know what every function takes and
returns. Importing or using it never prints, asks a question or ends your program; warnings go
to the logger `openprovider`.

## Connect

```python
from openprovider import Client, Config

client = Client(Config(username="me", password="secret"))
```

| `Config` | Default | |
|---|---|---|
| `username` | | |
| `password` | | the password, or a function that gets it; only called to log in |
| `api_url` | `https://api.openprovider.eu/v1beta` | **the live API** |
| `ip` | `0.0.0.0` | tie the login token to this address; the default is any |
| `cache_dir` | `None` | where to keep the token and price list between runs |

`Client()` without a `Config` uses the settings of the command line tool: environment variables
and `~/.config/openprovider/credentials`. Do not use that in a web application: pass a
`Config`. A password command in that file may ask for something in the terminal.

The client logs in when needed. A token lasts two days; when Openprovider refuses it, the client
logs in once more and repeats the request. One `Client` can be shared by all your threads, and
they share the login.

## Changes

```python
from decimal import Decimal
from openprovider import Client, dns, domains, preflight, search

client = Client()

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

A `Change` made with `domains` or `dns` is checked twice: when you make it, and for prices and
groups again when you apply it. These say yes to a danger:

| Argument | Without it |
|---|---|
| `accept_premium_fee=Decimal("250")` | `PremiumNameError` for a premium name, unless it is exactly the price |
| `accept_dnssec=True` | `DnssecError` for other nameservers while DNSSEC is on |
| `delete_domain(..., skip_quarantine=True)` | the domain stays restorable for a while |

These cost money: `create_domain`, `transfer_domain`, `trade_domain`, `renew_domain` and
`restore_domain`. `preflight` tells how much.

## Every operation of the API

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

These functions send what you give them, without the checks of the other modules.

## Threads and asyncio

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

## Errors

Every error derives from `openprovider.OpenproviderError`.

| Error | When | What to do |
|---|---|---|
| `InvalidInputError` | a value cannot be right; also a `ValueError` | correct it; nothing was sent |
| `PremiumNameError` | a premium name without its exact price | ask, then pass `accept_premium_fee` |
| `DnssecError` | other nameservers would break DNSSEC | turn it off first, or pass `accept_dnssec` |
| `NotFoundError` | not in this account | |
| `ConfigError`, `MissingCredentialsError` | settings are missing or wrong | |
| `AuthenticationError` | the login was refused | check the password, API access and allowed IP addresses |
| `ApiError` | Openprovider refused; see `status`, `code` and `message` | with code 50 or status 429, wait: too many requests |
| `TransportError` | the API could not be reached; nothing was changed | try again |
| `NoAnswerError` | sent, but no usable answer | **a change may have been made: look before you try again** |
| `UnexpectedResponseError` | an answer that is not as documented | |

`AuthenticationError` is an `ApiError`, and `NoAnswerError` is a `TransportError`: catch those
first. A change is never sent again after a timeout or a server error. Only when Openprovider
says that the login has expired, it is sent once more: the first one was refused.

## What the library takes care of

- **Names** are sent in lower case, without a final dot and in their `xn--` form. `x.co.uk` is
  split at the first dot. Letters that two IDNA standards treat differently, such as `ß`, are
  refused. `domains.to_unicode` gives the readable form, to show next to the real name.
- **Input** that cannot be right is refused before anything is sent: names, handles, periods,
  email addresses and DNS values that do not fit their type. Rules that differ per registry are
  left to Openprovider.
- **DNS** changes send only what goes and what comes, never the whole zone. `dns.find_records`
  gives the records to remove or replace. A long TXT value stays in one piece; Openprovider
  splits it.
- **Checks** go 15 names per request, at most 24 requests at a time. A name without an answer
  gets the status `unknown`, and `problem` tells why: `CALLS_LIMIT`, `REGISTRY_BUSY` or
  `NO_ANSWER`. Openprovider itself calls a name that it did not check `active`, like one that is
  taken. Other statuses are as Openprovider gives them.
- **Lists** have all pages. When there are fewer results than Openprovider reports, a warning is
  logged.
- **Time**: every request has a timeout, 60 seconds unless you pass another.
