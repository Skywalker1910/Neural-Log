"""The public privacy policy at /privacy (privacy_page.py, templates/privacy.html)."""
import re

from conftest import register


def test_served_without_signing_in(client):
    response = client.get('/privacy')
    assert response.status_code == 200
    assert response.mimetype == 'text/html'
    html = response.get_data(as_text=True)
    assert 'Privacy policy' in html
    assert 'Effective 2026-12-21' in html


def test_served_to_a_signed_in_person_too(client):
    register(client)
    assert client.get('/privacy').status_code == 200


def test_states_the_promise_and_names_every_processor(client):
    html = client.get('/privacy').get_data(as_text=True)
    assert 'does not sell, rent or share your data' in html
    for processor in ('Amazon Web Services', 'Lightsail', 'S3', 'Amazon SES', 'OpenAI',
                      'push service', 'Claude', 'ChatGPT'):
        assert processor in html, processor
    assert 'store=false' in html
    assert '30 days' in html
    assert 'under 13' in html
    assert 'csrf_token' in html


def test_contact_falls_back_to_the_inviter(client, monkeypatch):
    monkeypatch.delenv('NEURAL_LOG_CONTACT_EMAIL', raising=False)
    html = client.get('/privacy').get_data(as_text=True)
    assert 'the person who invited you to Neural Log' in html
    assert 'mailto:' not in html


def test_contact_uses_the_configured_address(client, monkeypatch):
    monkeypatch.setenv('NEURAL_LOG_CONTACT_EMAIL', 'privacy@example.test')
    html = client.get('/privacy').get_data(as_text=True)
    assert 'href="mailto:privacy@example.test"' in html
    assert 'the person who invited you' not in html


def test_contact_address_is_escaped(client, monkeypatch):
    monkeypatch.setenv('NEURAL_LOG_CONTACT_EMAIL', '"><script>alert(1)</script>')
    html = client.get('/privacy').get_data(as_text=True)
    assert '<script>alert(1)</script>' not in html


def test_no_email_address_is_hard_coded():
    from pathlib import Path
    template = (Path(__file__).resolve().parent.parent / 'templates' / 'privacy.html').read_text(encoding='utf-8')
    assert not re.search(r'[\w.+-]+@[\w-]+\.[\w.]+', template)


def test_page_loads_no_scripts(client):
    html = client.get('/privacy').get_data(as_text=True)
    assert '<script' not in html


def test_explains_the_email_and_the_choices(client, monkeypatch):
    monkeypatch.setenv('NEURAL_LOG_EMAIL_DOMAIN', 'mail.example.test')
    html = client.get('/privacy').get_data(as_text=True)
    assert 'id="email"' in html
    for sender in ('hello', 'security', 'update', 'letter', 'news'):
        assert f'{sender}@mail.example.test' in html, sender
    assert 'never shared' in html
    for choice in ('Off', 'Link only', 'Full letter'):
        assert choice in html
    assert 'Account and security email always comes' in html
