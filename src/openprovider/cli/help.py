"""The help texts: a working example for each command, and the format of each argument."""

from typing import Final

FIRST_USE: Final = """\
First use:
  openprovider login --new     store your username and log in
  openprovider login --help    password managers, environment variables, API access"""

LOGIN: Final = """\
Log in with your Openprovider username and password. The API has no separate key: logging
in gives a token, which is kept in ~/.cache/openprovider and renewed when needed.

First enable API access in the Openprovider control panel, and allow your IP address there.
Then run openprovider login --new. It stores your username in
~/.config/openprovider/credentials, and your password only if you say so. Without a stored
password you are asked for it when a new login is needed.

Settings, in that file or as environment variables, which take precedence:
  OPENPROVIDER_USERNAME          your username
  OPENPROVIDER_PASSWORD          your password, or instead of it:
  OPENPROVIDER_PASSWORD_COMMAND  a command that prints it, such as pass show openprovider
  OPENPROVIDER_IP                IP address to log in from; normally not needed"""

EXAMPLES: Final = {
    "search": "openprovider search 's?s' go2 --max-renew 10",
    "check": "openprovider check example.nl example.eu",
    "price": "openprovider price li example.li",
    "prices": "openprovider prices --sort renewal --limit 20",
    "tld": "openprovider tld li",
    "requirements": "openprovider requirements ca",
    "register": "openprovider register example.li --owner XX123456-NL --max-renew 10 --dry-run",
    "transfer": "openprovider transfer example.nl --owner XX123456-NL --dry-run",
    "transfer-approve": "openprovider transfer-approve example.nl",
    "transfer-email": "openprovider transfer-email example.com",
    "trade": "openprovider trade example.be --owner XX654321-NL --dry-run",
    "domains": "openprovider domains 'top*' --json",
    "domain": "openprovider domain example.com",
    "ns": "openprovider ns example.com ns1.example.net ns2.example.net",
    "set": "openprovider set example.com owner_handle=XX123456-NL is_locked=true",
    "autorenew": "openprovider autorenew example.com off",
    "privacy": "openprovider privacy example.com on",
    "lock": "openprovider lock example.com on",
    "renew": "openprovider renew example.com --period 2 --dry-run",
    "delete": "openprovider delete example.com --dry-run",
    "restore": "openprovider restore example.com --dry-run",
    "retry": "openprovider retry example.com",
    "authcode": "openprovider authcode example.com",
    "zones": "openprovider zones",
    "dns": "openprovider dns example.com --type MX",
    "dns-add": "openprovider dns-add example.com MX @ mx.example.net --prio 10",
    "dns-rm": "openprovider dns-rm example.com TXT _old --all",
    "dns-set": "openprovider dns-set example.com A www 192.0.2.1 192.0.2.2",
    "zone-create": "openprovider zone-create example.com",
    "zone-rm": "openprovider zone-rm example.com --dry-run",
    "nsgroups": "openprovider nsgroups",
    "nsgroup-add": "openprovider nsgroup-add mine ns1.example.net ns2.example.net",
    "nsgroup-set": "openprovider nsgroup-set mine ns1.example.net ns3.example.net",
    "nsgroup-rm": "openprovider nsgroup-rm mine",
    "contacts": "openprovider contacts",
    "contact": "openprovider contact XX123456-NL",
    "contact-add": (
        'openprovider contact-add --first-name Ann --last-name Lee --company "Example BV" '
        '--email ann@example.com --phone "+31 20 1234567" --street Dam --number 1 '
        "--zipcode 1012JS --city Amsterdam --country NL"
    ),
    "contact-set": "openprovider contact-set XX123456-NL --email new@example.com",
    "contact-rm": "openprovider contact-rm XX123456-NL",
    "verifications": "openprovider verifications",
    "verify-email": "openprovider verify-email ann@example.com",
    "contracts": "openprovider contracts",
    "reseller": "openprovider reseller",
    "login": "openprovider login --new",
    "api": "openprovider api customers.create_customer --template > owner.json",
    "raw": "openprovider raw GET domains -p limit=5",
}

# Shown above the options of commands that you cannot simply take back.
WARNINGS: Final = {
    "register": "This costs money and cannot be undone.",
    "transfer": "This costs money.",
    "transfer-approve": "The domain leaves this account. This cannot be undone.",
    "trade": "This can cost money.",
    "renew": "This costs money and cannot be undone.",
    "restore": "This costs money, often far more than a renewal.",
    "retry": "This can cost money.",
    "delete": "You can restore it for a while, for a price; with --skip-quarantine never.",
    "ns": "Wrong nameservers make the domain unreachable.",
    "nsgroup-set": "This changes every domain that uses the group.",
    "zone-rm": "This cannot be undone.",
    "api": "Operations that change something can cost money, and are sent without price check.",
    "raw": "Requests that change something can cost money, and are sent without price check.",
}

# By argument name, for arguments that mean the same in every command.
ARGUMENTS: Final = {
    "domain": "full domain name, as in example.com",
    "zone": "domain name of the zone, as in example.com",
    "tld": "extension, as in nl or co.uk",
    "handle": "contact handle, as in XX123456-NL; openprovider contacts lists them",
    "operation": "what you want to do with the domain (default: %(default)s)",
    "autorenew": "renew automatically; default follows the account",
    "nameservers": "host names, as in ns1.example.net",
    "fields": "field of UpdateDomain; true, numbers and JSON are recognized",
    "reset": "replace the code by a new one",
    "type": "record type, as in A, AAAA, CNAME, MX or TXT",
    "ttl": "seconds that others may remember the record (default: %(default)s)",
    "prio": "priority, for MX and SRV; the lowest number goes first",
    "template": "name of a DNS template in your account to copy the records from",
    "first_name": "first name of the contact person",
    "last_name": "last name of the contact person",
    "company": "company name; leave out for a private person",
    "email": "email address, as in ann@example.com",
    "street": "street name without the number",
    "zipcode": "postal code, as in 1012JS",
    "city": "city",
    "state": "state or province, where addresses have one",
    "comments": "note that only you see",
    "method": "GET, POST, PUT or DELETE",
    "path": "path after /v1/, as in domains/123",
}
