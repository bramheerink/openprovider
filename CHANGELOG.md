# Changelog

While the version starts with 0, a new minor version can break code and scripts. What breaks is
listed first.

## 0.11.0

- `search` has the prices in 6 to 10 seconds instead of 20 to 35. It looks in Openprovider's public
  price sheet which extensions can meet your limits, and fetches only the prices of those.
- **Fixed:** hundreds of extensions in `--tld` gave the error `414 Request-URI Too Large`.

## 0.10.2

- **Fixed:** the renewal price of `.as`, `.pa`, `.com.pa`, `.com.bd`, `.com.bs`, `.com.cw`,
  `.net.bs` and `.org.bs` was half of the real one. They are registered for two years, but their
  listed renewal price is for one.

## 0.10.1

- **Fixed:** `search` said that it was getting the prices, also when it was not. It now says so
  only when it fetches the whole price list, which is the slow part.

## 0.10.0

- `search` ends with the extensions that have the cheapest renewal, as the top of a long table
  has scrolled away.
- `openprovider prices` is the live price list of all extensions, sorted on renewal, first year or
  name.
- Prices in a search are an hour old at most, instead of a day, and live for extensions in
  `--tld`.
- `search --limit 20` shows only the 20 names with the cheapest renewal.

## 0.9.1

- **Fixed:** on a terminal, `search` showed every free name twice. While it searches there is now
  one line that counts, and then only the result. With `--json` or `--names` there is only the
  result, and warnings on stderr.

## 0.9.0

- **Breaking:** `search` has no price limit unless you give one. It used to skip extensions that
  renew above 15 a year, also those in `--tld`, and then said `0 free` without checking a name.
  Pass `--max-renew 15` to get that back.
- `search` tells which extensions in `--tld` and which free names your price limit leaves out,
  and which free names it leaves out because they are premium.
- `search --register` shows the price in the question.
- `search --names` and `check --names` print only the free names, one per line.

## 0.8.0

- The library and the tool use `/v1`, as Openprovider switches off `/v1beta` on 30 June 2027.
  You log in once more, and the price list is fetched again. Did you set `OPENPROVIDER_API` or
  `api_url` to `/v1beta` yourself? Then change that too.
- The Tab key completes commands, options and values, also your own domains and contacts, and
  explains what fits. See the command line guide.

## 0.7.1

- **Fixed:** names that Openprovider did not check, because of its limit on calls or a busy
  registry, were shown as taken. They are now `unknown`, and `search` warns how many there are.
  `Availability.problem`, and `problem` in the JSON of `check`, tell why.

## 0.7.0

- **Breaking:** `dns.list_zones`, `dns.list_groups` and `customers.list_domain_email_verifications`
  return `Zone`, `NameserverGroup` and `EmailVerification` instead of dictionaries. The
  dictionary is in `raw`. The output of the command line tool stays the same.
- `Domain.nameservers_in_full` gives the nameservers with their addresses, and
  `domains.nameserver_difference` and `preflight.leaves_zone_unused` tell what a change does.
- Lists show how people write an `xn--` name, at the end of the line: `(café.nl)`. In Python,
  `domains.to_unicode` does that. JSON is unchanged.
- Output that is not UTF-8 no longer stops the tool at a letter it cannot have: `é` is then
  written as `\u00e9`.

## 0.6.0

- **Breaking:** `ns`, `set` and `nsgroup-set`, and the functions behind them, refuse other
  nameservers while DNSSEC is on. Pass `--accept-dnssec` or `accept_dnssec=True` to go on.
- **Breaking:** at least two nameservers are needed, also in a group.
- **Breaking:** a nameserver inside the domain itself needs an address:
  `ns1.example.com=192.0.2.1`.
- Changes of nameservers show which ones go and come.
- `--help` warns about commands that cost money or cannot be undone.

## 0.5.0

- **Breaking:** secrets in the arguments are refused. `--auth-code` only takes `-`; `api`, `raw`
  and `set` want them on standard input.
- `trade` refuses a premium name without its exact price.
- A list that is shorter than Openprovider reports gives a warning.
- HTTP 429 is an error, and is not answered with more requests.
- A missing quote in a DNS record is refused, and hosts in SRV records are normalized.

## 0.4.0

- `search --register` registers what it finds, after asking.
- Control characters, wrong extensions and impossible prices are refused, and terminal codes in
  answers are made visible.

## 0.3.0

- **Breaking:** premium names are refused without their exact price: `--accept-premium` or
  `accept_premium_fee`.
- `price` also takes an extension.

## 0.2.0

- `search` shows its progress, and checks 15 names per request.
- `login --help` explains how to log in.
