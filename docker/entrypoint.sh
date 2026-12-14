#!/bin/sh
# Runs each time the web container starts (report 7): bring the database
# schema up to date, create the demo data, then replace this shell with the
# container's command (gunicorn by default) so it receives stop signals.
# Both steps are safe to repeat: migrate skips applied migrations and
# seed_demo creates only what is missing.
set -e

python manage.py migrate --noinput
python manage.py seed_demo
exec "$@"
