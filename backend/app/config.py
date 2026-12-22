from functools import lru_cache
from pathlib import Path
from typing import Literal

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

    # LLM / Groq Free Plan (Phase 5)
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
        import math

        if isinstance(v, bool) or not math.isfinite(v) or v <= 0:
            raise ValueError("SIM_SPEED must be a finite number greater than 0")
        return float(v)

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
    def effective_test_db_name(self) -> str:
        return self.TEST_DB_NAME.strip() or f"{self.MONGODB_DB_NAME}_test"


@lru_cache
def get_settings() -> Settings:
    return Settings()
