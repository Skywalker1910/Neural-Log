"""Study plans, logging study against them, and quizzes.

The shape of a plan - weeks, minutes, pace - is decided in code from the
numbers, so these pin that arithmetic as well as the taps: the setup cards
answered without a model, a plan refused when it does not fit its frame, the
plan saved as real topics and items with undo, and a session logged from the
plan ticking its item off.
"""
from datetime import date, timedelta

import pytest

import assistant.study as study
import assistant.tools as tools
from conftest import register
from test_assistant_api import call, sse, turn, use_fake

TODAY = date.today().isoformat()


def chat(client, message):
    return sse(client.post('/api/assistant/chat', json={'message': message, 'auto_apply': True}))


def card_of(events):
    return next((e['card'] for e in events if e['type'] == 'input_card'), None)


def done_of(events):
    return next(e for e in events if e['type'] == 'done')


def tap(card, label):
    return next(o['value'] for o in card['options'] if o['label'] == label)


def weeks_for(shape, minutes_scale=1.0):
    return [{'focus': f'Week {week["week"]}', 'items': [
        {'title': f'Topic {week["week"]}', 'topic': f'Topic {week["week"]}', 'detail': None, 'kind': 'learn',
         'minutes': round(week['minutes'] * 0.6 * minutes_scale)},
        {'title': f'Practice {week["week"]}', 'topic': f'Topic {week["week"]}', 'detail': 'Ten problems',
         'kind': 'practice', 'minutes': round(week['minutes'] * 0.4 * minutes_scale)},
    ]} for week in shape['week_plan']]


def plan_args(start=TODAY, weeks=4, hours=6, purpose='learn', level='intermediate'):
    end = (date.fromisoformat(start) + timedelta(weeks=weeks) - timedelta(days=1)).isoformat()
    shape = study.frame(start, end, hours, purpose, level)
    return {'title': 'Graphs in 4 weeks', 'subject': 'Algorithms', 'goal': 'Interview ready', 'level': level,
            'purpose': purpose, 'start': start, 'end': end, 'hours_per_week': hours,
            'weeks': weeks_for(shape)}


# --- the frame -------------------------------------------------------------------------

def test_enough_hours_is_a_thorough_plan_with_review_weeks():
    shape = study.frame('2027-01-04', '2027-02-28', 8, 'learn', 'beginner')
    assert (shape['weeks'], shape['pace'], shape['total_hours']) == (8, 'thorough', 64)
    assert 'Review week' in shape['week_plan'][3]['purpose']
    assert 'Consolidate' in shape['week_plan'][-1]['purpose']
    assert all(week['minutes'] == 480 for week in shape['week_plan'][:-1])


def test_too_few_hours_for_the_level_is_a_crash_course():
    assert study.frame('2027-01-04', '2027-01-31', 3, 'learn', 'beginner')['pace'] == 'crash'
    assert study.frame('2027-01-04', '2027-01-31', 4, 'learn', 'advanced')['pace'] == 'thorough'


def test_an_exam_learns_first_then_revises_into_mocks():
    shape = study.frame('2027-01-04', '2027-02-14', 10, 'exam', 'basics')
    purposes = [week['purpose'] for week in shape['week_plan']]
    assert shape['pace'] == 'exam' and shape['weeks'] == 6
    assert purposes[0].startswith('Cover new material')
    assert any(purpose.startswith('Revision round') for purpose in purposes)
    assert purposes[-1].startswith('Exam week')


def test_a_short_last_week_plans_fewer_minutes():
    shape = study.frame('2027-01-04', '2027-01-13', 7, 'learn', 'advanced')
    assert [week['minutes'] for week in shape['week_plan']] == [420, 180]


def test_impossible_inputs_are_refused():
    with pytest.raises(ValueError):
        study.frame('2027-02-01', '2027-01-01', 5)
    with pytest.raises(ValueError):
        study.frame('2027-01-01', '2027-02-01', 0)


# --- the setup taps ---------------------------------------------------------------------

def test_asking_for_a_plan_gets_the_subject_card_even_if_the_model_only_talks(client, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(text='What subject?'))
    assert card_of(chat(client, 'make me a study plan'))['id'] == 'plan-subject'


