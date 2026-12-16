"""Goals, tasks, habits, routines and targets through Pulse.

Each flow is pinned the same way as meals and study plans: the cards whose
next step is fixed are answered without the model, what the model proposes is
checked before it is shown, and everything saved comes back out with Undo.
"""
from datetime import date, timedelta

import pytest

import assistant.planning as planning
import assistant.tools as tools
from conftest import register
from test_assistant_api import call, sse, turn, use_fake

TODAY = date.today().isoformat()
LATER = (date.today() + timedelta(weeks=10)).isoformat()


def chat(client, message):
    return sse(client.post('/api/assistant/chat', json={'message': message, 'auto_apply': True}))


def card_of(events):
    return next((e['card'] for e in events if e['type'] == 'input_card'), None)


def reply_of(events):
    return next(e for e in events if e['type'] == 'done')['reply']


def applied(events):
    return next(e for e in events if e['type'] == 'applied')['actions'][0]


def tap(card, label):
    return next(o['value'] for o in card['options'] if o['label'] == label)


def undo(client, action):
    response = client.post(f'/api/assistant/actions/{action["id"]}/undo')
    assert response.status_code == 200, response.get_json()


def ctx_for(app_module, user_id=1):
    return tools.ToolContext(app_module.get_db_connection(), user_id, today=TODAY)


# --- goals -------------------------------------------------------------------------------

GOAL = {
    'title': 'Run a half marathon', 'category': 'fitness', 'description': None,
    'metric': 'km', 'target': 21.1, 'current': 5, 'by': LATER,
    'milestones': [{'title': 'Run 10 km without stopping', 'target_date': None},
                   {'title': 'Run 15 km', 'target_date': None},
                   {'title': 'Race day', 'target_date': LATER}],
    'first_steps': [{'title': 'Buy running shoes', 'due_date': None},
                    {'title': 'Book a gait check', 'due_date': TODAY}],
}


def test_asking_for_a_goal_gets_the_category_card_even_if_the_model_only_talks(client, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(text='What kind of goal?'))
    assert card_of(chat(client, 'help me set a goal'))['id'] == 'goal-category'


def test_the_goal_questions_are_answered_without_the_model(client, monkeypatch):
    register(client)
    fake = use_fake(monkeypatch, turn(calls=[call('start_goal', {'category': None, 'wish': 'run more'})]),
                    turn(text='Pick one.'))
    category = card_of(chat(client, 'I want a goal to run more'))
    calls = fake.calls

    form = card_of(chat(client, tap(category, 'Fitness')))

    assert fake.calls == calls
    assert form['mode'] == 'form' and form['id'] == 'goal-details'
    assert planning.parse_goal(form['message_suffix']) == {'category': 'fitness', 'details': '1'}


def test_start_goal_with_a_category_goes_straight_to_the_form_with_their_words(app_module, client):
    register(client)
    ctx = ctx_for(app_module)
    tools.start_goal(ctx, category='learning', wish='read 20 books')
    fields = {field['id']: field for field in ctx.card['fields']}
    assert ctx.card['id'] == 'goal-details' and fields['title']['value'] == 'read 20 books'


def test_a_goal_without_enough_milestones_or_with_a_past_date_is_refused(app_module, client):
    register(client)
    ctx = ctx_for(app_module)
    with pytest.raises(tools.ToolError, match='2 to 8 milestones'):
        tools.present_goal(ctx, **{**GOAL, 'milestones': GOAL['milestones'][:1]})
    with pytest.raises(tools.ToolError, match='future'):
        tools.present_goal(ctx, **{**GOAL, 'by': '2020-01-01'})
    with pytest.raises(tools.ToolError, match='target number'):
        tools.present_goal(ctx, **{**GOAL, 'target': None})


def save_goal(client, app_module):
    ctx = ctx_for(app_module)
    tools.present_goal(ctx, **GOAL)
    card = ctx.card
    assert [section['heading'] for section in card['sections']] == ['Milestones', 'First steps, added to your tasks']
    return applied(chat(client, tap(card, 'Save this goal')))


