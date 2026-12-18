"""What Pulse remembers about one person, and how it finds their own words.

Pulse used to start every conversation from nothing. It asked for the usual
breakfast it had been told about the day before, suggested a chicken recipe to
a vegetarian, and could not answer "what did I write about stress in October".
This module is the fix, and it is deliberately plain: a table of short
sentences, a search index over the journal, and no model in the read path.

## Separate memory for every person

Every row carries `user_id` and every function here takes one and filters by
it. There is no shared memory, no shared embedding space and nothing kept on
the provider's side (`store=False` still stands). Deleting an account deletes
the rows. The isolation is tested, not assumed: see tests/test_assistant_memory.py.

## Three ways a memory is made

- *Said*: "remember I'm vegetarian" calls the `remember` tool. It is the
  person's own statement, so it is confirmed at once, and it goes through the
  action log so the Undo chip takes it back.
- *Noticed*: when a conversation ends, one cheap extraction call reads it and
  may suggest up to three memories with the words they came from. Repetition in
  the logs (the same breakfast most weekdays) is found by SQL with no model at
  all. Both kinds arrive as *suggested*, and nothing suggested is ever used
  until the person keeps it on the memory page.
- *Typed*: on the memory page itself.

## How they are used

Up to 25 confirmed memories, about 400 tokens, ride in the first input message
of each turn (`context_message`). Never in `instructions`: those are identical
for everyone, which is what lets the provider cache them, and one person's
memories in there would make every turn a cache miss.
"""
import json
import re
import sqlite3
from datetime import date as _date, datetime as _datetime, timedelta as _timedelta, timezone as _timezone

from . import config, usage

KINDS = ('preference', 'routine', 'fact', 'goal_context', 'dislike')
SOURCES = ('said', 'inferred', 'manual')
STATUSES = ('confirmed', 'suggested', 'dismissed')

#: The most a single memory may say. A memory is a sentence, not a note; a
#: paragraph would eat the context budget for one fact.
MAX_TEXT = 200
MAX_EVIDENCE = 300

#: The context block's limits. 25 memories at about 400 tokens is roughly
#: $0.0001 a turn fresh and a tenth of that cached - small next to the 9k-token
#: prefix every turn already carries.
CONTEXT_MAX_ITEMS = 25
CONTEXT_MAX_TOKENS = 400

#: Extraction: at most this many suggestions per conversation, and a
#: conversation shorter than this is not worth a call.
MAX_SUGGESTIONS = 3
MIN_USER_MESSAGES = 2
MIN_USER_CHARS = 40

#: A conversation idle this long is over (matches store.CHAT_RESUME_HOURS), and
#: one older than the lookback is never scanned - so turning the feature on
#: does not pay to read a whole history at once.
CONVERSATION_IDLE_HOURS = 6
SCAN_LOOKBACK_DAYS = 14

#: Weekday patterns: how many of the last seven weekdays a food must appear on.
PATTERN_MIN_DAYS = 4
PATTERN_WINDOW = 7

_TAG = re.compile(r'\[\[.*?\]\]', re.S)
_WORD = re.compile(r"[\w']+", re.UNICODE)


class MemoryInvalid(ValueError):
    """A memory that cannot be saved as given. The message says why."""


