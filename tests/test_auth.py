"""Week 2 authentication tests. TC numbers refer to section 6.2 of the SDLC report."""

from datetime import timedelta

import pytest
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.tokens import AccessToken

from .conftest import PASSWORD, login

pytestmark = pytest.mark.django_db

ME = "/api/me/"
REFRESH = "/api/auth/token/refresh/"


def bearer(token: str) -> dict:
    return {"HTTP_AUTHORIZATION": f"Bearer {token}"}


# --- Login (FR1) ------------------------------------------------------------


def test_tc01_login_with_valid_credentials_returns_both_tokens(api_client, employee):
    response = login(api_client, "alice")

    assert response.status_code == 200
    assert set(response.data) == {"access", "refresh"}


def test_tc02_login_with_wrong_password_returns_401(api_client, employee):
    response = login(api_client, "alice", "not-the-password")

    assert response.status_code == 401
    assert "access" not in response.data


def test_login_with_unknown_user_returns_same_401_as_wrong_password(api_client, employee):
    wrong_password = login(api_client, "alice", "nope")
    unknown_user = login(api_client, "nobody", "nope")

    # Same status and message, so the endpoint does not reveal which usernames exist.
    assert unknown_user.status_code == wrong_password.status_code == 401
    assert unknown_user.data == wrong_password.data


def test_inactive_user_cannot_log_in(api_client, employee):
    employee.is_active = False
    employee.save()

    assert login(api_client, "alice").status_code == 401


# --- Deny by default (NFR2) -------------------------------------------------


def test_me_returns_profile_team_and_roles(api_client, employee):
    access = login(api_client, "alice").data["access"]

    response = api_client.get(ME, **bearer(access))

    assert response.status_code == 200
    assert response.data["username"] == "alice"
    assert response.data["team"] == {"id": employee.team.id, "name": "Engineering"}
    assert response.data["roles"] == ["EMPLOYEE"]
    assert "password" not in response.data


# --- Token properties (NFR1) ------------------------------------------------


def test_access_token_lifetime_is_15_minutes(api_client, employee):
    access = AccessToken(login(api_client, "alice").data["access"])

    assert access["exp"] - access["iat"] == 15 * 60


def test_refresh_returns_new_access_token(api_client, employee):
    tokens = login(api_client, "alice").data

    response = api_client.post(REFRESH, {"refresh": tokens["refresh"]}, format="json")

    assert response.status_code == 200
    new_access = response.data["access"]
    assert api_client.get(ME, **bearer(new_access)).status_code == 200


def test_refresh_token_cannot_be_used_as_access_token(api_client, employee):
    refresh = login(api_client, "alice").data["refresh"]

    assert api_client.get(ME, **bearer(refresh)).status_code == 401


def test_tampered_token_is_rejected(api_client, employee):
    access = login(api_client, "alice").data["access"]
    header, payload, signature = access.split(".")
    # Flip one character of the payload; the signature no longer matches.
    flipped = payload[:-1] + ("A" if payload[-1] != "A" else "B")

    response = api_client.get(ME, **bearer(f"{header}.{flipped}.{signature}"))

    assert response.status_code == 401


def test_expired_access_token_is_rejected(api_client, employee):
    token = AccessToken.for_user(employee)
    token.set_exp(lifetime=-timedelta(seconds=1))

    assert api_client.get(ME, **bearer(str(token))).status_code == 401


def test_token_stops_working_when_user_is_deactivated(api_client, employee):
    access = login(api_client, "alice").data["access"]
    employee.is_active = False
    employee.save()

    assert api_client.get(ME, **bearer(access)).status_code == 401


# --- Brute-force brake ------------------------------------------------------


def test_login_is_throttled_after_ten_attempts_per_minute(api_client, employee, monkeypatch):
    # Pin the default: LOGIN_THROTTLE_RATE in the environment must not change what this tests.
    monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "login", "10/min")
    for _ in range(10):
        assert login(api_client, "alice", "wrong").status_code == 401

    # 11th attempt is refused even with the right password.
    assert login(api_client, "alice", PASSWORD).status_code == 429
