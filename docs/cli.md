# Command line guide

`openprovider --help` lists the commands, and `openprovider <command> --help` shows the options
and an example.

## The Tab key

Press Tab to complete what you type; press it twice to see what fits there and what it is for:

```console
$ openprovider ns<Tab><Tab>
nsgroup-add  create a nameserver group
nsgroup-rm   remove a nameserver group
nsgroup-set  replace the nameservers of a group
nsgroups     list nameserver groups
ns           show or set nameservers

$ openprovider register example.li --owner <Tab><Tab>
XX123456-NL  Example BV
XX654321-NL  Ann Smith

$ openprovider dns-add example.com A <Tab><Tab>
<name>  www or www.example.com; @ is the zone itself
```

This needs the `argcomplete` package, which `uv tool install '.[completion]'` includes. Turn it on
once; it works in the next terminal you open:

```sh
mkdir -p ~/.local/share/bash-completion/completions
openprovider --completion bash > ~/.local/share/bash-completion/completions/openprovider
```

That needs the `bash-completion` package of your system. Without it, put
`eval "$(openprovider --completion bash)"` in `~/.bashrc`. There are also scripts for `zsh` and
`fish`.

It also completes your own domains, zones, contact handles and nameserver groups, once you have
listed them with `domains`, `zones`, `contacts` and `nsgroups`. Completing never contacts
Openprovider: it uses what those commands left in `~/.cache/openprovider`, readable by you alone.
Run them again to add new ones.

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
do `OPENPROVIDER_IP` and `OPENPROVIDER_API`. See
[credentials.example](../credentials.example) for every setting.

Settings are used in this order:

1. what you type when the tool asks (`login --new`)
2. environment variables
3. `~/.config/openprovider/credentials`
4. defaults: the live API, from any IP address

The file is written with mode 600. When others can read a password in it, you get a warning.

## Find a short domain

```sh
openprovider search s2s                          # two-letter extensions, cheapest renewal first
openprovider search 's?s' --tld li nl            # ? is a letter, # a digit, * either
openprovider search s2s go2 --max-renew 10 --max-first-year 10
openprovider search s2s --max-tld-length 3       # also .com, .net, .org, ...
openprovider search s2s --json
openprovider search s2s --limit 20               # the 20 with the cheapest renewal
openprovider search 's?s' --tld li --names       # only the free names, one per line
openprovider check - --names < ideas.txt         # which of these are free
```

Results are sorted on the **renewal** price, so a 0.99 first year that renews at 30 is not on
top. After the table you see which extensions have the cheapest renewal. There is no price limit unless you give one: `--max-renew 15` skips extensions that cost
more, before availability is checked, and tells which of those in `--tld` it skipped. Free
premium names are left out with a warning unless you pass `--premium`; their renewal price is
shown as unknown, `openprovider price` looks it up. To register one, agree to its price
with `openprovider register ... --accept-premium 250`. Without the exact price nothing is sent,
also not with `-y`; the same goes for `transfer`, `trade`, `renew` and `restore`.
`openprovider api` and `raw` send what you give them, without this check.

To register what you find, add `--register` and an owner. It shows the prices and asks which
names you want, then checks each name and asks again before it pays, unless you pass `-y`:

```sh
openprovider search s2s --register --owner XX123456-NL --privacy
```

`openprovider register` shows the live renewal price of that exact name before asking.
With `--max-renew` it refuses when renewal costs more.

Prices are in your account's currency, exclude VAT, and are the ones for
accounts **with an Openprovider membership**. Without one you pay more:
`openprovider tld li` shows both, as `reseller_price` (member) and `create_price`.

