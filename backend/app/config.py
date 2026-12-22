from functools import lru_cache
import math
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Resolve the project-root .env relative to this file (backend/app/config.py -> repo root/.env)
ROOT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

# Canonical domain vocabularies
CANONICAL_CITIES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "mumbai": "Mumbai",
    "delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "chennai": "Chennai",
    "pune": "Pune",
}
CANONICAL_DIETS: tuple[str, ...] = ("veg", "jain", "eggetarian", "nonveg")
CANONICAL_ALLERGENS: tuple[str, ...] = (
    "peanut",
    "tree_nut",
    "dairy",
    "gluten",
    "soy",
    "egg",
    "shellfish",
    "fish",
)

_LOCAL_DB_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]", "0.0.0.0"}


def _collapse_spaces(value: str) -> str:
    return " ".join(value.strip().split())


def normalize_city(raw: str) -> str:
    if not isinstance(raw, str):
        raise ValueError("City must be a string")
    key = _collapse_spaces(raw).lower()
    if key not in CANONICAL_CITIES:
        raise ValueError("Unknown city")
    return CANONICAL_CITIES[key]


def normalize_diet(raw: str) -> str:
    if not isinstance(raw, str):
        raise ValueError("Diet must be a string")
    key = _collapse_spaces(raw).lower()
    if key not in CANONICAL_DIETS:
        raise ValueError("Unknown diet")
    return key


def normalize_allergens(raw: list[str]) -> list[str]:
    if not isinstance(raw, list):
        raise ValueError("Allergens must be a list of strings")
    result: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            raise ValueError("Each allergen must be a string")
        key = _collapse_spaces(item).lower()
        if key not in CANONICAL_ALLERGENS:
            raise ValueError("Unknown allergen")
        if key not in seen:
            seen.add(key)
            result.append(key)
    return result


def _extract_mongo_hosts(uri: str) -> list[str]:
    """Extract hostnames from mongodb:// or mongodb+srv:// without exposing credentials."""
    parsed = urlsplit(uri)
    authority = parsed.netloc
    if "@" in authority:
        authority = authority.rsplit("@", 1)[1]
    hosts: list[str] = []
    for part in authority.split(","):
        token = part.strip()
        if not token:
            continue
        if token.startswith("["):
            host = token.split("]", 1)[0] + "]"
        else:
            host = token.split(":", 1)[0]
        hosts.append(host.lower())
    return hosts


def _expand_allowed_hosts(raw: str) -> list[str]:
    """Expand each hostname so both bare host and host:* are allowed (preserving IPv6 brackets)."""
    expanded: list[str] = []
    seen: set[str] = set()
    for entry in raw.split(","):
        item = entry.strip()
        if not item:
            continue
        if item.endswith(":*"):
            bare = item[:-2]
            candidates = [bare, item] if bare else [item]
        else:
            candidates = [item, f"{item}:*"]
        for cand in candidates:
            if cand not in seen:
                seen.add(cand)
                expanded.append(cand)
    return expanded


class Settings(BaseSettings):
    """Application settings loaded from environment variables and root .env."""

    model_config = SettingsConfigDict(
        env_file=ROOT_ENV_FILE,
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Database (local rs0 replica set in dev; Atlas/hosted in deploy)
    MONGODB_URI: str = ""
    MONGODB_DB_NAME: str = "twiggy_genie"
    TEST_DB_NAME: str = ""

    # LLM / Groq Free Plan (Phase 5; optional at startup)
    GROQ_API_KEY: str = ""
    GROQ_PRIMARY_MODEL: str = ""
    GROQ_FALLBACK_MODELS: str = ""

    # Simulation & Feature Flags
    CHECK_OPENING_HOURS: bool = False
    SIM_SPEED: float = 1.0

    # App & Security
    APP_ENV: Literal["development", "production", "test"] = "development"
    COOKIE_SECURE: bool | None = None
    CORS_ORIGINS: str = "http://localhost:5173"
    PUBLIC_BASE_URL: str = "http://localhost:8000"
    MCP_SERVER_URL: str = "http://127.0.0.1:8000/mcp"
    MCP_ALLOWED_HOSTS: str = "127.0.0.1,localhost,[::1]"
    TRUSTED_PROXY_HOPS: int = 0

    # Lifetimes & Limits (Proposed defaults from docs/ARCHITECTURE.md)
    SESSION_TTL_HOURS: int = 168
    MCP_TOKEN_TTL_DAYS: int = 30
    EVAL_TOKEN_TTL_HOURS: int = 24
    CONFIRMATION_TTL_SECONDS: int = 300
    HIGH_VALUE_THRESHOLD: int = 2000
    MAX_AGENT_STEPS: int = 6
    RATE_LIMIT_LOGIN_PER_MIN: int = 10
    RATE_LIMIT_SIGNUP_PER_MIN: int = 10
    RATE_LIMIT_EVAL_PER_MIN: int = 60
    RATE_LIMIT_CHAT_PER_MIN: int = 20

    @field_validator("SIM_SPEED")
    @classmethod
    def _validate_sim_speed(cls, v: float) -> float:
        if isinstance(v, bool) or not math.isfinite(v) or v <= 0:
            raise ValueError("SIM_SPEED must be a finite number greater than 0")
        return float(v)

    @field_validator("TRUSTED_PROXY_HOPS", mode="before")
    @classmethod
    def _validate_trusted_proxy_hops(cls, v: object) -> int:
        if isinstance(v, bool):
            raise ValueError("TRUSTED_PROXY_HOPS must be an integer >= 0")
        if isinstance(v, str):
            v = v.strip()
            if not v or not v.lstrip("-").isdigit():
                raise ValueError("TRUSTED_PROXY_HOPS must be an integer >= 0")
            v = int(v)
        if not isinstance(v, int) or v < 0:
            raise ValueError("TRUSTED_PROXY_HOPS must be an integer >= 0")
        return v

    @property
    def cookie_secure_effective(self) -> bool:
        if self.COOKIE_SECURE is not None:
            return self.COOKIE_SECURE
        return self.APP_ENV == "production"

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def groq_fallback_models_list(self) -> list[str]:
        return [m.strip() for m in self.GROQ_FALLBACK_MODELS.split(",") if m.strip()]

    @property
    def mcp_allowed_hosts_list(self) -> list[str]:
        return _expand_allowed_hosts(self.MCP_ALLOWED_HOSTS)

    @property
    def effective_test_db_name(self) -> str:
        return self.TEST_DB_NAME.strip() or f"{self.MONGODB_DB_NAME}_test"


def validate_startup_settings(settings: Settings) -> None:
    """Fail fast in production if MONGODB_URI is missing or points to localhost.

    Never includes the raw URI or credentials in error messages.
    """
    if settings.APP_ENV != "production":
        return

    uri = settings.MONGODB_URI.strip()
    if not uri:
        raise RuntimeError(
            "Startup failed: MONGODB_URI must be set when APP_ENV=production."
        )

    hosts = _extract_mongo_hosts(uri)
    if not hosts:
        raise RuntimeError(
            "Startup failed: MONGODB_URI does not contain a valid host in production."
        )
    if any(h in _LOCAL_DB_HOSTS for h in hosts):
        raise RuntimeError(
            "Startup failed: MONGODB_URI cannot point to localhost when APP_ENV=production."
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
