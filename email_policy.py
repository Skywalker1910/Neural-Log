"""Which email addresses can be used to join or to receive account mail.

## Why

An address is how an account is recovered, and where invitations, sign-in
links and the weekly letter go. Throwaway and look-alike domains make all of
that unreliable, and they are how a stranger signs up a hundred times. So a
person asking for access, signing up, or changing their address must use
either a mainstream mail provider or an institutional address: a school or
government domain, whose owner vouches for the mailbox.

The confirmation link (account_email.py) is still what proves the mailbox is
theirs. This only decides which domains are worth sending that link to.

## What is allowed

1. A domain in PROVIDERS, matched exactly. "gmail.com" passes and
   "gmail.com.example.net" does not; providers' own subdomains are not used
   for personal mail, so there is nothing to gain from matching them.
2. A domain ending in an institutional suffix: .edu, .gov, .mil, or a
   country's academic or government zone such as .ac.uk, .edu.au, .gov.in.
   Subdomains are fine ("cs.example.edu"): the suffix is what is vouched for.
3. Anything in NEURAL_LOG_EMAIL_ALLOWED_DOMAINS (comma-separated), with its
   subdomains - for a friend whose employer runs its own mail.

## What it does not touch

Addresses already on accounts keep working; the rule applies when an address
is entered. Synthetic accounts (scripts/synthetic_accounts.py) are written
straight to the database with @example.invalid addresses, never pass through
here, and cannot receive mail or confirm an MCP connection. Admin addresses
are the admin's own business and are not checked.
"""
import os
import re

PROVIDERS = frozenset({
    # Google
    'gmail.com', 'googlemail.com',
    # Microsoft
    'outlook.com', 'hotmail.com', 'live.com', 'msn.com',
    'outlook.in', 'outlook.co.uk', 'outlook.de', 'outlook.fr',
    'hotmail.co.uk', 'hotmail.ca', 'hotmail.de', 'hotmail.fr', 'hotmail.it', 'hotmail.es',
    'live.co.uk', 'live.ca', 'live.in',
    # Apple
    'icloud.com', 'me.com', 'mac.com',
    # Yahoo and AOL
    'yahoo.com', 'yahoo.co.uk', 'yahoo.co.in', 'yahoo.ca', 'yahoo.com.au',
    'ymail.com', 'rocketmail.com', 'aol.com',
    # Privacy-focused providers with paid plans and abuse teams
    'proton.me', 'protonmail.com', 'protonmail.ch', 'pm.me',
    'fastmail.com', 'tuta.com', 'tutanota.com', 'tuta.io', 'hey.com',
    # Other long-standing providers
    'zoho.com', 'zohomail.com', 'gmx.com', 'gmx.net', 'gmx.de', 'mail.com',
    'rediffmail.com',
})

# .edu .gov .mil, and a country's academic or government second level:
# .ac.uk .edu.au .ac.in .gov.in .edu.sg .ac.jp and so on.
_INSTITUTIONAL = re.compile(r'\.(edu|gov|mil)$|\.(ac|edu|gov)\.[a-z]{2}$')

PROBLEM = ('Use an address from a mainstream provider (Gmail, Outlook or Hotmail, iCloud, '
           'Yahoo, Proton and similar) or a school or government address (.edu, .gov, '
           '.ac.uk and so on).')

# Tests switch the rule off unless they are about it (tests/conftest.py).
ENFORCED = True


def _extra_domains():
    raw = os.environ.get('NEURAL_LOG_EMAIL_ALLOWED_DOMAINS', '')
    return {part.strip().lower().lstrip('@') for part in raw.split(',') if part.strip()}


def domain_of(address):
    return (address or '').strip().lower().rpartition('@')[2]


def is_allowed(address):
    """True when `address` is on a provider or institution this app accepts.

    Assumes the address already passed mailer.looks_like_email.
    """
    if not ENFORCED:
        return True
    domain = domain_of(address)
    if not domain:
        return False
    if domain in PROVIDERS or _INSTITUTIONAL.search(domain):
        return True
    return any(domain == extra or domain.endswith('.' + extra) for extra in _extra_domains())


def problem(address):
    """None when allowed, else the sentence to show the person."""
    return None if is_allowed(address) else PROBLEM