To be quick, `search` first looks in Openprovider's
[public price sheet](https://docs.google.com/spreadsheets/d/1Kb33fSbkeQUfBynC5ofRXGMCxtq9ylAJ4GggW2RPHAk)
which extensions can meet your limits, and fetches only the prices of those. That sheet is a day
old at most and is never used for a price you see. The names you look for are not sent to Google.
Without the sheet, `search` fetches the price list of all extensions, which takes 20 to 35
seconds and is then cached for an hour; `--refresh` skips that cache. Availability and
first-year prices are always live.

To see what every extension costs, without searching for a name:

```sh
openprovider prices --limit 20                   # cheapest renewal first, always live
openprovider prices --sort tld                   # or --sort first-year
openprovider prices --max-tld-length 2 --max-renew 10 --json
```

## All commands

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
the same keys.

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

## Recipes

Check many names from a file, one per line:

```sh
openprovider check - < names.txt
openprovider search - --tld com --max-checks 16000 < words.txt > free.txt
```

See what a DNS change would do. `remove` and `add` are the difference:

```sh
openprovider dns-set example.com A www 192.0.2.1 --dry-run
```

Move a domain with DNSSEC to nameservers elsewhere:

```sh
openprovider set example.com is_dnssec_enabled=false
# wait until resolvers have forgotten the old keys, then:
openprovider ns example.com ns1.example.net ns2.example.net
```

Or keep DNSSEC on, with the keys of the new nameservers in the same change:

```sh
openprovider set example.com \
    'name_servers=[{"name": "ns1.example.net"}, {"name": "ns2.example.net"}]' \
    'dnssec_keys=[{"flags": 257, "protocol": 3, "alg": 13, "pub_key": "..."}]'
```

Pick what you need with `jq`:

```sh
openprovider check - --json < names.txt | jq -r '.[] | select(.status == "free") | .domain'
openprovider dns example.com --json | jq -r '.[] | select(.type == "MX") | .value'
openprovider domains --json | jq -r '.[] | select(.autorenew != "on") | .domain | "\(.name).\(.extension)"'
```

## Output

Lists are tables. Commands that show one thing print a `name: value` line for each field
that has a value, with a dot for nested ones. `openprovider api` and `openprovider raw`
always print JSON.

```console
$ openprovider contact XX123456-NL | grep '^address'
address.street: Dam
address.city: Amsterdam
```

You can type names with other letters, such as `café.nl`. The API and the tool use their `xn--`
form; lists also show the readable one, at the end of the line. Whether an extension accepts a
letter is up to its registry: you get its answer.

## In scripts

Results go to standard output, as a table or with `--json` as JSON. Everything else goes to
standard error: questions, warnings, errors and progress. Progress is only shown in a terminal,
and results never have colors. `check`, `price` and `search` read names from standard input
when you pass `-`.

A password or auth code in the arguments stays in your shell history, so those are refused.
Pass `-` and send them on standard input; in a terminal `--auth-code -` asks for the code.

```sh
openprovider transfer example.nl --owner XX123456-NL --auth-code - < code.txt
openprovider api domains.update_domain - < fields.json
```

Some registries are slow or do not answer. `search` then shows what it did find and names
the rest on standard error; `check` gives those the status `unknown`, and
with `--json` a `problem`: `calls_limit`, `registry_busy` or `no_answer`. You decide how long to
wait for each name: `--timeout 15` skips those without an answer after 15 seconds. The
default is 60. Quite a few registries need 10 to 13 seconds, so a lower limit misses some.
Names of one extension are checked 15 per request, with at most 24 requests at a
time. When a group gets no answer, its names are asked again one by one, with the same limit,
unless Openprovider says that its limit on calls was reached.

Openprovider limits how many names you can check. For `.uk`, `.co.uk`, `.eu`, `.it`, `.fr`, `.ch`
and some others that is about 60 a minute. What comes after that is not checked: `search` tells
how many names, so "0 free" with that warning does not mean that all are taken.

In a terminal, `search` counts the checks and shows each free name as soon as it is found.

Without a terminal nothing is asked: a change needs `-y`, and a missing password is an error.

| Exit status | Meaning |
|---|---|
| 0 | done; also when a name you check is taken |
| 1 | refused or failed, by a check, by Openprovider or by the network; the reason is on standard error |
| 2 | wrong arguments |
| 130 | stopped with Ctrl-C |
| 141 | the reader of the output stopped, as in `openprovider domains \| head` |

When the message says that a change *may have been made*, no usable answer came back. Look
before you try again: the tool never repeats such a change by itself.