def estimate_tokens(text):
    """Close enough for a budget: about four characters a token in English."""
    return max(1, (len(text or '') + 3) // 4)


def fingerprint(text):
    """What makes two memories "the same" for de-duplication.

    Lower case, punctuation and filler dropped. Cheap and literal on purpose:
    "Vegetarian." and "vegetarian" match, "Doesn't eat meat" does not, and the
    second case is what the memory page is for.
    """
    words = _WORD.findall((text or '').lower())
    return ' '.join(word for word in words if word not in {'the', 'a', 'an', 'is', 'are', 'i', 'am'})[:160]


def _clean_text(text):
    text = ' '.join(str(text or '').split())
    if not text:
        raise MemoryInvalid('A memory needs some text.')
    if len(text) > MAX_TEXT:
        raise MemoryInvalid(f'Keep a memory under {MAX_TEXT} characters.')
    return text


def _clean_kind(kind):
    kind = (kind or 'fact').strip().lower().replace(' ', '_').replace('-', '_')
    if kind not in KINDS:
        raise MemoryInvalid(f'"{kind}" is not a kind. Use one of: {", ".join(KINDS)}.')
    return kind


def describe(row):
    """An ai_memories row in the shape the page and the model both read."""
    return {
        'id': row['id'],
        'kind': row['kind'],
        'text': row['text'],
        'source': row['source'],
        'evidence': row['evidence'],
        'confidence': row['confidence'],
        'status': row['status'],
        'pinned': bool(row['pinned']),
        'created_at': row['created_at'],
        'updated_at': row['updated_at'],
        'last_used_at': row['last_used_at'],
    }


# --- reading and writing, always by owner ----------------------------------------

def get(conn, user_id, memory_id):
    """One memory, only if it is this person's. Anyone else's id finds nothing."""
    try:
        memory_id = int(memory_id)
    except (TypeError, ValueError):
        return None
    return conn.execute(
        'SELECT * FROM ai_memories WHERE id = ? AND user_id = ? AND archived = 0',
        (memory_id, user_id),
    ).fetchone()


def list_memories(conn, user_id):
    """Confirmed and suggested memories, pinned first. Dismissed ones stay hidden."""
    rows = conn.execute(
        "SELECT * FROM ai_memories WHERE user_id = ? AND archived = 0 AND status != 'dismissed' "
        'ORDER BY pinned DESC, COALESCE(last_used_at, updated_at) DESC, id DESC',
        (user_id,),
    ).fetchall()
    return [describe(row) for row in rows]


def add(conn, user_id, text, kind='fact', source='said', status='confirmed',
        evidence=None, confidence=None, key=None, commit=True):
    """Save a memory. Returns `(id, effect)`, the effect in the action log's shape.

    A memory that already exists is not saved twice. If the person says again
    something Pulse only suggested (or they dismissed), their saying it wins: the
    row is confirmed with their wording, and the effect holds the row as it was
    so Undo puts the suggestion back rather than deleting it.
    """
    text = _clean_text(text)
    kind = _clean_kind(kind)
    if source not in SOURCES:
        raise MemoryInvalid(f'Unknown source "{source}".')
    if status not in STATUSES:
        raise MemoryInvalid(f'Unknown status "{status}".')
    key = key or fingerprint(text)
    evidence = (str(evidence).strip()[:MAX_EVIDENCE] or None) if evidence else None

    existing = conn.execute(
        'SELECT * FROM ai_memories WHERE user_id = ? AND fingerprint = ? AND archived = 0 '
        'ORDER BY id DESC LIMIT 1',
        (user_id, key),
    ).fetchone()

    if existing is not None:
        if existing['status'] == 'confirmed' or status != 'confirmed':
            # Already known, or a suggestion repeating one: nothing to change.
            return existing['id'], None
        before = dict(existing)
        conn.execute(
            "UPDATE ai_memories SET text = ?, kind = ?, source = ?, status = 'confirmed', "
            'updated_at = CURRENT_TIMESTAMP, last_used_at = CURRENT_TIMESTAMP WHERE id = ?',
            (text, kind, source, existing['id']),
        )
        if commit:
            conn.commit()
        return existing['id'], {'before': {'ai_memories': [before]}}

    cursor = conn.cursor()
    cursor.execute(
        'INSERT INTO ai_memories (user_id, kind, text, source, evidence, confidence, status, '
        'fingerprint, last_used_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '
        "CASE WHEN ? = 'confirmed' THEN CURRENT_TIMESTAMP END)",
        (user_id, kind, text, source, evidence, confidence, status, key, status),
    )
    if commit:
        conn.commit()
    return cursor.lastrowid, {'created': {'ai_memories': [cursor.lastrowid]}}


def update(conn, user_id, memory_id, text=None, kind=None, pinned=None, status=None):
    """Edit, pin, keep or dismiss one of this person's memories. None if not theirs."""
    row = get(conn, user_id, memory_id)
    if row is None:
        return None

    sets, params = [], []
    if text is not None:
        clean = _clean_text(text)
        sets += ['text = ?', 'fingerprint = ?']
        params += [clean, fingerprint(clean)]
    if kind is not None:
        sets.append('kind = ?')
        params.append(_clean_kind(kind))
    if pinned is not None:
        sets.append('pinned = ?')
        params.append(1 if pinned else 0)
    if status is not None:
        if status not in STATUSES:
            raise MemoryInvalid(f'Unknown status "{status}".')
        sets.append('status = ?')
        params.append(status)
        if status == 'confirmed':
            sets.append('last_used_at = CURRENT_TIMESTAMP')
    if not sets:
        return describe(row)

    sets.append('updated_at = CURRENT_TIMESTAMP')
    conn.execute(f'UPDATE ai_memories SET {", ".join(sets)} WHERE id = ? AND user_id = ?',
                 (*params, row['id'], user_id))
    conn.commit()
    return describe(get(conn, user_id, row['id']))


def delete(conn, user_id, memory_id, commit=True):
    """Delete one memory. Returns the row as it was, or None if it was not theirs."""
    row = get(conn, user_id, memory_id)
    if row is None:
        return None
    conn.execute('DELETE FROM ai_memories WHERE id = ? AND user_id = ?', (row['id'], user_id))
    if commit:
        conn.commit()
    return dict(row)


def forget_all(conn, user_id):
    """Every memory this person has, gone. Returns how many.

    The scan ledger stays: without it the next sweep would read the same old
    conversations again and suggest back what was just cleared.
    """
    count = conn.execute('DELETE FROM ai_memories WHERE user_id = ?', (user_id,)).rowcount
    conn.commit()
    return count


# --- using them -----------------------------------------------------------------

def context_block(conn, user_id, max_items=CONTEXT_MAX_ITEMS, max_tokens=CONTEXT_MAX_TOKENS):
    """The confirmed memories worth carrying into a turn, as text. '' if none.

    Pinned first, then most recently used. Stops at whichever of the item or
    token limits comes first, so one long memory cannot push out ten short ones
    silently - it is the one left out.
    """
    rows = conn.execute(
        "SELECT id, kind, text FROM ai_memories WHERE user_id = ? AND status = 'confirmed' "
        'AND archived = 0 '
        'ORDER BY pinned DESC, COALESCE(last_used_at, updated_at) DESC, id DESC LIMIT ?',
        (user_id, max_items),
    ).fetchall()
    if not rows:
        return ''

    header = ('What you remember about this person (confirmed by them). Use it quietly; '
              'do not recite it. Ids are for forget.')
    lines, spent = [], estimate_tokens(header)
    for row in rows:
        line = f'- [m{row["id"]}] {row["text"]} ({row["kind"].replace("_", " ")})'
        cost = estimate_tokens(line)
        if spent + cost > max_tokens:
            continue
        lines.append(line)
        spent += cost
    if not lines:
        return ''
    return header + '\n' + '\n'.join(lines)


def context_message(conn, user_id):
    """The memory block as an input message, or None.

    Never raises: a turn without memories is a slightly worse turn, a turn that
    fails because the memory table is locked is no turn at all.
    """
    try:
        block = context_block(conn, user_id)
    except sqlite3.Error:
        return None
    if not block:
        return None
    return {'role': 'developer', 'content': block}


def _terms(query):
    words = [word for word in _WORD.findall((query or '').lower()) if len(word) > 2]
    return list(dict.fromkeys(words))[:8]


def recall(conn, user_id, query, limit=8):
    """Confirmed memories matching any word of the query, best match first.

    A LIKE per word rather than FTS: a person has tens of memories, not
    thousands, and a word-overlap score is easier to reason about than BM25 at
    that size. Matching rows are marked used, which is what keeps a memory that
    keeps being relevant inside the context block.
    """
    terms = _terms(query)
    rows = conn.execute(
        "SELECT * FROM ai_memories WHERE user_id = ? AND status = 'confirmed' AND archived = 0",
        (user_id,),
    ).fetchall()
    scored = []
    for row in rows:
        haystack = f'{row["text"]} {row["kind"]}'.lower()
        score = sum(1 for term in terms if term in haystack) if terms else 1
        if score:
            scored.append((score, row['pinned'], row['id'], row))
    scored.sort(key=lambda item: (-item[0], -item[1], -item[2]))
    hits = [item[3] for item in scored[:limit]]

    if hits and terms:
        marks = ','.join('?' for _ in hits)
        conn.execute(
            f'UPDATE ai_memories SET last_used_at = CURRENT_TIMESTAMP '
            f'WHERE user_id = ? AND id IN ({marks})',
            (user_id, *[row['id'] for row in hits]),
        )
        conn.commit()
    return [describe(row) for row in hits]


def candidates_for(conn, user_id, text):
    """Memories a "forget X" could mean: exact text first, then word overlap."""
    key = fingerprint(text)
    exact = conn.execute(
        "SELECT * FROM ai_memories WHERE user_id = ? AND fingerprint = ? AND archived = 0 "
        "AND status != 'dismissed'",
        (user_id, key),
    ).fetchall()
    if exact:
        return [dict(row) for row in exact]

    terms = _terms(text)
    if not terms:
        return []
    rows = conn.execute(
        "SELECT * FROM ai_memories WHERE user_id = ? AND archived = 0 AND status != 'dismissed'",
        (user_id,),
    ).fetchall()
    scored = []
    for row in rows:
        haystack = row['text'].lower()
        score = sum(1 for term in terms if term in haystack)
        if score:
            scored.append((score, row))
    if not scored:
        return []
    best = max(score for score, _ in scored)
    return [dict(row) for score, row in scored if score == best]


# --- searching the journal -----------------------------------------------------

def fts_query(text, any_word=False):
    """A safe FTS5 MATCH expression from whatever the person typed.

    Every word is quoted, so FTS syntax in a query ("NEAR", a stray quote, a
    hyphen read as NOT) is searched for as text rather than parsed. Each word
    also matches as a prefix, so "stress" finds "stressful".
    """
    words = [word.replace('"', '') for word in _WORD.findall(text or '')]
    words = [word for word in words if word][:8]
    if not words:
        return None
    joiner = ' OR ' if any_word else ' '
    return joiner.join(f'"{word}"*' for word in words)


def search_journal(conn, user_id, query, date_from=None, date_to=None, limit=10):
    """This person's journal entries matching the query, best first.

    Every word must match; if nothing does, any word may, so "stress work
    deadline" still finds the entry that only says "stressed". The join back to
    lifestyle_days on id *and* user_id is the scope: the index is only an index.
    """
    results, mode = [], 'all words'
    for any_word in (False, True):
        expression = fts_query(query, any_word=any_word)
        if expression is None:
            return {'query': query, 'entries': [], 'matched': 'nothing to search for'}
        sql = (
            "SELECT l.date, snippet(journal_fts, 0, '[', ']', '...', 18) AS excerpt "
            'FROM journal_fts JOIN lifestyle_days l ON l.id = journal_fts.rowid '
            'WHERE journal_fts MATCH ? AND l.user_id = ? '
        )
        params = [expression, user_id]
        if date_from:
            sql += 'AND l.date >= ? '
            params.append(date_from)
        if date_to:
            sql += 'AND l.date <= ? '
            params.append(date_to)
        sql += 'ORDER BY rank LIMIT ?'
        params.append(int(limit))
        try:
            results = conn.execute(sql, params).fetchall()
        except sqlite3.OperationalError:
            results = []
        if results:
            mode = 'any word' if any_word else 'all words'
            break

    return {
        'query': query,
        'from': date_from,
        'to': date_to,
        'matched': mode if results else 'nothing',
        'entries': [{'date': row['date'], 'excerpt': row['excerpt']} for row in results],
    }


def reindex_journal(conn, user_id=None):
    """Rebuild the journal index from lifestyle_days. The triggers keep it in step;
    this is for repair, and for a database restored from before migration 032."""
    if user_id is None:
        conn.execute('DELETE FROM journal_fts')
        conn.execute(
            'INSERT INTO journal_fts (rowid, journal, user_id, date) '
            "SELECT id, journal, user_id, date FROM lifestyle_days WHERE TRIM(COALESCE(journal, '')) != ''")
    else:
        conn.execute('DELETE FROM journal_fts WHERE rowid IN '
                     '(SELECT id FROM lifestyle_days WHERE user_id = ?) OR user_id = ?', (user_id, user_id))
        conn.execute(
            'INSERT INTO journal_fts (rowid, journal, user_id, date) '
            'SELECT id, journal, user_id, date FROM lifestyle_days '
            "WHERE user_id = ? AND TRIM(COALESCE(journal, '')) != ''", (user_id,))
    conn.commit()


# --- noticing patterns, with SQL --------------------------------------------------

def _weekdays_back(today, count):
    day = _date.fromisoformat(today)
    found = []
    while len(found) < count:
        if day.weekday() < 5:
            found.append(day.isoformat())
        day -= _timedelta(days=1)
    return found


_WEEKDAY_NAMES = ('Mondays', 'Tuesdays', 'Wednesdays', 'Thursdays', 'Fridays', 'Saturdays', 'Sundays')


def detect_patterns(conn, user_id, today=None):
    """Suggest memories from repetition in the logs. No model call. Returns new ids.

    Two patterns, both cheap and both easy to check by looking at the log:
    the same food at breakfast or lunch on most of the last seven weekdays, and
    the weekdays someone has trained on in at least three of the last four weeks.
    Each carries its dates as evidence. A pattern the person dismissed is never
    suggested again, because its fingerprint is still on the dismissed row.
    """
    today = today or _date.today().isoformat()
    created = []
    days = _weekdays_back(today, PATTERN_WINDOW)
    marks = ','.join('?' for _ in days)

    for meal in ('breakfast', 'lunch'):
        rows = conn.execute(
            'SELECT fe.food_id, foods.name, COUNT(DISTINCT fe.date) AS days, '
            '       GROUP_CONCAT(DISTINCT fe.date) AS dates '
            'FROM food_entries fe JOIN foods ON foods.id = fe.food_id '
            f'WHERE fe.user_id = ? AND fe.meal = ? AND fe.date IN ({marks}) '
            'GROUP BY fe.food_id HAVING COUNT(DISTINCT fe.date) >= ? '
            'ORDER BY days DESC LIMIT 3',
            (user_id, meal, *days, PATTERN_MIN_DAYS),
        ).fetchall()
        for row in rows:
            dates = sorted((row['dates'] or '').split(','))
            memory_id, effect = add(
                conn, user_id, f'Usually has {row["name"]} for {meal} on weekdays.',
                kind='routine', source='inferred', status='suggested',
                evidence=(f'Logged at {meal} on {row["days"]} of the last {PATTERN_WINDOW} '
                          f'weekdays: {", ".join(dates)}.'),
                confidence=round(row['days'] / PATTERN_WINDOW, 2),
                key=f'pattern:meal:{meal}:food:{row["food_id"]}', commit=False,
            )
            if effect and effect.get('created'):
                created.append(memory_id)

    start = (_date.fromisoformat(today) - _timedelta(days=27)).isoformat()
    sessions = conn.execute(
        'SELECT DISTINCT date FROM workout_sessions WHERE user_id = ? AND date BETWEEN ? AND ?',
        (user_id, start, today),
    ).fetchall()
    by_weekday = {}
    for row in sessions:
        try:
            weekday = _date.fromisoformat(row['date']).weekday()
        except (TypeError, ValueError):
            continue
        by_weekday.setdefault(weekday, []).append(row['date'])
    regular = sorted(day for day, dates in by_weekday.items() if len(dates) >= 3)
    if regular:
        names = [_WEEKDAY_NAMES[day] for day in regular]
        spoken = names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]
        evidence_dates = sorted(date for day in regular for date in by_weekday[day])
        memory_id, effect = add(
            conn, user_id, f'Usually trains on {spoken}.',
            kind='routine', source='inferred', status='suggested',
            evidence=f'Trained on these days in the last four weeks: {", ".join(evidence_dates)}.',
            confidence=0.75, key='pattern:train:' + '-'.join(str(day) for day in regular),
            commit=False,
        )
        if effect and effect.get('created'):
            created.append(memory_id)

    conn.commit()
    return created