def test_saving_a_goal_adds_its_milestones_and_first_steps(client, app_module):
    register(client)
    action = save_goal(client, app_module)

    assert action['type'] == 'goal' and action['target']['path'].startswith('/goals')
    goals = client.get('/api/goals').get_json()['goals']
    assert [(g['title'], g['metric_name'], g['target_value'], g['current_value']) for g in goals] == [
        ('Run a half marathon', 'km', 21.1, 5)]
    assert [m['title'] for m in goals[0]['milestones']] == ['Run 10 km without stopping', 'Run 15 km', 'Race day']
    tasks = client.get('/api/tasks').get_json()['tasks']
    assert sorted(t['title'] for t in tasks) == ['Book a gait check', 'Buy running shoes']
    assert {t['goal_id'] for t in tasks} == {goals[0]['id']}


def test_undoing_a_goal_takes_back_its_milestones_and_tasks(client, app_module):
    register(client)
    action = save_goal(client, app_module)
    undo(client, action)
    assert client.get('/api/goals').get_json()['goals'] == []
    assert client.get('/api/tasks').get_json()['tasks'] == []
    count = app_module.get_db_connection().execute('SELECT COUNT(*) AS n FROM goal_milestones').fetchone()['n']
    assert count == 0


# --- tasks -------------------------------------------------------------------------------

def test_tasks_are_added_and_undone(client, app_module, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(calls=[call('propose_tasks', {'tasks': [
        {'title': 'Call the dentist', 'due_date': TODAY, 'priority': 1, 'goal_id': None},
        {'title': 'Renew passport', 'due_date': None, 'priority': None, 'goal_id': None}]})]),
        turn(text='Added.'))
    action = applied(chat(client, 'remind me to call the dentist today and renew my passport'))

    assert action['type'] == 'tasks' and action['target']['path'].startswith('/goals')
    tasks = client.get('/api/tasks').get_json()['tasks']
    assert [(t['title'], t['priority']) for t in tasks] == [('Call the dentist', 1), ('Renew passport', 2)]
    undo(client, action)
    assert client.get('/api/tasks').get_json()['tasks'] == []


def test_a_task_can_only_be_linked_to_your_own_goal(client, app_module):
    register(client)
    with pytest.raises(tools.ToolError, match='No goal'):
        tools.propose_tasks(ctx_for(app_module), tasks=[
            {'title': 'x', 'due_date': None, 'priority': None, 'goal_id': 999}])


def test_ticking_tasks_off_the_card_needs_no_model(client, app_module, monkeypatch):
    register(client)
    for title in ('Call the dentist', 'Renew passport', 'Buy milk'):
        client.post('/api/tasks', json={'title': title})
    use_fake(monkeypatch, turn(text='Here is your list.'))
    card = card_of(chat(client, 'what is on my list?'))
    assert card['mode'] == 'multi' and len(card['options']) == 3

    fake = use_fake(monkeypatch, turn(text='unused'))
    events = chat(client, ', '.join([tap(card, 'Call the dentist'), tap(card, 'Buy milk')]))

    assert fake.calls == 0
    assert reply_of(events) == 'Nice. Ticked off: Call the dentist, Buy milk.'
    open_now = [t['title'] for t in client.get('/api/tasks').get_json()['tasks'] if not t['completed_on']]
    assert open_now == ['Renew passport']
    undo(client, applied(events))
    assert all(not t['completed_on'] for t in client.get('/api/tasks').get_json()['tasks'])


def test_someone_elses_task_cannot_be_ticked(client, app_module):
    register(client)
    task_id = client.post('/api/tasks', json={'title': 'Mine'}).get_json()['id']
    answer = planning.handle(app_module.get_db_connection(), 2, f'Mine [[task_done={task_id}]]', TODAY)
    assert answer['queued'] == []


# --- habits ------------------------------------------------------------------------------

def personal_questions(client):
    return [q for q in client.get('/api/survey').get_json()['questions'] if not q.get('is_core')]


def test_a_habit_from_the_form_joins_the_check_in_without_the_model(client, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(text='Sure.'))
    form = card_of(chat(client, 'I want to add a new habit'))
    assert form['id'] == 'habit-new'

    fake = use_fake(monkeypatch, turn(text='unused'))
    events = chat(client, f'Habit: Did you meditate for 10 minutes?; Answered with: yes or no {form["message_suffix"]}')

    assert fake.calls == 0
    action = applied(events)
    assert action['target']['path'].startswith('/today')
    assert [(q['name'], q['type']) for q in personal_questions(client)] == [
        ('Did you meditate for 10 minutes?', 'yes-no')]
    undo(client, action)
    assert personal_questions(client) == []


