"""Pydantic-based application configuration."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, cast

import yaml
from pydantic import BaseModel, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class DiscoveryConfig(BaseModel):
    enabled: bool = True
    max_discovery_depth: int = 3
    generators: dict[str, Any] = Field(default_factory=dict)
    prefilter: dict[str, Any] = Field(default_factory=dict)
    passive_bio_keywords: dict[str, list[str]] = Field(
        default_factory=lambda: cast(dict[str, list[str]], {"high": [], "medium": []})
    )


class SessionPoolConfig(BaseModel):
    min_delay_seconds: float = 30.0
    flood_wait_pad_seconds: float = 60.0
    max_sessions: int = 10
    connect_timeout: float = 30.0
    request_timeout: float = 30.0


class HarvesterConfig(BaseModel):
    start_timeout_seconds: float = 10.0
    reply_timeout_seconds: float = 10.0
    max_button_depth: int = 2
    max_total_interactions: int = 10


class PipelineConfig(BaseModel):
    backend: str = "redis"  # redis | memory
    redis_url: str = "redis://localhost:6379/0"
    prefilter_workers: int = 2
    resolve_workers: int = 1
    interact_workers: int = 1


class LoggingConfig(BaseModel):
    level: str = "INFO"
    format: str = "json"


class SentinelConfig(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=None,
        env_prefix="DISABLED_",
        extra="ignore",
    )

    database_url: str = "postgresql+asyncpg://narko:narko@localhost:5432/sentinel"
    admin_username: str = ""
    admin_password: SecretStr = Field(default_factory=lambda: SecretStr(""), exclude=True)

    gateway: str = "telethon"

    discovery: DiscoveryConfig = Field(default_factory=DiscoveryConfig)
    session_pool: SessionPoolConfig = Field(default_factory=SessionPoolConfig)
    harvester: HarvesterConfig = Field(default_factory=HarvesterConfig)
    pipeline: PipelineConfig = Field(default_factory=PipelineConfig)
    logging: LoggingConfig = Field(default_factory=LoggingConfig)

    @field_validator("logging", mode="before")
    @classmethod
    def _load_logging(cls, value: Any) -> LoggingConfig:
        return LoggingConfig(**value) if isinstance(value, dict) else LoggingConfig()


def load_config(path: str | Path = "config.yaml") -> SentinelConfig:
    """Load YAML config and merge .env / environment overrides.

    Precedence: environment variables > .env file > config.yaml > defaults.
    """
    config_path = Path(path)
    yaml_raw: dict[str, Any] = {}
    if config_path.exists():
        with open(config_path, encoding="utf-8") as f:
            yaml_raw = yaml.safe_load(f) or {}

    # Merge .env file and environment variables for known top-level fields.
    from dotenv import dotenv_values

    env_path = Path(".env")
    dotenv_raw = dotenv_values(env_path) if env_path.exists() else {}
    known_fields = {f.upper() for f in SentinelConfig.model_fields}

    env_overrides: dict[str, str] = {}
    for source in (dotenv_raw, os.environ):
        for key, value in source.items():
            if value is not None and key.upper() in known_fields:
                env_overrides[key.upper()] = str(value)

    merged = dict(yaml_raw)
    for key, value in env_overrides.items():
        merged[key.lower()] = value

    return SentinelConfig(**merged)