# --- noticing from a conversation, with one cheap call ------------------------------

EXTRACTION_INSTRUCTIONS = """\
You read a finished conversation between a person and Pulse, the assistant in \
their personal tracking app, and suggest what is worth remembering for future \
conversations. The person reviews every suggestion before it is used.

Suggest at most three, and only durable things the person said about \
themselves: food preferences and dietary rules, dislikes, regular routines \
(when they train, what they usually eat), facts about their life that change \
what to log or suggest (equipment, schedule, an injury they mention as \
ongoing), and the reason behind a goal.

Never suggest: one-off events ("had pizza today"), anything Pulse said that \
the person did not confirm, anything about other people, anything already in \
the existing list, or numbers that belong in their logs.

Write each as one short sentence about the person without their name, e.g. \
"Vegetarian; eats eggs but not fish." Quote their own words as evidence. If \
nothing qualifies, return an empty list - that is the usual answer."""

EXTRACTION_TOOL = {
    'type': 'function',
    'name': 'suggest_memories',
    'description': 'Return the memories worth suggesting, possibly none.',
    'strict': True,
    'parameters': {
        'type': 'object',
        'properties': {
            'memories': {
                'type': 'array',
                'items': {
                    'type': 'object',
                    'properties': {
                        'kind': {'type': 'string', 'enum': list(KINDS)},
                        'text': {'type': 'string', 'description': 'One short sentence.'},
                        'evidence': {'type': 'string', 'description': "The person's own words."},
                        'confidence': {'type': 'number', 'description': '0 to 1.'},
                    },
                    'required': ['kind', 'text', 'evidence', 'confidence'],
                    'additionalProperties': False,
                },
            },
        },
        'required': ['memories'],
        'additionalProperties': False,
    },
}

