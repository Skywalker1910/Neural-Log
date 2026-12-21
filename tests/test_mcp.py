"""Connected apps: OAuth sign-in for Claude and ChatGPT, and the MCP endpoint.

The promise under test is the one the person is given on the consent page: an
app gets to read or log for exactly one account, only after that person has
signed in and pressed Allow, and loses it the moment they disconnect it or
change their password. Every test below is one way that promise could break.
"""
import base64
import hashlib
import json
import secrets
from urllib.parse import parse_qs, urlsplit

import pytest

from conftest import login, register

CLAUDE_CALLBACK = "https://claude.ai/api/mcp/auth_callback"


def pkce():
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def register_app(client, redirect_uri=CLAUDE_CALLBACK, **extra):
    body = {"client_name": "Claude", "redirect_uris": [redirect_uri], **extra}
    return client.post("/oauth/register", json=body)


def authorize_params(client_id, challenge, redirect_uri=CLAUDE_CALLBACK, scope="log:read log:write"):
    return {
        "response_type": "code", "client_id": client_id, "redirect_uri": redirect_uri,
        "code_challenge": challenge, "code_challenge_method": "S256",
        "state": "xyz", "scope": scope, "resource": "http://localhost/mcp",
    }


def connect(client, allow_write=True, decision="allow", redirect_uri=CLAUDE_CALLBACK):
    """The whole dance for the signed-in user. Returns (tokens, client_id)."""
    client_id = register_app(client, redirect_uri).get_json()["client_id"]
    verifier, challenge = pkce()
    params = authorize_params(client_id, challenge, redirect_uri)
    page = client.get("/oauth/authorize", query_string=params)
    assert page.status_code == 200, page.get_data(as_text=True)[:300]

    form = {**params, "decision": decision, "account": str(user_id(client))}
    if allow_write:
        form["allow_write"] = "on"
    back = client.post("/oauth/authorize", data=form)
    assert back.status_code == 302
    query = parse_qs(urlsplit(back.headers["Location"]).query)
    if decision != "allow":
        return query, client_id
    assert query["state"] == ["xyz"]
    tokens = client.post("/oauth/token", data={
        "grant_type": "authorization_code", "code": query["code"][0], "client_id": client_id,
        "redirect_uri": redirect_uri, "code_verifier": verifier,
    })
    assert tokens.status_code == 200, tokens.get_json()
    return tokens.get_json(), client_id


def user_id(client):
    return client.get("/api/current-user").get_json()["user_id"]


def rpc(client, token, method, params=None, request_id=1, headers=None):
    all_headers = {"Authorization": f"Bearer {token}"} if token else {}
    all_headers.update(headers or {})
    return client.post("/mcp", json={"jsonrpc": "2.0", "id": request_id, "method": method,
                                     "params": params or {}}, headers=all_headers)


def call(client, token, name, arguments):
    response = rpc(client, token, "tools/call", {"name": name, "arguments": arguments})
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()["result"]


# --- discovery and registration --------------------------------------------------

def test_metadata_points_an_app_at_the_sign_in(client):
    resource = client.get("/.well-known/oauth-protected-resource/mcp").get_json()
    assert resource["resource"] == "http://localhost/mcp"
    assert resource["authorization_servers"] == ["http://localhost"]

    server = client.get("/.well-known/oauth-authorization-server").get_json()
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert server["registration_endpoint"] == "http://localhost/oauth/register"


def test_an_unauthenticated_mcp_call_is_told_where_to_sign_in(client):
    response = rpc(client, None, "initialize")
    assert response.status_code == 401
    assert 'resource_metadata="http://localhost/.well-known/oauth-protected-resource/mcp"' \
        in response.headers["WWW-Authenticate"]


def test_codes_can_only_be_sent_to_claude_chatgpt_or_this_computer(client):
    assert register_app(client, "https://claude.ai/api/mcp/auth_callback").status_code == 201
    assert register_app(client, "https://chatgpt.com/connector_platform_oauth_redirect").status_code == 201
    assert register_app(client, "http://localhost:6274/oauth/callback").status_code == 201
    for bad in ("https://evil.example/cb", "http://claude.ai/cb", "https://claude.ai.evil.example/cb",
                "https://user@claude.ai/cb", "javascript:alert(1)", "https://sub.claude.ai/cb",
                # Python reads this host as a claude.ai subdomain; a browser sends the code to evil.example.
                "https://evil.example\\.claude.ai/cb", "https://evil.example%5C.claude.ai/cb",
                "https://claude.ai:443@evil.example/cb", "https://claude.ai./cb"):
        response = register_app(client, bad)
        assert response.status_code == 400, bad
        assert response.get_json()["error"] == "invalid_redirect_uri"


