"""Deployment (Week 11, report 7): what the Docker image relies on, tested
without Docker. With DEBUG off, as in the container: static files are served
(week10_bugs FIND-01), the deploy check is clean behind HTTPS, a weak secret
key stops the project, and errors reach the console. Plus the files that run
inside Linux containers keep LF line endings on a Windows checkout."""

import re

import pytest
import yaml
from django.conf import settings
from django.core.management import call_command

from config import views

from .conftest import STRONG_KEY, run_python

pytestmark = pytest.mark.django_db

def test_swagger_ui_and_admin_styles_are_served_with_debug_off(client, settings, tmp_path):
    """The Week 10 carry-over: under gunicorn nothing served /static/, so
    /api/docs/ was a page without its JavaScript. collectstatic as in the
    Dockerfile, then every file the page and the admin load must answer 200."""
    settings.STATIC_ROOT = tmp_path
    call_command("collectstatic", interactive=False, verbosity=0)
    assert not settings.DEBUG

    def get(path, **headers):
        response = client.get(path, headers=headers)
        response.close()  # WhiteNoise streams an open file
        return response

    page = get("/api/docs/").content.decode()
    assets = re.findall(r'(?:src|href)="(/static/[^"]+)"', page) + ["/static/admin/css/base.css"]

    assert len(assets) == 5
    assert {a: get(a).status_code for a in assets} == dict.fromkeys(assets, 200)
    bundle = next(a for a in assets if a.endswith("swagger-ui-bundle.js"))
    assert get(bundle, accept_encoding="gzip")["Content-Encoding"] == "gzip"


@pytest.mark.parametrize(("https", "warnings"), [
    ("True", set()),
    # Plain HTTP on localhost (docker compose up): no HTTPS redirect, HSTS or
    # secure cookies, by design. Anything beyond these four is a regression.
    ("False", {"security.W004", "security.W008", "security.W012", "security.W016"}),
])
def test_deploy_check(https, warnings):
    """`manage.py check --deploy` with the container's settings (DEBUG off)."""
    result = run_python("manage.py", "check", "--deploy", DJANGO_HTTPS=https)

    assert result.returncode == 0, result.stderr
    assert set(re.findall(r"\((security\.\w+)\)", result.stderr)) == warnings


@pytest.mark.parametrize("key", ["", "replace-me-with-a-long-random-string", STRONG_KEY[:49]])
def test_a_weak_secret_key_stops_the_project_with_debug_off(key):
    """The key signs every JWT; .env.example's placeholder would let anyone
    who read it mint an admin token."""
    result = run_python("-c", "import django; django.setup()", DJANGO_SECRET_KEY=key)

    assert result.returncode == 1  # a 50-character key passes: test_deploy_check
    assert "DJANGO_SECRET_KEY must be a random string of at least 50 characters" in result.stderr


def test_server_errors_reach_the_console_with_debug_off():
    """Django prints errors only when DEBUG is on by default, so a 500 under
    gunicorn left no trace in `docker compose logs web`."""
    result = run_python("-c", "import django, logging; django.setup();"
                    "logging.getLogger('django.request').error('Internal Server Error: /api/x/')")

    assert "Internal Server Error: /api/x/" in result.stderr


def test_container_files_keep_unix_line_endings():
    """A Windows checkout can turn LF into CRLF; the container's shell then
    fails on "set -e\\r" (.gitattributes prevents it; this catches a copy
    made some other way)."""
    files = [settings.BASE_DIR / "Dockerfile", *(settings.BASE_DIR / "docker").rglob("*.*")]

    assert len(files) == 3
    assert [f.name for f in files if b"\r" in f.read_bytes()] == []


def test_image_runs_one_process_as_a_non_root_user():
    """One gunicorn process: the login throttle counts attempts in process
    memory, so two processes would allow 20 attempts a minute, not 10."""
    dockerfile = (settings.BASE_DIR / "Dockerfile").read_text()

    assert re.findall(r"^USER (\S+)$", dockerfile, re.MULTILINE) == ["flowguard"]
    assert '"--workers", "1",' in dockerfile


def test_compose_keeps_the_database_private_and_debug_off():
    compose = yaml.safe_load((settings.BASE_DIR / "docker-compose.yml").read_text())
    db, web = compose["services"]["db"], compose["services"]["web"]

    assert "ports" not in db  # reachable from the web container only
    assert web["ports"] == ["127.0.0.1:${WEB_PORT:-8000}:8000"]  # this computer only
    assert web["environment"]["DJANGO_DEBUG"] == "False"


def test_the_image_lets_in_the_demo_client():
    """.dockerignore denies everything not listed: without this line the site
    root is a 500 in the container and fine everywhere else (Week 12)."""
    allowed = (settings.BASE_DIR / ".dockerignore").read_text().splitlines()

    assert "!" + views.CLIENT.relative_to(settings.BASE_DIR).as_posix() in allowed
