"""Pulse: what the assistant costs, what it changes, and how each turn went.

Moved from assistant_api.py, whose reports (usage, action_log, traces) are
unchanged.
"""
from flask import jsonify, request

from admin import auth
from admin.server import db
from assistant import actions as action_log, traces, usage


def _number(name, default, low, high):
    try:
        return max(low, min(high, int(request.args.get(name, default))))
    except (TypeError, ValueError):
        return default


def register(app):

    @app.route('/api/admin/ai-usage')
    @auth.admin_required
    def admin_ai_usage():
        conn = db()
        try:
            return jsonify(usage.report(conn, _number('days', 30, 1, 365)))
        finally:
            conn.close()

    @app.route('/api/admin/ai-actions')
    @auth.admin_required
    def admin_ai_actions():
        conn = db()
        try:
            return jsonify(action_log.report(conn, _number('days', 30, 1, 365)))
        finally:
            conn.close()

    @app.route('/api/admin/pulse-traces')
    @auth.admin_required
    def admin_pulse_traces():
        conn = db()
        try:
            return jsonify(traces.report(conn, days=_number('days', 30, 1, 365), page=_number('page', 1, 1, 100000),
                                         per_page=_number('per_page', 25, 1, 100)))
        finally:
            conn.close()
