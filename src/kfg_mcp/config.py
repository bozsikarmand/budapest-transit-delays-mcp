"""Configuration from environment variables (no secrets are needed: the API is public)."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    api_base: str = "https://kesesfigyelo.armands.dev"
    timeout_s: float = 10.0
    retries: int = 2
    user_agent: str = "kesesfigyelo-mcp/0.1 (+https://gitlab.com/bozsikarmand/budapest-transit-delays-mcp)"

    @classmethod
    def from_env(cls) -> Settings:
        return cls(
            api_base=os.environ.get("KFG_API_BASE", cls.api_base).rstrip("/"),
            timeout_s=float(os.environ.get("KFG_HTTP_TIMEOUT", cls.timeout_s)),
            retries=int(os.environ.get("KFG_HTTP_RETRIES", cls.retries)),
        )