def test_the_setup_questions_are_answered_without_the_model(client, monkeypatch):
    register(client)
    fake = use_fake(monkeypatch, turn(calls=[call('start_study_plan', {
        'subject': 'Data structures and algorithms', 'level': None, 'purpose': None})]), turn(text='Level?'))

    level = card_of(chat(client, 'plan my DSA prep'))
    assert level['id'] == 'plan-level' and 'data structures and algorithms' in level['title']
    calls = fake.calls

    purpose = card_of(chat(client, tap(level, 'Beginner')))
    form = card_of(chat(client, tap(purpose, 'Prepare for an exam')))

    assert fake.calls == calls
    assert form['mode'] == 'form' and form['id'] == 'plan-details'
    fields = {field['id']: field for field in form['fields']}
    assert fields['end']['label'] == 'Exam date' and fields['start']['value'] == TODAY
    assert study.parse(form['message_suffix']) == {
        'subject': 'data-structures-and-algorithms', 'level': 'beginner', 'purpose': 'exam', 'details': '1'}


def test_the_filled_form_goes_to_the_model_to_write_the_plan(client, monkeypatch):
    register(client)
    args = plan_args()
    use_fake(monkeypatch,
             turn(calls=[call('get_plan_frame', {k: args[k] for k in ('start', 'end', 'hours_per_week',
                                                                      'purpose', 'level')})]),
             turn(calls=[call('present_study_plan', args)]),
             turn(text='Here it is.'))

    events = chat(client, 'Goal: interview ready; Hours a week: 6 h; Start date: x; End date: y '
                          '[[plan subject=algorithms level=intermediate purpose=learn details=1]]')

    card = card_of(events)
    assert card['title'] == 'Graphs in 4 weeks' and len(card['sections']) == 4
    assert card['sections'][0]['heading'].startswith('Week 1 · ')
    assert card['options'][0]['label'] == 'Save this plan'


# --- the plan ----------------------------------------------------------------------------

def test_a_plan_that_does_not_fit_its_frame_is_refused(client, app_module):
    register(client)
    ctx = tools.ToolContext(app_module.get_db_connection(), 1, today=TODAY)
    args = plan_args()
    with pytest.raises(tools.ToolError, match='exactly 4 weeks'):
        tools.present_study_plan(ctx, **{**args, 'weeks': args['weeks'][:3]})
    shape = study.frame(args['start'], args['end'], 6, 'learn', 'intermediate')
    with pytest.raises(tools.ToolError, match='close to'):
        tools.present_study_plan(ctx, **{**args, 'weeks': weeks_for(shape, minutes_scale=2)})
    assert ctx.card is None


def save_plan(client, app_module, **overrides):
    ctx = tools.ToolContext(app_module.get_db_connection(), 1, today=TODAY)
    tools.present_study_plan(ctx, **plan_args(**overrides))
    events = chat(client, tap(ctx.card, 'Save this plan'))
    return next(e for e in events if e['type'] == 'applied')['actions'][0]


def test_saving_a_plan_creates_its_topics_and_shows_on_learning(client, app_module):
    register(client)
    action = save_plan(client, app_module)

    assert action['type'] == 'study_plan' and action['target']['path'].startswith('/learning')
    plans = client.get('/api/learning/plans').get_json()['plans']
    assert len(plans) == 1
    plan = plans[0]
    assert (plan['pace'], plan['current_week'], plan['week_count'], plan['items_total']) == ('thorough', 1, 4, 8)
    assert plan['this_week_planned'] == 360
    topics = client.get('/api/learning/topics').get_json()['topics']
    assert sorted(topic['name'] for topic in topics) == ['Topic 1', 'Topic 2', 'Topic 3', 'Topic 4']
    assert {topic['area_name'] for topic in topics} == {'Algorithms'}


def test_undoing_a_plan_removes_it_and_what_it_created(client, app_module):
    register(client)
    action = save_plan(client, app_module)
    assert client.post(f'/api/assistant/actions/{action["id"]}/undo').status_code == 200
    assert client.get('/api/learning/plans').get_json()['plans'] == []
    assert client.get('/api/learning/topics').get_json()['topics'] == []


def test_ticking_items_and_archiving_a_plan(client, app_module):
    register(client)
    save_plan(client, app_module)
    plan = client.get('/api/learning/plans').get_json()['plans'][0]
    item = plan['weeks'][0]['items'][0]

    assert client.put(f'/api/learning/plan-items/{item["id"]}', json={'done': True}).status_code == 200
    assert client.get('/api/learning/plans').get_json()['plans'][0]['items_done'] == 1
    assert client.put(f'/api/learning/plans/{plan["id"]}', json={'status': 'archived'}).status_code == 200
    assert client.get('/api/learning/plans').get_json()['plans'] == []