def test_a_rating_habit_carries_no_weight(client, app_module):
    register(client)
    ctx = ctx_for(app_module)
    tools.propose_habit(ctx, name='How calm did you feel?', kind='rating')
    tools.apply_action(ctx, ctx.queued[0])
    row = ctx.conn.execute('SELECT type, weight, user_id FROM habits WHERE is_core = 0').fetchone()
    assert (row['type'], row['weight'], row['user_id']) == ('rating', 0, 1)


# --- routines ----------------------------------------------------------------------------

PUSH = [{'exercise': 'Barbell Bench Press', 'sets': 4, 'reps': 6},
        {'exercise': 'dumbbell shoulder press', 'sets': 3, 'reps': 10},
        {'exercise': 'Cable Triceps Pushdown', 'sets': 3, 'reps': 12}]


def test_asking_for_a_routine_without_a_split_gets_the_picker(client, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(text='Which split?'))
    card = card_of(chat(client, 'build me a new routine'))
    assert card['id'] == 'routine-split'
    assert tap(card, 'Push').endswith('[[routine split=push]]')


def test_a_routine_is_saved_from_catalogue_names_and_undone(client, app_module, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(calls=[call('propose_routine', {
        'name': 'Push A', 'split': 'push', 'notes': None, 'exercises': PUSH})]), turn(text='Saved.'))
    action = applied(chat(client, 'Build me a push routine [[routine split=push]]'))

    assert action['target']['path'].startswith('/training')
    routines = client.get('/api/routines').get_json()['routines']
    assert [r['name'] for r in routines] == ['Push A']
    assert routines[0]['split_type'] == 'push-pull-legs'
    assert [e['name'] for e in routines[0]['exercises']] == [
        'Barbell Bench Press', 'Dumbbell Shoulder Press', 'Cable Triceps Pushdown']
    undo(client, action)
    assert client.get('/api/routines').get_json()['routines'] == []


def test_a_routine_with_an_exercise_not_in_the_catalogue_is_refused(client, app_module):
    register(client)
    with pytest.raises(tools.ToolError, match='Not in the catalogue: Unicorn Curl'):
        tools.propose_routine(ctx_for(app_module), name='X', split='push', notes=None,
                              exercises=[*PUSH, {'exercise': 'Unicorn Curl', 'sets': 3, 'reps': 10}])


# --- targets -----------------------------------------------------------------------------

def targets(client):
    return client.get('/api/profile').get_json()['targets']


def test_the_targets_form_is_prefilled_and_saves_only_what_changed(client, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(text='Here they are.'))
    form = card_of(chat(client, 'show me my targets'))
    fields = {field['id']: field['value'] for field in form['fields']}
    assert (fields['water'], fields['steps'], fields['sleep'], fields['study']) == ('2500', '8000', '8', '5')

    fake = use_fake(monkeypatch, turn(text='unused'))
    events = chat(client, 'Water: 3000 ml; Steps: 8000; Sleep: 7.5 h; Study a week: 5 h [[targets set=1]]')

    assert fake.calls == 0
    assert reply_of(events) == 'Updated: water 3,000 ml, sleep 7.5 h.'
    now = targets(client)
    assert (now['water_ml'], now['sleep_minutes'], now['steps']) == (3000, 450, 8000)
    undo(client, applied(events))
    now = targets(client)
    assert (now['water_ml'], now['sleep_minutes']) == (2500, 480)


def test_a_named_target_is_set_by_the_model_and_restored_by_undo(client, monkeypatch):
    register(client)
    client.put('/api/profile', json={'protein_target_g': 120})
    nulls = dict.fromkeys(['calorie_target', 'water_target_ml', 'step_target', 'sleep_target_minutes',
                           'weekly_study_minutes'])
    use_fake(monkeypatch, turn(calls=[call('propose_targets', {**nulls, 'protein_target_g': 150})]),
             turn(text='Done.'))
    action = applied(chat(client, 'set my protein target to 150 g'))
    assert targets(client)['protein_g'] == 150
    undo(client, action)
    assert targets(client)['protein_g'] == 120


def test_targets_out_of_range_are_refused_and_change_nothing(client, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(text='unused'))
    events = chat(client, 'Steps: 900000 [[targets set=1]]')
    assert reply_of(events).startswith('Steps should be between')
    assert card_of(events)['id'] == 'targets'
    assert targets(client)['steps'] == 8000


def test_unchanged_targets_save_nothing(client, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(text='unused'))
    events = chat(client, 'Steps: 8000 [[targets set=1]]')
    assert 'nothing changed' in reply_of(events)
    assert not any(e['type'] == 'applied' for e in events)
