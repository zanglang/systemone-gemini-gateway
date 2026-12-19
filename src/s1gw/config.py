"""Environment configuration (BRIEF section 5)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _csv(value: str) -> list[str]:
    return [part.strip() for part in value.split(",") if part.strip()]


class Settings(BaseSettings):
    """Settings are read from the environment (case-insensitive field names)."""

    model_config = SettingsConfigDict(extra="ignore", populate_by_name=True)

    gemini_backend: Literal["developer", "vertex"] = "developer"
    gemini_api_key: str = ""
    vertex_project: str = Field(default="", pattern=r"^(?:[a-z][a-z0-9-]{4,28}[a-z0-9]|[0-9]+)?$")
    vertex_location: Literal["global", "us", "eu"] = "global"
    gemini_base_url: str = "https://generativelanguage.googleapis.com"
    gemini_model: str = "gemini-decision-2"
    gemini_image_resolution: Literal["low", "medium", "high", "ultra_high"] | None = None
    inbound_api_keys: str = ""
    upstream_timeout_seconds: float = Field(default=30, gt=0)
    upstream_max_retries: int = Field(default=2, ge=0)
    max_body_bytes: int = Field(default=20 * 1024 * 1024, gt=0)
    advertised_models: str = "jev-latest,gemini-decision-2"
    log_level: str = "INFO"
    log_format: Literal["json", "text"] = "json"
    otel_service_name: str = "systemone-gemini-gateway"
    otel_metrics_exporter: str = "prometheus"
    otel_exporter_otlp_endpoint: str | None = None
    otel_exporter_otlp_protocol: str = "http/protobuf"
    metrics_port: int = 9464
    port: int = 8080
    pod_name: str | None = None
    pod_namespace: str | None = None

    @field_validator(
        "gemini_image_resolution",
        "otel_exporter_otlp_endpoint",
        "pod_name",
        "pod_namespace",
        mode="before",
    )
    @classmethod
    def _empty_is_none(cls, value: object) -> object:
        return None if value == "" else value

    @field_validator("otel_metrics_exporter")
    @classmethod
    def _check_exporters(cls, value: str) -> str:
        allowed = {"otlp", "prometheus", "none"}
        bad = [name for name in _csv(value) if name not in allowed]
        if bad:
            raise ValueError(f"unsupported exporter(s) {bad}; use otlp, prometheus or none")
        return value

    @model_validator(mode="after")
    def _check_backend(self) -> Settings:
        loc: str | None = None
        if self.gemini_backend == "developer" and not self.gemini_api_key.strip():
            loc = "gemini_api_key"
        elif self.gemini_backend == "vertex" and not self.vertex_project:
            loc = "vertex_project"
        if loc is not None:
            raise ValidationError.from_exception_data(
                "Settings", [{"type": "missing", "loc": (loc,), "input": None}]
            )
        return self

    @property
    def inbound_keys(self) -> list[str]:
        return _csv(self.inbound_api_keys)

    @property
    def models(self) -> list[str]:
        return _csv(self.advertised_models)

    @property
    def metrics_exporters(self) -> set[str]:
        return set(_csv(self.otel_metrics_exporter)) - {"none"}

    @property
    def secrets(self) -> list[str]:
        return [self.gemini_api_key, *self.inbound_keys]
