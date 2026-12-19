# FlowGuard web image (Week 11, report 7): Django under gunicorn, static files
# served by WhiteNoise. Started with the database by `docker compose up`.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore

WORKDIR /app

# Dependencies first: this layer is rebuilt only when requirements.txt changes.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .
# Static files are collected once, into the image. collectstatic reads the
# settings but never the database; it needs a secret key only to load them,
# so it gets a throwaway one that is not kept in the image.
RUN DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(50))')" \
    python manage.py collectstatic --noinput

# The code stays owned by root: the server can read it, not change it.
RUN useradd --system --uid 10001 --no-create-home flowguard
USER flowguard
EXPOSE 8000

# docker/entrypoint.sh migrates and seeds, then runs the command below.
# One process with 4 threads: the login throttle counts attempts in process
# memory, so a second process would double the allowed attempts per minute.
ENTRYPOINT ["sh", "/app/docker/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", \
     "--access-logfile", "-", "--no-control-socket"]
