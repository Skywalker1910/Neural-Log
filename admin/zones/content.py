"""Content: the shared core survey, the questions everyone answers.

Editing it used to hang off the admin bit inside the main app's survey API.
The main app now refuses core edits outright; this is the one place they
happen. Validation is survey_api._clean, the same as for personal questions.
Deleting archives (habit_completions still reference the row), and needs a
fresh code because it changes everyone's evening survey at once.
"""
from uuid import uuid4

from flask import jsonify, request

import habits as habits_store
import survey_api
from admin import auth
from admin.server import db


def _payload(row):
    item = habits_store.habit_payload(row)
    item['db_id'] = row['id']
    item['position'] = row['position']
    return item


def _core_row(conn, question_id):
    return conn.execute('SELECT * FROM habits WHERE id = ? AND is_core = 1 AND archived = 0',
                        (question_id,)).fetchone()


def register(app):

    @app.route('/api/admin/survey/core')
    @auth.admin_required
    def admin_core_survey():
        conn = db()
        try:
            rows = conn.execute('SELECT * FROM habits WHERE is_core = 1 AND archived = 0 '
                                'ORDER BY position, id').fetchall()
        finally:
            conn.close()
        return jsonify({'questions': [_payload(row) for row in rows], 'types': list(survey_api.SURVEY_TYPES)})

    @app.route('/api/admin/survey/core', methods=['POST'])
    @auth.admin_required
    def admin_core_add():
        fields, error = survey_api._clean(request.get_json(silent=True) or {})
        if error:
            return jsonify({'success': False, 'error': error, 'message': error}), 400
        conn = db()
        try:
            last = conn.execute('SELECT MAX(position) FROM habits WHERE archived = 0 AND is_core = 1').fetchone()[0]
            cursor = conn.execute(
                'INSERT INTO habits (user_id, group_id, is_core, slug, name, type, icon, weight, options, '
                'position, archived) VALUES (NULL, NULL, 1, ?, ?, ?, ?, ?, ?, ?, 0)',
                (str(uuid4()), fields['name'], fields['type'], fields['icon'], fields['weight'],
                 fields['options'], (last or 0) + 1))
            conn.commit()
            row = conn.execute('SELECT * FROM habits WHERE id = ?', (cursor.lastrowid,)).fetchone()
        finally:
            conn.close()
        return jsonify(_payload(row)), 201

    @app.route('/api/admin/survey/core/<int:question_id>', methods=['PUT'])
    @auth.admin_required
    def admin_core_edit(question_id):
        conn = db()
        try:
            row = _core_row(conn, question_id)
            if row is None:
                return jsonify({'success': False, 'message': 'Not a core question.'}), 404
            fields, error = survey_api._clean(request.get_json(silent=True) or {}, row)
            if error:
                return jsonify({'success': False, 'error': error, 'message': error}), 400
            conn.execute('UPDATE habits SET name = ?, type = ?, icon = ?, weight = ?, options = ? WHERE id = ?',
                         (fields['name'], fields['type'], fields['icon'], fields['weight'], fields['options'],
                          question_id))
            conn.commit()
            row = conn.execute('SELECT * FROM habits WHERE id = ?', (question_id,)).fetchone()
        finally:
            conn.close()
        return jsonify(_payload(row))

    @app.route('/api/admin/survey/core/<int:question_id>', methods=['DELETE'])
    @auth.confirm_required
    def admin_core_archive(question_id):
        conn = db()
        try:
            if _core_row(conn, question_id) is None:
                return jsonify({'success': False, 'message': 'Not a core question.'}), 404
            conn.execute('UPDATE habits SET archived = 1 WHERE id = ?', (question_id,))
            conn.commit()
        finally:
            conn.close()
        return jsonify({'success': True})
