from types import SimpleNamespace
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from app.api.deps import get_client_ip
from app.config import Settings, validate_startup_settings


def _fake_request(client_host: str, xff: str | None = None):
    headers = {}
    if xff is not None:
        headers["x-forwarded-for"] = xff
    return SimpleNamespace(
        client=SimpleNamespace(host=client_host),
        headers=headers,
    )


def test_client_ip_ignores_xff_when_hops_zero() -> None:
    req = _fake_request("10.0.0.9", xff="9.9.9.9, 203.0.113.5")
    with patch("app.api.deps.get_settings", return_value=Settings(TRUSTED_PROXY_HOPS=0)):
        assert get_client_ip(req) == "10.0.0.9"


def test_client_ip_picks_rightmost_trusted_hop_never_spoofed_leftmost() -> None:
    req1 = _fake_request("10.0.0.9", xff="9.9.9.9, 203.0.113.5")
    with patch("app.api.deps.get_settings", return_value=Settings(TRUSTED_PROXY_HOPS=1)):
        assert get_client_ip(req1) == "203.0.113.5"

    req2 = _fake_request("10.0.0.9", xff="9.9.9.9, 198.51.100.7, 10.1.0.2")
    with patch("app.api.deps.get_settings", return_value=Settings(TRUSTED_PROXY_HOPS=2)):
        assert get_client_ip(req2) == "198.51.100.7"


def test_client_ip_falls_back_on_malformed_or_short_xff() -> None:
    with patch("app.api.deps.get_settings", return_value=Settings(TRUSTED_PROXY_HOPS=2)):
        assert get_client_ip(_fake_request("10.0.0.9", xff="203.0.113.5")) == "10.0.0.9"
        assert get_client_ip(_fake_request("10.0.0.9", xff="not-an-ip, 10.1.0.2")) == "10.0.0.9"
        assert get_client_ip(_fake_request("10.0.0.9", xff=None)) == "10.0.0.9"


def test_trusted_proxy_hops_validation() -> None:
    for bad in (-1, True):
        with pytest.raises(ValidationError):
            Settings(TRUSTED_PROXY_HOPS=bad)


def test_mcp_allowed_hosts_expands_with_and_without_port() -> None:
    s = Settings(MCP_ALLOWED_HOSTS="twiggy.onrender.com, [::1], localhost:*")
    assert s.mcp_allowed_hosts_list == [
        "twiggy.onrender.com",
        "twiggy.onrender.com:*",
        "[::1]",
        "[::1]:*",
        "localhost",
        "localhost:*",
    ]


def test_prod_startup_guards_and_no_groq_key_required() -> None:
    # Development works with empty GROQ_API_KEY
    dev = Settings(APP_ENV="development", GROQ_API_KEY="", MONGODB_URI="")
    validate_startup_settings(dev)

    # Production works with Atlas URI and empty GROQ_API_KEY, and enforces secure cookies
    prod_ok = Settings(
        APP_ENV="production",
        GROQ_API_KEY="",
        MONGODB_URI="mongodb+srv://user:pass@cluster0.example.mongodb.net/twiggy",
    )
    validate_startup_settings(prod_ok)
    assert prod_ok.cookie_secure_effective is True

    # Production fails loudly on missing or localhost MONGODB_URI without echoing URI/credentials
    secret_pw = "ULTRA_SECRET_DB_PASS_123"
    for bad_uri in (
        "",
        f"mongodb://admin:{secret_pw}@localhost:27018/twiggy?replicaSet=rs0",
        f"mongodb://admin:{secret_pw}@127.0.0.1:27018/twiggy?replicaSet=rs0",
        f"mongodb://admin:{secret_pw}@[::1]:27018/twiggy?replicaSet=rs0",
        f"mongodb://admin:{secret_pw}@0.0.0.0:27018/twiggy",
    ):
        s_bad = Settings(APP_ENV="production", MONGODB_URI=bad_uri, GROQ_API_KEY="")
        with pytest.raises(RuntimeError) as exc:
            validate_startup_settings(s_bad)
        assert secret_pw not in str(exc.value)
        assert "mongodb://" not in str(exc.value)
