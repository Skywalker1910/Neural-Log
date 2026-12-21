"""How the admin center is served: `gunicorn --config admin/gunicorn.conf.py admin.server:app`.

One small worker. The admin center has one user, and it runs none of the
background jobs - the app container's workers do those (gunicorn.conf.py), so
nothing here starts a thread.
"""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8001')}"
workers = 1
threads = 4
worker_class = 'gthread'
preload_app = True
timeout = 60
graceful_timeout = 30
accesslog = '-'
errorlog = '-'
loglevel = os.environ.get('LOG_LEVEL', 'info')
forwarded_allow_ips = '*'
access_log_format = 'admin %({x-forwarded-for}i)s %(m)s %(U)s %(s)s %(L)ss'
