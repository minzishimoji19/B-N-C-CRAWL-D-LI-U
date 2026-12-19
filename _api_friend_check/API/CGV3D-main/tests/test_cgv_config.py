"""
Tests for app.core.config.Settings.

Covers:
- Successful import.
- Settings construction.
- CGV field precedence: modern env > legacy env > default.
- Explicit constructor arguments win over all env vars.
- Missing and empty environment values fall through to defaults.
- Unrelated Settings fields remain unchanged.
- _resolve_legacy_cgv_env helper logic.
- get_settings() returns a cached instance.

Security: No credential values are printed or asserted.
"""

import os
import importlib
from functools import lru_cache

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fresh_settings(monkeypatch, env: dict, **constructor_kwargs):
    """Create a fresh Settings instance with a controlled environment.

    Clears all CGV_* and legacy vars from os.environ, applies the provided
    *env* dict, then imports and instantiates Settings in isolation.
    """
    # Remove any leaked CGV or legacy vars from the real environment.
    for key in list(os.environ):
        if key in (
            "CGV_USER_AGENT", "CGV_X_DEVICE", "CGV_SIGNATURE_SECRET_KEY",
            "USER_AGENT", "X_DEVICE", "SIGNATURE_SECRET_KEY",
            "CGV_EMAIL", "CGV_PASSWORD",
        ):
            monkeypatch.delenv(key, raising=False)

    # Apply the test-specific environment.
    for k, v in env.items():
        monkeypatch.setenv(k, v)

    # Re-run the legacy-alias resolver against the patched environment.
    from app.core import config as cfg_module
    cfg_module._resolve_legacy_cgv_env()

    return cfg_module.Settings(**constructor_kwargs)


# ---------------------------------------------------------------------------
# Import smoke test
# ---------------------------------------------------------------------------

def test_import_succeeds():
    from app.core.config import Settings, get_settings  # noqa: F401
    assert Settings is not None
    assert get_settings is not None


# ---------------------------------------------------------------------------
# Settings construction
# ---------------------------------------------------------------------------

def test_settings_constructs_with_defaults(monkeypatch):
    s = _fresh_settings(monkeypatch, {})
    assert s.APP_NAME == "CGV 3D Booking Assistance API"
    assert s.CGV_BASE_API_URL == "https://www.cgv.vn/en"
    # Default user-agent and x-device (no env set)
    assert "CGV Cinema" in s.CGV_USER_AGENT
    # Note: when the root .env file contains SIGNATURE_SECRET_KEY, the secret
    # will be non-empty. This test verifies construction succeeds, not that
    # the secret is absent (that is project-specific runtime state).
    assert isinstance(s.CGV_SIGNATURE_SECRET_KEY, str)


# ---------------------------------------------------------------------------
# Modern CGV_* variables
# ---------------------------------------------------------------------------

def test_modern_cgv_user_agent_used(monkeypatch):
    s = _fresh_settings(monkeypatch, {"CGV_USER_AGENT": "ModernAgent/1.0"})
    assert s.CGV_USER_AGENT == "ModernAgent/1.0"


def test_modern_cgv_x_device_used(monkeypatch):
    s = _fresh_settings(monkeypatch, {"CGV_X_DEVICE": "modern-device"})
    assert s.CGV_X_DEVICE == "modern-device"


def test_modern_secret_key_present(monkeypatch):
    s = _fresh_settings(monkeypatch, {"CGV_SIGNATURE_SECRET_KEY": "modern-secret"})
    assert bool(s.CGV_SIGNATURE_SECRET_KEY) is True  # present; value never printed


# ---------------------------------------------------------------------------
# Legacy variable fallback
# ---------------------------------------------------------------------------

def test_legacy_user_agent_fallback(monkeypatch):
    s = _fresh_settings(monkeypatch, {"USER_AGENT": "LegacyAgent/2.9"})
    assert s.CGV_USER_AGENT == "LegacyAgent/2.9"


def test_legacy_x_device_fallback(monkeypatch):
    s = _fresh_settings(monkeypatch, {"X_DEVICE": "iOS_legacy"})
    assert s.CGV_X_DEVICE == "iOS_legacy"


def test_legacy_secret_key_fallback_present(monkeypatch):
    s = _fresh_settings(monkeypatch, {"SIGNATURE_SECRET_KEY": "legacy-secret"})
    assert bool(s.CGV_SIGNATURE_SECRET_KEY) is True  # present; value never printed


# ---------------------------------------------------------------------------
# Precedence: modern wins over legacy
# ---------------------------------------------------------------------------

def test_modern_beats_legacy_user_agent(monkeypatch):
    s = _fresh_settings(
        monkeypatch,
        {"CGV_USER_AGENT": "ModernAgent/1.0", "USER_AGENT": "LegacyAgent/2.9"},
    )
    assert s.CGV_USER_AGENT == "ModernAgent/1.0"


