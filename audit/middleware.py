"""
Who is acting, for audit entries written by signal handlers (Week 7).

Signal handlers (accounts/signals.py) receive the changed object, never the
request, so they cannot see who made the change. This middleware keeps the
current request in a context variable for the length of the request; the
handlers ask current_actor().
"""

from contextvars import ContextVar

_request = ContextVar("audit_request", default=None)


def current_actor():
    """The signed-in user of the request being handled, or None outside a
    request (seed_demo, createsuperuser, the shell) or when nobody is signed in.

    Read when the entry is written, not when the request arrives, so a user
    authenticated later by DRF (JWT) is seen too."""
    user = getattr(_request.get(), "user", None)
    return user if user is not None and user.is_authenticated else None


def audit_actor_middleware(get_response):
    def middleware(request):
        token = _request.set(request)
        try:
            return get_response(request)
        finally:
            _request.reset(token)

    return middleware
