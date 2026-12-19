"""Week 12: the demo client at the site root, and the demonstration script."""

import base64
import hashlib
import io
import re
import shutil

import pytest
from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.urls import resolve

from config import views

from .conftest import run_python

CLIENT = settings.BASE_DIR / "frontend" / "index.html"
SOURCE = CLIENT.read_text(encoding="utf-8")


def csp_hash(block: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(block.encode()).digest()).decode() + "'"


def blocks(html: str, tag: str) -> list[str]:
    return re.findall(rf"<{tag}\b[^>]*>(.*?)</{tag}>", html, re.DOTALL)


def test_the_site_root_serves_the_client_with_a_strict_policy(client):
    response = client.get("/")
    html, policy = response.content.decode(), response["Content-Security-Policy"]

    assert (response.status_code, response["Content-Type"]) == (200, "text/html; charset=utf-8")
    assert "<title>FlowGuard</title>" in html
    # One inline script and one inline style, each allowed by its own hash
    # and nothing else: an injected <script> would not match.
    [script], [style] = blocks(html, "script"), blocks(html, "style")
    assert f"script-src {csp_hash(script)};" in policy
    assert f"style-src {csp_hash(style)};" in policy
    assert {"default-src 'none'", "connect-src 'self'", "frame-ancestors 'none'"} <= set(policy.split("; "))


def test_the_page_is_hashed_as_the_browser_reads_it(client, tmp_path, monkeypatch):
    """The HTML parser turns CRLF into LF before the browser hashes a block, so
    a Windows checkout with CRLF endings must still be served (and hashed)
    with LF, or the browser would refuse the page's own script."""
    copy = tmp_path / "index.html"
    copy.write_bytes(SOURCE.replace("\n", "\r\n").encode())
    monkeypatch.setattr(views, "CLIENT", copy)

    response = client.get("/")

    assert b"\r" not in response.content
    assert csp_hash(blocks(response.content.decode(), "script")[0]) in response["Content-Security-Policy"]


@pytest.mark.parametrize(("method", "status"), [("head", 200), ("post", 405), ("put", 405)])
def test_the_site_root_only_reads(client, method, status):
    assert getattr(client, method)("/").status_code == status


def test_the_page_never_parses_api_text_as_html_or_loads_other_sites():
    """The policy forbids inline handlers, inline styles and other origins, so
    the page must not rely on them; text from the API is set with textContent."""
    assert re.findall(r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(|new Function", SOURCE) == []
    assert re.findall(r"""\s(?:on[a-z]+|style)=["']""", SOURCE) == []
    assert re.findall(r"""(?:src|href)=["'](?:[a-z]+:|//)""", SOURCE) == []  # no other site, no javascript:
    assert re.findall(r"localStorage|sessionStorage|document\.cookie", SOURCE) == []  # tokens stay in memory


def test_every_path_the_page_calls_exists():
    paths = set(re.findall(r"""api\("(?:GET|POST)", [`"]([^`"?]+)""", SOURCE))

    assert len(paths) == 10
    for path in paths:
        resolve("/api/" + re.sub(r"\$\{[^}]+\}", "1", path))  # raises Resolver404 if the API moved


# --- scripts/demo.py --------------------------------------------------------------

DEMO_PASSWORD = "Demo-Script-Test-2026"


@pytest.fixture
def seeded_server(live_server):
    call_command("seed_demo", password=DEMO_PASSWORD, stdout=io.StringIO())
    return live_server


def test_the_demonstration_passes_end_to_end(seeded_server):
    """The Week 12 "done when": the whole demonstration, against a real server.
    Act 7 runs too when PostgreSQL and psql are there: it edits, deletes and
    restores rows in this test database, through psql as the script would."""
    db = connection.settings_dict
    tamper = connection.vendor == "postgresql" and shutil.which("psql")
    psql = f"psql -h {db['HOST'] or 'localhost'} -p {db['PORT'] or 5432} -U {db['USER']} -d {db['NAME']}"

    result = run_python(
        "scripts/demo.py", "--base-url", seeded_server.url, "--password", DEMO_PASSWORD,
        *(["--psql", psql] if tamper else ["--no-tamper"]),
        NO_PROXY="*", no_proxy="*", PGPASSWORD=db["PASSWORD"] or "",
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert re.search(r"(\d+) of \1 checks passed", result.stdout)
    assert "FAIL" not in result.stdout
    if tamper:
        assert "TC14 delete entry" in result.stdout


def test_the_demonstration_stops_on_a_wrong_password(seeded_server):
    result = run_python("scripts/demo.py", "--base-url", seeded_server.url, "--password", "not-it", "--no-tamper",
                        NO_PROXY="*", no_proxy="*")

    assert result.returncode == 1
    assert "Login as alice failed (HTTP 401)" in result.stderr