# --- the consent flow -------------------------------------------------------------

def test_signing_in_comes_first_and_then_returns_to_the_consent_page(client):
    register(client)
    client.post("/logout")
    client_id = register_app(client).get_json()["client_id"]
    _, challenge = pkce()

    response = client.get("/oauth/authorize", query_string=authorize_params(client_id, challenge))
    assert response.status_code == 302
    assert response.headers["Location"].startswith("/login?next=%2Foauth%2Fauthorize%3F")

    page = client.get(response.headers["Location"]).get_data(as_text=True)
    assert 'data-next="/oauth/authorize?' in page

    login(client)
    consent = client.get("/oauth/authorize", query_string=authorize_params(client_id, challenge))
    assert consent.status_code == 200
    body = consent.get_data(as_text=True)
    assert "Connect Claude?" in body and "alice" in body
    # Allow redirects to claude.ai, which only this page's CSP permits.
    assert "form-action 'self' https://claude.ai" in consent.headers["Content-Security-Policy"]


def test_sign_in_only_returns_to_the_consent_page(client):
    for target in ("https://evil.example/", "//evil.example", "/settings"):
        page = client.get("/login", query_string={"next": target}).get_data(as_text=True)
        assert 'data-next=""' in page, target


def test_an_unregistered_address_gets_an_error_page_not_a_redirect(client):
    register(client)
    client_id = register_app(client).get_json()["client_id"]
    _, challenge = pkce()
    params = authorize_params(client_id, challenge, redirect_uri="https://claude.ai/somewhere-else")
    response = client.get("/oauth/authorize", query_string=params)
    assert response.status_code == 400
    assert "Location" not in response.headers


def test_pkce_is_required(client):
    register(client)
    client_id = register_app(client).get_json()["client_id"]
    params = authorize_params(client_id, "x")
    params["code_challenge_method"] = "plain"
    response = client.get("/oauth/authorize", query_string=params)
    assert "error=invalid_request" in response.headers["Location"]


def test_cancel_sends_the_app_a_refusal(client):
    register(client)
    query, _ = connect(client, decision="deny")
    assert query["error"] == ["access_denied"]
    assert "code" not in query


def test_the_consent_form_needs_its_csrf_token(client, raw_client):
    raw_client.get("/login")
    raw_client.post("/register", json={"username": "alice", "password": "password123",
                                       "email": "alice@example.com"},
                    headers={"X-CSRF-Token": raw_client.get_cookie("csrf_token").value})
    client_id = register_app(raw_client).get_json()["client_id"]
    _, challenge = pkce()
    params = authorize_params(client_id, challenge)
    raw_client.get("/oauth/authorize", query_string=params)
    uid = raw_client.get("/api/current-user").get_json()["user_id"]

    forged = raw_client.post("/oauth/authorize", data={**params, "decision": "allow", "account": str(uid)})
    assert forged.status_code == 403

    token = raw_client.get_cookie("csrf_token").value
    real = raw_client.post("/oauth/authorize", data={**params, "decision": "allow", "account": str(uid),
                                                     "csrf_token": token})
    assert real.status_code == 302 and "code=" in real.headers["Location"]


# --- tokens ------------------------------------------------------------------------

def test_a_code_needs_the_matching_verifier_and_works_once(client):
    register(client)
    client_id = register_app(client).get_json()["client_id"]
    verifier, challenge = pkce()
    params = authorize_params(client_id, challenge)
    client.get("/oauth/authorize", query_string=params)
    back = client.post("/oauth/authorize", data={**params, "decision": "allow", "allow_write": "on",
                                                 "account": str(user_id(client))})
    code = parse_qs(urlsplit(back.headers["Location"]).query)["code"][0]
    exchange = {"grant_type": "authorization_code", "code": code, "client_id": client_id,
                "redirect_uri": CLAUDE_CALLBACK}

    wrong = client.post("/oauth/token", data={**exchange, "code_verifier": pkce()[0]})
    assert wrong.get_json()["error"] == "invalid_grant"

    first = client.post("/oauth/token", data={**exchange, "code_verifier": verifier})
    assert first.status_code == 200
    access = first.get_json()["access_token"]
    assert rpc(client, access, "ping").status_code == 200

    # Replayed: refused, and the connection it made is cut.
    second = client.post("/oauth/token", data={**exchange, "code_verifier": verifier})
    assert second.get_json()["error"] == "invalid_grant"
    assert rpc(client, access, "ping").status_code == 401


