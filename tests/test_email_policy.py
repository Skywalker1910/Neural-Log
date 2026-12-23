"""Only mainstream providers and institutional addresses can join (email_policy.py).

Checked as a unit and through each place an address comes in: asking for
access, signing up, and changing the address in Settings. Synthetic accounts
are written straight to the database and never pass through here.
"""
import pytest

import email_policy
from conftest import register

pytestmark = pytest.mark.email_policy


@pytest.mark.parametrize('address', [
    'someone@gmail.com', 'Someone@GMAIL.com', 'a.b@outlook.com', 'x@hotmail.com',
    'x@icloud.com', 'x@me.com', 'x@yahoo.co.uk', 'x@proton.me', 'x@live.in',
    'student@clemson.edu', 'student@g.clemson.edu', 'x@cs.ox.ac.uk', 'x@unimelb.edu.au',
    'x@iitb.ac.in', 'x@nasa.gov', 'x@army.mil', 'x@mea.gov.in',
])
def test_allowed(address):
    assert email_policy.is_allowed(address)


@pytest.mark.parametrize('address', [
    'x@example.com', 'x@mailinator.com', 'x@10minutemail.com', 'x@yopmail.com',
    'x@gmail.com.attacker.net', 'x@notgmail.com', 'x@gmail.co', 'x@mail.gmail.com',
    'x@edu.example.com', 'x@example.education', 'x@company.io', 'x@example.invalid',
    'x@ac.uk.example.com',
])
def test_refused(address):
    assert not email_policy.is_allowed(address)


def test_extra_domains_can_be_added_by_configuration(monkeypatch):
    monkeypatch.setenv('NEURAL_LOG_EMAIL_ALLOWED_DOMAINS', 'Example.org, @friends.co')
    assert email_policy.is_allowed('x@example.org')
    assert email_policy.is_allowed('x@mail.example.org')
    assert email_policy.is_allowed('x@friends.co')
    assert not email_policy.is_allowed('x@notexample.org')


# --- through the real endpoints ---------------------------------------------------

def test_asking_for_access_needs_an_allowed_address(client, monkeypatch):
    monkeypatch.setenv('REGISTRATION_MODE', 'invite')
    refused = client.post('/api/account-requests',
                          json={'name': 'Dana', 'email': 'dana@mailinator.com', 'note': ''})
    assert refused.status_code == 400
    assert 'mainstream provider' in refused.get_json()['message']

    accepted = client.post('/api/account-requests',
                           json={'name': 'Dana', 'email': 'dana@gmail.com', 'note': ''})
    assert accepted.status_code == 202, accepted.get_json()


def test_signing_up_needs_an_allowed_address(client):
    refused = register(client, email='alice@example.com')
    assert refused.status_code == 400
    assert 'mainstream provider' in refused.get_json()['message']

    assert register(client, email='alice@gmail.com').status_code in (200, 201)


def test_changing_the_address_needs_an_allowed_one(client):
    register(client, email='alice@gmail.com')
    refused = client.post('/api/account/email',
                          json={'email': 'alice@yopmail.com', 'password': 'password123'})
    assert refused.status_code == 400
    assert 'mainstream provider' in refused.get_json()['message']

    moved = client.post('/api/account/email',
                        json={'email': 'alice@student.example.edu', 'password': 'password123'})
    assert moved.status_code == 200, moved.get_json()


def test_an_existing_address_outside_the_list_keeps_working(client, app_module):
    """The rule applies when an address is entered, not to accounts already made."""
    register(client, email='alice@gmail.com')
    conn = app_module.get_db_connection()
    conn.execute("UPDATE users SET email = 'alice@company.io'")
    conn.commit()
    conn.close()
    client.post('/logout')
    signed_in = client.post('/login', json={'username': 'alice', 'password': 'password123'})
    assert signed_in.status_code == 200