#: How much transcript an extraction reads. A conversation longer than this is
#: read from its end, where the corrections and the settled facts are.
TRANSCRIPT_MAX_CHARS = 6000
MESSAGE_MAX_CHARS = 500


def _transcript(conn, conversation_id):
    rows = conn.execute(
        'SELECT role, content FROM ai_messages WHERE conversation_id = ? ORDER BY id',
        (conversation_id,),
    ).fetchall()
    turns = []
    for row in rows:
        try:
            content = json.loads(row['content'])
        except ValueError:
            content = row['content']
        if not isinstance(content, str):
            continue
        text = ' '.join(_TAG.sub('', content).split())
        if text and row['role'] in ('user', 'assistant'):
            turns.append((row['role'], text[:MESSAGE_MAX_CHARS]))
    return turns


def _evidence_holds(evidence, said):
    """Whether most of the quoted evidence's words are in what the person said.

    The model is told to quote; this checks it did, roughly. A suggestion whose
    "evidence" the person never said is a guess dressed as a quote.
    """
    words = [word for word in _WORD.findall((evidence or '').lower()) if len(word) > 2]
    if not words:
        return False
    present = sum(1 for word in words if word in said)
    return present / len(words) >= 0.6


def extract_from_conversation(conn, user_id, conversation_id, client=None):
    """Read one finished conversation and suggest up to three memories.

    One extraction-model call, recorded in ai_usage as feature 'memory' and
    refused when the person is over budget. Returns the ids of new suggestions,
    or [] - including when the conversation was too short to be worth a call,
    which is most of them.

    The scan is claimed in ai_memory_scans *before* the call, so two workers
    passing over the same conversation pay for it once.
    """
    owner = conn.execute('SELECT user_id FROM ai_conversations WHERE id = ?',
                         (conversation_id,)).fetchone()
    if owner is None or owner['user_id'] != user_id:
        return []

    claimed = conn.execute(
        'INSERT OR IGNORE INTO ai_memory_scans (conversation_id, user_id) VALUES (?, ?)',
        (conversation_id, user_id),
    ).rowcount
    conn.commit()
    if not claimed:
        return []

    turns = _transcript(conn, conversation_id)
    said_lines = [text for role, text in turns if role == 'user']
    if len(said_lines) < MIN_USER_MESSAGES or sum(len(text) for text in said_lines) < MIN_USER_CHARS:
        return []

    allowed, _ = usage.check_budget(conn, user_id)
    if not allowed:
        # Not a scan: release the claim so it is read once there is budget.
        conn.execute('DELETE FROM ai_memory_scans WHERE conversation_id = ?', (conversation_id,))
        conn.commit()
        return []

    if client is None:
        from . import agent
        try:
            client = agent.build_client()
        except agent.AssistantUnavailable:
            conn.execute('DELETE FROM ai_memory_scans WHERE conversation_id = ?', (conversation_id,))
            conn.commit()
            return []

    lines, size = [], 0
    for role, text in reversed(turns):
        line = f'{"Person" if role == "user" else "Pulse"}: {text}'
        if size + len(line) > TRANSCRIPT_MAX_CHARS:
            break
        lines.append(line)
        size += len(line)
    transcript = '\n'.join(reversed(lines))

    known = conn.execute(
        "SELECT text FROM ai_memories WHERE user_id = ? AND archived = 0 "
        'ORDER BY id DESC LIMIT 40',
        (user_id,),
    ).fetchall()
    existing = '\n'.join(f'- {row["text"]}' for row in known) or '(none)'

    model = config.EXTRACTION_MODEL
    try:
        response = client.responses.create(
            model=model,
            instructions=EXTRACTION_INSTRUCTIONS,
            input=[{'role': 'user', 'content': (
                f'Already remembered or dismissed:\n{existing}\n\nConversation:\n{transcript}'
            )}],
            tools=[EXTRACTION_TOOL],
            tool_choice='required',
            max_output_tokens=400,
            store=False,
        )
    except Exception as error:  # noqa: BLE001 - provider errors are not a fixed class
        usage.record(conn, user_id, 'memory', model, ok=False, error=error)
        conn.execute('DELETE FROM ai_memory_scans WHERE conversation_id = ?', (conversation_id,))
        conn.commit()
        return []

    from .agent import _usage_from
    usage.record(conn, user_id, 'memory', model, _usage_from(response))

    call = next((item for item in (getattr(response, 'output', None) or [])
                 if getattr(item, 'type', None) == 'function_call'), None)
    try:
        proposed = (json.loads(getattr(call, 'arguments', '') or '{}').get('memories') or []) if call else []
    except (ValueError, AttributeError):
        proposed = []

    said = ' '.join(said_lines).lower()
    created = []
    for item in proposed:
        if len(created) >= MAX_SUGGESTIONS:
            break
        if not isinstance(item, dict) or not _evidence_holds(item.get('evidence'), said):
            continue
        try:
            confidence = max(0.0, min(1.0, float(item.get('confidence') or 0)))
            memory_id, effect = add(
                conn, user_id, item.get('text'), kind=item.get('kind'),
                source='inferred', status='suggested',
                evidence=f'"{str(item.get("evidence") or "").strip()}"',
                confidence=round(confidence, 2), commit=False,
            )
        except MemoryInvalid:
            continue
        if effect and effect.get('created'):
            created.append(memory_id)

    conn.execute('UPDATE ai_memory_scans SET proposed = ? WHERE conversation_id = ?',
                 (len(created), conversation_id))
    conn.commit()
    return created


