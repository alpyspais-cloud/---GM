"""Конфигурация Gunicorn для НЦИС-КВЭ.

Запуск из каталога проекта:
    .venv/bin/gunicorn -c deploy/gunicorn.conf.py config.wsgi:application
"""
import os

bind = os.environ.get('GUNICORN_BIND', '127.0.0.1:8000')
workers = int(os.environ.get('GUNICORN_WORKERS', '2'))
threads = int(os.environ.get('GUNICORN_THREADS', '2'))
worker_class = 'gthread'
timeout = int(os.environ.get('GUNICORN_TIMEOUT', '60'))
graceful_timeout = 30
keepalive = 5
max_requests = 1000
max_requests_jitter = 100

accesslog = '-'
errorlog = '-'
loglevel = os.environ.get('GUNICORN_LOG_LEVEL', 'info')
capture_output = True
forwarded_allow_ips = '127.0.0.1'
proxy_allow_ips = '127.0.0.1'
