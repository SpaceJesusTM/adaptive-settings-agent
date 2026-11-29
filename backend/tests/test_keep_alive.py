"""OLLAMA_KEEP_ALIVE reaches the real Ollama chat models (pilot deployments use 2h)."""
from __future__ import annotations

from dataclasses import replace

from app.agent.graph import make_chat_models
from app.config import get_settings


def _fresh_settings(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("OLLAMA_KEEP_ALIVE", raising=False)
    else:
        monkeypatch.setenv("OLLAMA_KEEP_ALIVE", value)
    get_settings.cache_clear()
    try:
        return get_settings()
    finally:
        get_settings.cache_clear()


def test_keep_alive_reads_environment(monkeypatch):
    assert _fresh_settings(monkeypatch, "2h").ollama_keep_alive == "2h"


def test_keep_alive_defaults_to_fifteen_minutes(monkeypatch):
    # Blank values fall back to the previous hard-coded default.
    assert _fresh_settings(monkeypatch, "  ").ollama_keep_alive == "15m"


def test_chat_models_send_configured_keep_alive(monkeypatch):
    settings = replace(_fresh_settings(monkeypatch, "2h"), ollama_model="gemma4:12b-it-q4_K_M")
    plan, compose = make_chat_models(settings)
    assert plan.keep_alive == "2h"
    assert compose.keep_alive == "2h"