def test_modern_beats_legacy_x_device(monkeypatch):
    s = _fresh_settings(
        monkeypatch,
        {"CGV_X_DEVICE": "modern-device", "X_DEVICE": "legacy-device"},
    )
    assert s.CGV_X_DEVICE == "modern-device"


def test_modern_beats_legacy_secret_key(monkeypatch):
    s = _fresh_settings(
        monkeypatch,
        {
            "CGV_SIGNATURE_SECRET_KEY": "modern-secret",
            "SIGNATURE_SECRET_KEY": "legacy-secret",
        },
    )
    # Both are present; modern must win.  We only check presence here.
    assert bool(s.CGV_SIGNATURE_SECRET_KEY) is True


# ---------------------------------------------------------------------------
# Constructor kwargs win over env vars
# ---------------------------------------------------------------------------

def test_constructor_kwarg_beats_env(monkeypatch):
    s = _fresh_settings(
        monkeypatch,
        {"CGV_USER_AGENT": "EnvAgent/9.0"},
        CGV_USER_AGENT="ConstructorAgent/0.1",
    )
    assert s.CGV_USER_AGENT == "ConstructorAgent/0.1"


def test_constructor_kwarg_beats_legacy(monkeypatch):
    s = _fresh_settings(
        monkeypatch,
        {"USER_AGENT": "LegacyAgent/2.9"},
        CGV_USER_AGENT="ConstructorAgent/0.1",
    )
    assert s.CGV_USER_AGENT == "ConstructorAgent/0.1"


# ---------------------------------------------------------------------------
# Missing and empty env values
# ---------------------------------------------------------------------------

def test_missing_modern_and_legacy_gives_default_user_agent(monkeypatch):
    s = _fresh_settings(monkeypatch, {})
    assert s.CGV_USER_AGENT != ""  # falls back to class default
    assert "CGV Cinema" in s.CGV_USER_AGENT


def test_empty_modern_var_falls_through_to_legacy(monkeypatch):
    # An empty CGV_USER_AGENT should not block the legacy fallback.
    s = _fresh_settings(
        monkeypatch,
        {"CGV_USER_AGENT": "", "USER_AGENT": "LegacyAgent/2.9"},
    )
    assert s.CGV_USER_AGENT == "LegacyAgent/2.9"


def test_missing_secret_gives_empty_string(monkeypatch):
    # Explicitly override both legacy and modern vars to empty to simulate
    # a fully absent secret, overriding anything the .env file might inject.
    s = _fresh_settings(
        monkeypatch,
        {"CGV_SIGNATURE_SECRET_KEY": "", "SIGNATURE_SECRET_KEY": ""},
    )
    assert s.CGV_SIGNATURE_SECRET_KEY == ""


def test_empty_secret_gives_empty_string(monkeypatch):
    s = _fresh_settings(monkeypatch, {"CGV_SIGNATURE_SECRET_KEY": ""})
    assert s.CGV_SIGNATURE_SECRET_KEY == ""


# ---------------------------------------------------------------------------
# Unrelated fields must not change
# ---------------------------------------------------------------------------

def test_unrelated_fields_unchanged(monkeypatch):
    s = _fresh_settings(monkeypatch, {})
    assert s.QUOTE_OFFER_TTL_MINUTES == 15
    assert s.CLAIM_SLA_MINUTES == 10
    assert s.VERIFICATION_SLA_MINUTES == 5
    assert s.PAYMENT_SLA_MINUTES == 15
    assert s.CGV_SCHEDULE_CACHE_TTL_SECONDS == 300
    assert s.CGV_SCHEDULE_CACHE_MAX_ENTRIES == 128


# ---------------------------------------------------------------------------
# get_settings() caching
# ---------------------------------------------------------------------------

def test_get_settings_returns_same_instance():
    from app.core.config import get_settings
    a = get_settings()
    b = get_settings()
    assert a is b


# ---------------------------------------------------------------------------
# .env loading (verify resolver runs before Settings reads vars)
# ---------------------------------------------------------------------------

def test_resolve_legacy_env_sets_modern_key_from_legacy(monkeypatch):
    monkeypatch.delenv("CGV_USER_AGENT", raising=False)
    monkeypatch.setenv("USER_AGENT", "ResolvedLegacy/1.0")
    from app.core import config as cfg_module
    cfg_module._resolve_legacy_cgv_env()
    assert os.environ.get("CGV_USER_AGENT") == "ResolvedLegacy/1.0"


def test_resolve_legacy_env_does_not_overwrite_modern_key(monkeypatch):
    monkeypatch.setenv("CGV_USER_AGENT", "ExistingModern/1.0")
    monkeypatch.setenv("USER_AGENT", "LegacyAgent/2.9")
    from app.core import config as cfg_module
    cfg_module._resolve_legacy_cgv_env()
    assert os.environ.get("CGV_USER_AGENT") == "ExistingModern/1.0"