def test_finished_and_archived_plans_are_listed_on_request(client, app_module):
    register(client)
    save_plan(client, app_module)
    save_plan(client, app_module)
    first, second = client.get('/api/learning/plans').get_json()['plans']
    client.put(f'/api/learning/plans/{first["id"]}', json={'status': 'done'})

    assert [plan['id'] for plan in client.get('/api/learning/plans').get_json()['plans']] == [second['id']]
    every = client.get('/api/learning/plans?status=all').get_json()['plans']
    assert [(plan['id'], plan['status']) for plan in every] == [(second['id'], 'active'), (first['id'], 'done')]
    areas = client.get('/api/learning/areas').get_json()['areas']
    assert areas[0]['active_plans'] == 1 and every[0]['area_id'] == areas[0]['id']


# --- logging study ---------------------------------------------------------------------------

def test_logging_from_the_plan_files_the_session_and_ticks_the_item(client, app_module, monkeypatch):
    register(client)
    save_plan(client, app_module)
    use_fake(monkeypatch, turn(text='What did you study?'))

    picker = card_of(chat(client, 'I want to log a study session.'))
    assert picker['options'][0]['group'] == "This week's plan"
    form = card_of(chat(client, picker['options'][0]['value']))
    assert form['mode'] == 'form' and form['fields'][0]['value'] == '216'

    events = chat(client, f'Minutes: 50 min; Focus: 4 out of 5 {form["message_suffix"]}')

    assert 'ticking it off' in done_of(events)['reply']
    assert card_of(events)['title'] == 'Quiz yourself on Topic 1?'
    action = next(e for e in events if e['type'] == 'applied')['actions'][0]
    row = app_module.get_db_connection().execute(
        'SELECT s.duration_minutes, s.focus_rating, t.name FROM learning_sessions s '
        'JOIN learning_topics t ON t.id = s.topic_id').fetchone()
    assert (row['duration_minutes'], row['focus_rating'], row['name']) == (50, 4, 'Topic 1')
    plan = client.get('/api/learning/plans').get_json()['plans'][0]
    assert plan['items_done'] == 1 and plan['this_week_minutes'] == 50

    # Undo takes the session away and puts the item back on the list.
    assert client.post(f'/api/assistant/actions/{action["id"]}/undo').status_code == 200
    assert client.get('/api/learning/plans').get_json()['plans'][0]['items_done'] == 0


def test_a_typed_topic_that_matches_one_they_study_is_filed_under_it(client, app_module):
    register(client)
    save_plan(client, app_module)
    ctx = tools.ToolContext(app_module.get_db_connection(), 1, today=TODAY)
    tools.apply_action(ctx, {'type': 'study', 'date': TODAY, 'topic': 'topic 2', 'duration_minutes': 30})
    row = ctx.conn.execute('SELECT topic_id, notes FROM learning_sessions').fetchone()
    assert row['topic_id'] is not None and row['notes'] is None


def test_another_users_plan_item_cannot_be_logged_or_ticked(client, app_module):
    register(client)
    save_plan(client, app_module)
    item_id = client.get('/api/learning/plans').get_json()['plans'][0]['weeks'][0]['items'][0]['id']
    conn = app_module.get_db_connection()
    assert study.handle(conn, 2, f'x [[study item={item_id}]]', TODAY) is None
    client.post('/logout')
    register(client, username='someone_else')
    assert client.put(f'/api/learning/plan-items/{item_id}', json={'done': True}).status_code == 404


# --- quizzes -----------------------------------------------------------------------------------

QUESTIONS = [{'question': f'Q{n}?', 'options': ['A', 'B', 'C'], 'answer': n % 3, 'explanation': 'Because.'}
             for n in range(4)]


def test_a_quiz_is_shown_and_its_score_comes_back_without_the_model(client, app_module, monkeypatch):
    register(client)
    use_fake(monkeypatch, turn(calls=[call('present_quiz', {'topic': 'Graphs', 'questions': QUESTIONS})]),
             turn(text='Good luck.'))
    card = card_of(chat(client, 'quiz me on graphs'))
    assert card['kind'] == 'quiz' and len(card['questions']) == 4

    fake = use_fake(monkeypatch, turn(text='unused'))
    events = chat(client, f'Quiz on Graphs: 3 of 4 [[quiz_done={card["quiz_id"]} score=3]]')

    assert fake.calls == 0
    assert done_of(events)['reply'].startswith('3 of 4.')


def test_a_quiz_needs_three_to_five_well_formed_questions(client, app_module):
    register(client)
    ctx = tools.ToolContext(app_module.get_db_connection(), 1, today=TODAY)
    with pytest.raises(tools.ToolError):
        tools.present_quiz(ctx, topic='x', questions=QUESTIONS[:2])
    with pytest.raises(tools.ToolError):
        tools.present_quiz(ctx, topic='x', questions=[{**QUESTIONS[0], 'answer': 7}] * 3)