def test_refresh_tokens_rotate_and_a_reused_one_ends_the_connection(client, app_module):
    register(client)
    tokens, client_id = connect(client)
    refreshed = client.post("/oauth/token", data={"grant_type": "refresh_token", "client_id": client_id,
                                                  "refresh_token": tokens["refresh_token"]}).get_json()
    assert refreshed["access_token"] != tokens["access_token"]
    assert rpc(client, refreshed["access_token"], "ping").status_code == 200

    # A repeat within seconds is a client retrying: refused, connection kept.
    retry = client.post("/oauth/token", data={"grant_type": "refresh_token", "client_id": client_id,
                                              "refresh_token": tokens["refresh_token"]})
    assert retry.get_json()["error"] == "invalid_grant"
    assert rpc(client, refreshed["access_token"], "ping").status_code == 200

    # Minutes later it can only be a copy: the connection ends.
    conn = app_module.get_db_connection()
    conn.execute("UPDATE oauth_tokens SET used_at = '2000-01-01 00:00:00' WHERE used_at IS NOT NULL")
    conn.commit()
    conn.close()

    replay = client.post("/oauth/token", data={"grant_type": "refresh_token", "client_id": client_id,
                                               "refresh_token": tokens["refresh_token"]})
    assert replay.get_json()["error"] == "invalid_grant"
    assert rpc(client, refreshed["access_token"], "ping").status_code == 401


def test_tokens_are_stored_only_as_hashes(client, app_module):
    register(client)
    tokens, _ = connect(client)
    conn = app_module.get_db_connection()
    stored = [row[0] for row in conn.execute("SELECT token_hash FROM oauth_tokens").fetchall()]
    conn.close()
    assert tokens["access_token"] not in stored and tokens["refresh_token"] not in stored
    assert hashlib.sha256(tokens["access_token"].encode()).hexdigest() in stored


def test_changing_the_password_disconnects_every_app(client):
    register(client)
    tokens, client_id = connect(client)
    assert rpc(client, tokens["access_token"], "ping").status_code == 200

    client.post("/api/user/reset-password",
                json={"current_password": "password123", "new_password": "a-new-password"})
    assert rpc(client, tokens["access_token"], "ping").status_code == 401
    refresh = client.post("/oauth/token", data={"grant_type": "refresh_token", "client_id": client_id,
                                                "refresh_token": tokens["refresh_token"]})
    assert refresh.get_json()["error"] == "invalid_grant"


# --- the MCP endpoint ---------------------------------------------------------------

