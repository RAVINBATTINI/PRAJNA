# Loaded automatically by gunicorn from the project folder
worker_class = "gthread"   # one slow reply no longer blocks everyone else
threads = 8
timeout = 120
