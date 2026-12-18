"""A photo of a plate, read by a fake client.

What these pin down: the model's names are matched in code (dishes, then the
inventory, then the catalogue); nutrition comes only from the matched foods;
an item that matches nothing is handed back with suggestions instead of being
swapped for something close; the result is an ordinary pending proposal that
applies and undoes like any other; the budget is checked first; and the image
is never kept.
"""
import io
import json
import os
from types import SimpleNamespace

import pytest

import assistant.agent as agent
import assistant.config as config
import assistant.meal_photo as meal_photo
import assistant.usage as usage
from conftest import login, register

JPEG = b'\xff\xd8\xff\xe0' + b'\x00' * 40 + b'PLATE-IMAGE-MARKER'


class FakeVision:
    """Answers one record_plate call with the given items."""

    def __init__(self, items, is_food=True):
        self.responses = self
        self.calls = []
        self.payload = {'is_food': is_food, 'items': items}

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(
            output=[SimpleNamespace(type='function_call', name='record_plate', call_id='c1',
                                    arguments=json.dumps(self.payload))],
            output_text='',
            usage=SimpleNamespace(input_tokens=1500, output_tokens=180,
                                  input_tokens_details=SimpleNamespace(cached_tokens=0)),
        )


PLATE = [
    {'name': 'Basmati rice, cooked', 'estimated_grams': 180, 'confidence': 'high'},
    {'name': 'Apple', 'estimated_grams': 150, 'confidence': 'medium'},
    {'name': 'Mystery chutney', 'estimated_grams': 30, 'confidence': 'low'},
]


@pytest.fixture()
def fake(monkeypatch):
    holder = {}

    def install(items, is_food=True):
        holder['client'] = FakeVision(items, is_food)
        monkeypatch.setattr(agent, 'build_client', lambda: holder['client'])
        return holder['client']
    return install


def _post(client, image=JPEG, **form):
    data = {'image': (io.BytesIO(image), 'plate.jpg'), **form}
    return client.post('/api/assistant/meal-photo', data=data, content_type='multipart/form-data')


def test_items_are_matched_in_code_and_unmatched_ones_come_back_to_pick(client, fake):
    register(client)
    vision = fake(PLATE)
    response = _post(client, meal='lunch')
    assert response.status_code == 200
    body = response.get_json()

    assert vision.calls[0]['model'] == meal_photo.OPENAI_VISION_MODEL
    assert vision.calls[0]['store'] is False
    items = {item['name']: item for item in body['items']}
    assert items['Basmati rice, cooked']['food']['name'] == 'Basmati Rice, cooked'
    assert items['Basmati rice, cooked']['food']['origin'] == 'inventory'
    assert items['Apple']['food']['origin'] == 'inventory'
    assert items['Mystery chutney']['food'] is None
    assert [item['name'] for item in body['unmatched']] == ['Mystery chutney']

    action = body['proposal']['actions'][0]
    assert action['type'] == 'meal' and action['meal'] == 'lunch'
    assert [(i['name'], i['grams']) for i in action['items']] == [
        ('Basmati Rice, cooked', 180), ('Apple', 150)]
    assert 'kcal' not in json.dumps(action), 'nutrition is never carried from the model'


def test_a_saved_dish_wins_over_the_catalogue(client, fake):
    register(client)
    rice = next(f for f in client.get('/api/foods?q=White Rice, cooked').get_json()['foods'])
    client.post('/api/dishes', json={'name': 'Jeera rice', 'servings': 2,
                                     'ingredients': [{'food_id': rice['id'], 'grams': 400}]})
    fake([{'name': 'Jeera rice', 'estimated_grams': 200, 'confidence': 'high'}])
    body = _post(client).get_json()
    assert body['items'][0]['food']['origin'] == 'dish'
    assert body['items'][0]['food']['name'] == 'Jeera rice'


def test_unmatched_items_carry_suggestions_inventory_first(client, fake):
    register(client)
    fake([{'name': 'Spiced dal', 'estimated_grams': 150, 'confidence': 'low'}])
    body = _post(client).get_json()
    unmatched = body['unmatched'][0]
    assert unmatched['suggestions'], 'something to tap instead of searching'
    assert unmatched['suggestions'][0]['origin'] == 'inventory'
    assert body['proposal']['actions'][0]['items'] == [], 'the card starts empty and fills from picks'


def test_the_photo_proposal_applies_with_edits_and_undoes(client, fake):
    register(client)
    fake(PLATE)
    body = _post(client, meal='dinner').get_json()
    proposal = body['proposal']
    edited = [dict(proposal['actions'][0])]
    # The person corrects a portion and picks a food for the unmatched item.
    pick = body['unmatched'][0]['suggestions'][0] if body['unmatched'][0]['suggestions'] else None
    chutney = pick or {'food_id': client.get('/api/foods?q=Salsa').get_json()['foods'][0]['id'], 'name': 'Salsa'}
    edited[0]['items'] = [{**edited[0]['items'][0], 'grams': 220}, edited[0]['items'][1],
                          {'food_id': chutney['food_id'], 'name': chutney['name'], 'grams': 30}]

    applied = client.post(f'/api/assistant/proposals/{proposal["id"]}/apply', json={'actions': edited})
    assert applied.status_code == 200 and applied.get_json()['success'] is True
    day = client.get(f'/api/nutrition/{body["date"]}').get_json()
    assert [e['grams'] for e in day['by_meal']['dinner']] == [220, 150, 30]

    action_id = applied.get_json()['actions'][0]['id']
    assert client.post(f'/api/assistant/actions/{action_id}/undo').status_code == 200
    assert client.get(f'/api/nutrition/{body["date"]}').get_json()['entries'] == []