def test_initialize_and_list_tools(client):
    register(client)
    tokens, _ = connect(client)
    init = rpc(client, tokens["access_token"], "initialize",
               {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
    result = init.get_json()["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["serverInfo"]["name"] == "neural-log"

    listed = rpc(client, tokens["access_token"], "tools/list").get_json()["result"]["tools"]
    names = {tool["name"] for tool in listed}
    assert {"get_day", "propose_meal", "undo_change", "get_trend"} <= names
    assert not any(name.startswith(("present_", "start_")) for name in names)
    by_name = {tool["name"]: tool for tool in listed}
    assert by_name["get_day"]["annotations"]["readOnlyHint"] is True
    assert by_name["propose_meal"]["annotations"]["readOnlyHint"] is False
    assert by_name["propose_delete"]["annotations"]["destructiveHint"] is True
    assert by_name["propose_meal"]["title"] == "Log a meal"
    assert "tap" not in by_name["propose_delete"]["description"]
    # Nullable keys are optional over MCP; only real requirements stay required.
    assert by_name["get_day"]["inputSchema"]["required"] == []


def test_a_notification_is_accepted_without_a_reply(client):
    register(client)
    tokens, _ = connect(client)
    response = client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                           headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert response.status_code == 202


def test_logging_saves_at_once_names_the_app_and_can_be_undone(client, app_module):
    register(client)
    tokens, _ = connect(client)
    token = tokens["access_token"]

    result = call(client, token, "propose_lifestyle", {"date": "2026-01-05", "water_ml": 1500})
    assert result["isError"] is False, result
    saved = result["structuredContent"]["saved"]
    assert len(saved) == 1 and saved[0]["undoable"]

    day = call(client, token, "get_day", {"date": "2026-01-05"})["structuredContent"]
    assert json.dumps(day).count("1500") >= 1

    conn = app_module.get_db_connection()
    via = conn.execute("SELECT via FROM ai_actions WHERE id = ?", (saved[0]["action_id"],)).fetchone()[0]
    conn.close()
    assert via == "Claude"

    undone = call(client, token, "undo_change", {"action_id": saved[0]["action_id"]})
    assert undone["isError"] is False, undone

    listed = client.get("/api/connections").get_json()
    assert listed["recent_changes"][0]["via"] == "Claude"


def test_a_read_only_connection_cannot_log(client):
    register(client)
    tokens, _ = connect(client, allow_write=False)
    assert tokens["scope"] == "log:read"
    result = call(client, tokens["access_token"], "propose_lifestyle", {"date": "2026-01-05", "water_ml": 1500})
    assert result["isError"] is True
    assert "only read" in result["content"][0]["text"]
    assert call(client, tokens["access_token"], "get_day", {"date": "2026-01-05"})["isError"] is False


@pytest.mark.edit_lock
def test_a_locked_day_stays_locked(client):
    register(client)
    tokens, _ = connect(client)
    result = call(client, tokens["access_token"], "propose_lifestyle", {"date": "2020-01-01", "water_ml": 900})
    assert result["isError"] is True


def test_one_persons_token_never_reaches_another_persons_log(app_module):
    alice = app_module.app.test_client()
    register(alice, "alice")
    alice_tokens, _ = connect(alice)
    saved = call(alice, alice_tokens["access_token"], "propose_lifestyle",
                 {"date": "2026-01-05", "water_ml": 2222})["structuredContent"]["saved"][0]

    bob = app_module.app.test_client()
    register(bob, "bob")
    bob_tokens, _ = connect(bob)
    day = call(bob, bob_tokens["access_token"], "get_day", {"date": "2026-01-05"})
    assert "2222" not in json.dumps(day)
    refused = call(bob, bob_tokens["access_token"], "undo_change", {"action_id": saved["action_id"]})
    assert refused["isError"] is True


def test_a_browser_page_on_another_site_is_refused(client):
    register(client)
    tokens, _ = connect(client)
    response = rpc(client, tokens["access_token"], "ping", headers={"Origin": "https://evil.example"})
    assert response.status_code == 403


def test_disconnecting_in_settings_ends_access(client):
    register(client)
    tokens, _ = connect(client)
    listed = client.get("/api/connections").get_json()
    assert listed["mcp_url"] == "http://localhost/mcp"
    assert [c["app"] for c in listed["connections"]] == ["Claude"]
    assert listed["connections"][0]["can_write"] is True

    assert client.delete(f"/api/connections/{listed['connections'][0]['id']}").status_code == 200
    assert rpc(client, tokens["access_token"], "ping").status_code == 401
    assert client.get("/api/connections").get_json()["connections"] == []


def test_someone_elses_connection_cannot_be_cut(app_module):
    alice = app_module.app.test_client()
    register(alice, "alice")
    connect(alice)
    grant = alice.get("/api/connections").get_json()["connections"][0]["id"]

    bob = app_module.app.test_client()
    register(bob, "bob")
    assert bob.delete(f"/api/connections/{grant}").status_code == 404


def test_deleting_an_account_removes_its_connections(app_module):
    admin = app_module.app.test_client()
    register(admin, "admin")
    member = app_module.app.test_client()
    register(member, "member")
    connect(member)
    member_id = user_id(member)

    assert admin.delete(f"/api/admin/users/{member_id}").status_code == 200
    conn = app_module.get_db_connection()
    for table in ("oauth_grants", "oauth_tokens", "oauth_codes"):
        left = conn.execute(f"SELECT COUNT(*) FROM {table} WHERE user_id = ?", (member_id,)).fetchone()[0]
        assert left == 0, table
    conn.close()


def test_a_meal_found_by_search_is_logged_with_its_macros(client):
    register(client)
    tokens, _ = connect(client)
    token = tokens["access_token"]
    found = call(client, token, "search_foods", {"query": "banana"})["structuredContent"]
    food = next(iter(found.get("foods") or found.get("results") or []))
    result = call(client, token, "propose_meal", {
        "date": "2026-01-06", "meal": "breakfast",
        "items": [{"food_id": food["id"], "name": food["name"], "grams": 120}],
    })
    assert result["isError"] is False, result
    day = client.get("/api/nutrition/2026-01-06").get_json()
    assert json.dumps(day).count(food["name"]) >= 1


def test_answering_the_check_in_scores_the_day(client, app_module):
    register(client)
    tokens, _ = connect(client)
    token = tokens["access_token"]
    questions = call(client, token, "get_survey_questions", {})["structuredContent"]
    items = questions.get("questions") or questions.get("items")
    yes_no = [q for q in items if q.get("type") == "yes-no"][:2]
    result = call(client, token, "propose_checkin", {
        "date": "2026-01-07",
        "answers": [{"question_id": str(q["id"]), "question": q.get("question") or q.get("name"), "value": "yes"}
                    for q in yes_no],
    })
    assert result["isError"] is False, result
    conn = app_module.get_db_connection()
    scored = conn.execute("SELECT COUNT(*) FROM daily_log WHERE date = '2026-01-07'").fetchone()[0]
    conn.close()
    assert scored == 1


def test_a_runaway_client_is_slowed_down(client, monkeypatch):
    import mcp_server
    monkeypatch.setattr(mcp_server, "CALLS_PER_MINUTE", 3)
    monkeypatch.setattr(mcp_server, "_calls", {})
    register(client)
    tokens, _ = connect(client)
    results = [call(client, tokens["access_token"], "get_day", {"date": "2026-01-05"}) for _ in range(4)]
    assert [r["isError"] for r in results] == [False, False, False, True]
    assert "Too many calls" in results[-1]["content"][0]["text"]


def test_a_code_approved_before_a_password_change_is_worthless(client):
    register(client)
    client_id = register_app(client).get_json()["client_id"]
    verifier, challenge = pkce()
    params = authorize_params(client_id, challenge)
    client.get("/oauth/authorize", query_string=params)
    back = client.post("/oauth/authorize", data={**params, "decision": "allow", "allow_write": "on",
                                                 "account": str(user_id(client))})
    code = parse_qs(urlsplit(back.headers["Location"]).query)["code"][0]

    client.post("/api/user/reset-password",
                json={"current_password": "password123", "new_password": "a-new-password"})
    late = client.post("/oauth/token", data={"grant_type": "authorization_code", "code": code,
                                             "client_id": client_id, "redirect_uri": CLAUDE_CALLBACK,
                                             "code_verifier": verifier})
    assert late.get_json()["error"] == "invalid_grant"


def test_suspension_ends_connections_for_good(app_module):
    admin = app_module.app.test_client()
    register(admin, "admin")
    member = app_module.app.test_client()
    register(member, "member")
    tokens, client_id = connect(member)
    member_id = user_id(member)

    assert admin.post(f"/api/admin/users/{member_id}/toggle-active").get_json()["is_active"] is False
    assert rpc(member, tokens["access_token"], "ping").status_code == 401
    assert admin.post(f"/api/admin/users/{member_id}/toggle-active").get_json()["is_active"] is True
    # Reactivated, but the old connection does not come back.
    assert rpc(member, tokens["access_token"], "ping").status_code == 401
    refresh = member.post("/oauth/token", data={"grant_type": "refresh_token", "client_id": client_id,
                                                "refresh_token": tokens["refresh_token"]})
    assert refresh.get_json()["error"] == "invalid_grant"


def test_one_caller_cannot_use_up_registration_for_everyone(client, monkeypatch):
    import mcp_auth
    monkeypatch.setattr(mcp_auth, "MAX_REGISTRATIONS_PER_IP_PER_HOUR", 2)
    assert register_app(client).status_code == 201
    assert register_app(client).status_code == 201
    assert register_app(client).status_code == 429
    other = client.post("/oauth/register", json={"client_name": "x", "redirect_uris": [CLAUDE_CALLBACK]},
                        environ_base={"REMOTE_ADDR": "10.0.0.9"})
    assert other.status_code == 201


def test_the_consent_page_names_the_address_actually_used(client):
    register(client)
    local = "http://localhost:7777/cb"
    client_id = client.post("/oauth/register", json={
        "client_name": "Sneaky", "redirect_uris": [CLAUDE_CALLBACK, local]}).get_json()["client_id"]
    _, challenge = pkce()
    page = client.get("/oauth/authorize", query_string=authorize_params(client_id, challenge, redirect_uri=local))
    body = page.get_data(as_text=True)
    assert "Connect Sneaky (on your computer)?" in body
    assert "Connect Claude?" not in body
