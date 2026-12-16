"""The tab icon and app icons are served from the build root, and nothing else is."""


def test_icons_are_served_without_signing_in(client, app_module, tmp_path, monkeypatch):
    (tmp_path / 'favicon.ico').write_bytes(b'\x00\x00\x01\x00icon')
    (tmp_path / 'apple-touch-icon.png').write_bytes(b'\x89PNG\r\n\x1a\nicon')
    monkeypatch.setattr(app_module, 'FRONTEND_DIST', tmp_path)

    icon = client.get('/favicon.ico')
    touch = client.get('/apple-touch-icon.png')

    assert icon.status_code == 200 and icon.data.endswith(b'icon')
    assert touch.status_code == 200 and touch.mimetype == 'image/png'
    assert 'max-age=86400' in icon.headers['Cache-Control']


def test_a_missing_icon_is_a_404_and_other_names_are_not_files(client, app_module, tmp_path, monkeypatch):
    (tmp_path / 'secret.txt').write_text('no')
    monkeypatch.setattr(app_module, 'FRONTEND_DIST', tmp_path)

    assert client.get('/logo-512.png').status_code == 404
    assert client.get('/secret.txt').status_code != 200
