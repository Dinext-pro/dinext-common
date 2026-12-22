"""Gunicorn defaults for the local Bench web workers."""

workers = 8
worker_class = "gevent"
worker_connections = 50
timeout = 120
keepalive = 0
