import ast
import json
from typing import Any, Dict

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# FBO Tanks (~2.6875 kg/US gal in FSE)
# Tank Size | Capacity | Safe Fill | Order Trigger | Order Amount (~gal)
# 10ft | 3,170 g | 2,950 usg | 1,090 usg | 5,000 kg (~1,860 g)
# 20ft | 10,038 g | 9,300 usg | 3,720 usg | 10,000 kg (~3,721 g)
# 40ft | 17,964 g | 16,740 usg | 6,700 usg | 15,000 kg (~5,581 g)

_TANK_THRESHOLDS: Dict[str, int] = {
    "10ft": 1090,  # ~37% safe fill | Top up 5,000 kg (~1,860 gal)
    "20ft": 3720,  # ~40% safe fill | Top up 10,000 kg (~3,721 gal)
    "40ft": 6700,  # ~40% safe fill | Top up 15,000 kg (~5,581 gal)
}

_TANK_ORDER_KG: Dict[str, int] = {
    "10ft": 5000,
    "20ft": 10000,
    "40ft": 15000,
}


class Settings(BaseSettings):
    TEST_MODE: bool = Field(default=False, validation_alias="TEST_MODE")
    AUTO_BUY_FUEL: bool = Field(default=False, validation_alias="AUTO_BUY_FUEL")
    AUTO_BUY_SUPPLIES: bool = Field(default=False, validation_alias="AUTO_BUY_SUPPLIES")

    # Data & Daily Jobs Snapshot Collector
    DATA_DIR: str = Field(default="data", validation_alias="DATA_DIR")
    AIRPORTS_CSV_PATH: str = Field(
        default="data/airports.csv", validation_alias="AIRPORTS_CSV_PATH"
    )
    JOBS_HISTORY_PATH: str = Field(
        default="data/jobs_history.csv", validation_alias="JOBS_HISTORY_PATH"
    )
    JOBS_RETENTION_DAYS: int = Field(
        default=30, validation_alias="JOBS_RETENTION_DAYS"
    )
    JOBS_COUNTRY_FILTER: str = Field(
        default="Australia", validation_alias="JOBS_COUNTRY_FILTER"
    )

    # FBO Thresholds
    supplies_threshold: int = 5  # Days
    SUPPLIES_PRICE_PER_KG: float = 6.75  # Static FSE supplies price
    DEFAULT_AVGAS_THRESHOLD: int = _TANK_THRESHOLDS[
        "10ft"
    ]  # Default small strip Avgas limit
    DEFAULT_JET_THRESHOLD: int = _TANK_THRESHOLDS[
        "20ft"
    ]  # Default to 20ft tank limit (10k kg)

    TANK_THRESHOLDS: Dict[str, int] = Field(
        default_factory=lambda: dict(_TANK_THRESHOLDS)
    )
    TANK_ORDER_KG: Dict[str, int] = Field(default_factory=lambda: dict(_TANK_ORDER_KG))

    # Bulk Fuel Order Quantities (kg, must be 5,000 kg increments up to 50,000)
    DEFAULT_AVGAS_ORDER_KG: int = Field(
        default=_TANK_ORDER_KG["10ft"], validation_alias="DEFAULT_AVGAS_ORDER_KG"
    )
    DEFAULT_JET_ORDER_KG: int = Field(
        default=_TANK_ORDER_KG["20ft"], validation_alias="DEFAULT_JET_ORDER_KG"
    )

    # Environment Credentials & Webhooks
    fbohook_url: str = Field(default="Not Set", validation_alias="FBOHOOK")
    mxhook_url: str = Field(default="Not Set", validation_alias="MXHOOK")
    fse_username: str = Field(
        default="", validation_alias="FSE_USERNAME"
    )  # Web login username
    fse_user_key: str = Field(
        default="", validation_alias="FSE_USER_KEY"
    )  # User API key
    fsepassword: str = Field(default="", validation_alias="FSEPASSWORD")

    fsegroup1: str = Field(default="", validation_alias="FSEGROUP1")
    fsegroup2: str = Field(default="", validation_alias="FSEGROUP2")

    # Bank Accounts & Buffer Configuration
    PERSONAL_ACC_ID: str = Field(
        default="", validation_alias="PERSONAL_ACC_ID"
    )  # Personal Account
    AIRCRAFT_ACC_ID: str = Field(
        default="", validation_alias="AIRCRAFT_ACC_ID"
    )  # Aircraft Holding Account
    MAINT_ACC_ID: str = Field(
        default="", validation_alias="MAINT_ACC_ID"
    )  # Maintenance fund Account
    AIRCRAFT_ACC_NAME: str = Field(
        default="", validation_alias="AIRCRAFT_ACC_NAME"
    )  # Aircraft Holding Account
    MAINT_ACC_NAME: str = Field(
        default="", validation_alias="MAINT_ACC_NAME"
    )  # Maintenance fund Account
    FBO_ACC_ID: str = Field(
        default="", validation_alias="FBO_ACC_ID"
    )  # FBO Holding Account
    FBO_ACC_NAME: str = Field(
        default="", validation_alias="FBO_ACC_NAME"
    )  # FBO Holding Account
    supplies_monthly_reserve: float = Field(
        default=50000.00, validation_alias="SUPPLIES_MONTHLY_RESERVE"
    )
    monthly_buffer: float = Field(default=10000.00, validation_alias="MONTHLY_BUFFER")

    # Complex Structures
    aircraft: Any = Field(default_factory=dict, validation_alias="AIRCRAFT")
    fbo_overrides: Any = Field(default_factory=dict, validation_alias="FBO_OVERRIDES")
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    @field_validator("aircraft", "fbo_overrides", mode="before")
    @classmethod
    def parse_dict_string(cls, value: Any) -> Dict[str, Any]:
        """Supports both standard JSON strings and Python dict literal strings."""
        if isinstance(value, str):
            if not value.strip():
                return {}
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError:
                try:
                    parsed = ast.literal_eval(value)
                except (ValueError, SyntaxError) as e:
                    raise ValueError(
                        f"Invalid dictionary string in environment variable: {value!r}"
                    ) from e
            if not isinstance(parsed, dict):
                raise ValueError(
                    f"Expected a dict in environment variable, got {type(parsed).__name__}"
                )
            return parsed
        return value if isinstance(value, dict) else {}


# Instantiate module-level singleton matching existing package imports
settings = Settings()