def test_the_budget_is_checked_before_any_call(app_module, client, fake, monkeypatch):
    register(client)
    vision = fake(PLATE)
    conn = app_module.get_db_connection()
    monkeypatch.setattr(config, 'DAILY_BUDGET_USD', 0.001)
    usage.record(conn, 1, 'chat', 'gpt-5.6-terra', {'input_tokens': 900_000, 'output_tokens': 0})
    conn.close()

    response = _post(client)
    assert response.status_code == 422
    assert 'limit' in response.get_json()['error']
    assert vision.calls == []


def test_usage_is_recorded_as_meal_photo(app_module, client, fake):
    register(client)
    fake(PLATE)
    _post(client)
    conn = app_module.get_db_connection()
    row = conn.execute('SELECT * FROM ai_usage ORDER BY id DESC LIMIT 1').fetchone()
    conn.close()
    assert row['feature'] == 'meal_photo' and row['model'] == meal_photo.OPENAI_VISION_MODEL
    assert row['input_tokens'] == 1500 and row['estimated_cost_usd'] < 0.01


def test_the_image_is_never_stored(app_module, client, fake, tmp_path):
    register(client)
    fake(PLATE)
    before = sorted(os.listdir(tmp_path))
    assert _post(client).status_code == 200

    assert sorted(os.listdir(tmp_path)) == before, 'nothing written beside the database'
    conn = app_module.get_db_connection()
    for table in ('ai_proposals', 'ai_usage', 'ai_messages', 'ai_suggestions'):
        for row in conn.execute(f'SELECT * FROM {table}'):
            text = json.dumps([str(value) for value in tuple(row)])
            assert 'PLATE-IMAGE-MARKER' not in text and 'base64' not in text, table
    conn.close()


def test_not_food_and_bad_files_are_refused(client, fake):
    register(client)
    fake([], is_food=False)
    refused = _post(client)
    assert refused.status_code == 422 and 'No food' in refused.get_json()['error']
    assert _post(client, image=b'GIF89a' + b'\x00' * 40).status_code == 400
    assert client.post('/api/assistant/meal-photo', data={}, content_type='multipart/form-data').status_code == 400


def test_a_locked_day_is_refused(client, fake, monkeypatch):
    import locks
    register(client)
    fake(PLATE)
    monkeypatch.setattr(locks, 'editable_from', lambda today=None: '2999-01-01')
    response = _post(client, date='2026-01-01')
    assert response.status_code == 422


def test_alice_cannot_apply_or_see_mallorys_photo_result(client, fake):
    register(client, username='mallory')
    fake(PLATE)
    proposal = _post(client).get_json()['proposal']
    client.post('/logout')

    register(client, username='alice')
    assert client.post(f'/api/assistant/proposals/{proposal["id"]}/apply', json={}).status_code == 400
    assert client.post(f'/api/assistant/proposals/{proposal["id"]}/discard').status_code == 400
    assert client.get('/api/assistant/state').get_json()['pending_proposal'] is None
    client.post('/logout')

    login(client, username='mallory')
    assert client.get('/api/assistant/state').get_json()['pending_proposal']['id'] == proposal['id']


def test_matching_never_reaches_someone_elses_food(app_module, client, fake):
    register(client, username='mallory')
    client.post('/api/foods', json={'name': 'Zanzibar pilau', 'kcal_per_100g': 200})
    client.post('/logout')
    register(client, username='alice')
    fake([{'name': 'Zanzibar pilau', 'estimated_grams': 200, 'confidence': 'high'}])
    body = _post(client).get_json()
    assert body['items'][0]['food'] is None
    assert all(s['name'] != 'Zanzibar pilau' for s in body['items'][0]['suggestions'])


def test_a_photo_sent_from_pulse_joins_the_conversation_without_the_image(app_module, client, fake):
    register(client)
    fake(PLATE)
    body = _post(client, from_chat='1').get_json()
    assert body['reply'].startswith('Here is what I could match') and 'Mystery chutney' in body['reply']

    thread = client.get('/api/assistant/conversation').get_json()['messages']
    assert [(m['role'], m['text']) for m in thread] == [('user', 'Photo of my plate'),
                                                        ('assistant', body['reply'])]
    conn = app_module.get_db_connection()
    stored = json.dumps([tuple(row) for row in conn.execute('SELECT content FROM ai_messages')])
    conn.close()
    assert 'PLATE-IMAGE-MARKER' not in stored and 'base64' not in stored


def test_a_photo_from_the_nutrition_page_leaves_the_chat_alone(client, fake):
    register(client)
    fake(PLATE)
    assert _post(client).get_json()['reply']
    assert client.get('/api/assistant/conversation').get_json()['messages'] == []
