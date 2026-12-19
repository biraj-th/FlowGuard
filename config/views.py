"""The demo client (Week 12; SDLC report 5.2 and 7): frontend/index.html,
served at the site root.

The page's script and style are inline (report 5.1: a single file), so the
Content-Security-Policy allows exactly those two blocks by their SHA-256
hash and nothing else: an injected <script>, a script from another site or
a request to another site would all be refused by the browser.
"""

import base64
import hashlib
import re

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.http import require_safe

CLIENT = settings.BASE_DIR / "frontend" / "index.html"


def _hash(block: str) -> str:
    return "'sha256-" + base64.b64encode(hashlib.sha256(block.encode()).digest()).decode() + "'"


@require_safe
def demo_client(request):
    html = CLIENT.read_text(encoding="utf-8")
    script, style = (re.search(rf"<{tag}>(.*?)</{tag}>", html, re.DOTALL)[1] for tag in ("script", "style"))
    response = HttpResponse(html)
    response["Content-Security-Policy"] = (
        f"default-src 'none'; script-src {_hash(script)}; style-src {_hash(style)}; connect-src 'self'; "
        "img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )
    return response