def pending_conversations(conn, user_id, now=None, limit=2):
    """Finished conversations not yet read for memories, newest first.

    Finished means closed by "New chat", or idle past the resume window. Only
    the last two weeks, so the first sweep after this ships reads a little
    rather than a whole history.
    """
    now = now or _datetime.now(_timezone.utc).replace(tzinfo=None)
    idle_before = (now - _timedelta(hours=CONVERSATION_IDLE_HOURS)).strftime('%Y-%m-%d %H:%M:%S')
    since = (now - _timedelta(days=SCAN_LOOKBACK_DAYS)).strftime('%Y-%m-%d %H:%M:%S')
    rows = conn.execute(
        'SELECT c.id FROM ai_conversations c '
        'LEFT JOIN ai_memory_scans s ON s.conversation_id = c.id '
        'WHERE c.user_id = ? AND s.conversation_id IS NULL AND c.updated_at >= ? '
        "AND (c.status = 'closed' OR c.updated_at < ?) "
        'ORDER BY c.updated_at DESC LIMIT ?',
        (user_id, since, idle_before, limit),
    ).fetchall()
    return [row['id'] for row in rows]


def sweep(conn, user_id, today=None, client=None, limit=2):
    """Everything memory does in the background for one person. Returns new ids.

    Patterns first (free), then at most `limit` finished conversations.
    """
    created = detect_patterns(conn, user_id, today)
    for conversation_id in pending_conversations(conn, user_id, limit=limit):
        created += extract_from_conversation(conn, user_id, conversation_id, client=client)
    return created
