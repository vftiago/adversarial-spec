"""Provider configuration and profile management."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Optional

from prompts import FOCUS_AREAS, PERSONAS

PROFILES_DIR = Path.home() / ".config" / "adversarial-spec" / "profiles"

# Check if Codex CLI is available
CODEX_AVAILABLE = shutil.which("codex") is not None

# Check if Copilot CLI is available
COPILOT_AVAILABLE = shutil.which("copilot") is not None

# Default reasoning effort for Codex CLI (minimal, low, medium, high, xhigh)
DEFAULT_CODEX_REASONING = "xhigh"


def load_profile(profile_name: str) -> dict:
    """Load a saved profile by name."""
    profile_path = PROFILES_DIR / f"{profile_name}.json"
    if not profile_path.exists():
        print(
            f"Error: Profile '{profile_name}' not found at {profile_path}",
            file=sys.stderr,
        )
        sys.exit(2)

    try:
        return json.loads(profile_path.read_text())
    except json.JSONDecodeError as e:
        print(f"Error: Invalid JSON in profile '{profile_name}': {e}", file=sys.stderr)
        sys.exit(2)


def save_profile(profile_name: str, config: dict):
    """Save a profile to disk."""
    PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    profile_path = PROFILES_DIR / f"{profile_name}.json"
    profile_path.write_text(json.dumps(config, indent=2))
    print(f"Profile saved to {profile_path}")


def list_profiles():
    """List all saved profiles."""
    print("Saved Profiles:\n")
    if not PROFILES_DIR.exists():
        print("  No profiles found.")
        print(f"\n  Profiles are stored in: {PROFILES_DIR}")
        print(
            "\n  Create a profile with: python3 debate.py save-profile <name> --models ... --focus ..."
        )
        return

    profiles = list(PROFILES_DIR.glob("*.json"))
    if not profiles:
        print("  No profiles found.")
        return

    for p in sorted(profiles):
        try:
            config = json.loads(p.read_text())
            name = p.stem
            models = config.get("models", "not set")
            focus = config.get("focus", "none")
            persona = config.get("persona", "none")
            preserve = "yes" if config.get("preserve_intent") else "no"
            print(f"  {name}")
            print(f"    models: {models}")
            print(f"    focus: {focus}")
            print(f"    persona: {persona}")
            print(f"    preserve-intent: {preserve}")
            print()
        except Exception:
            print(f"  {p.stem} [error reading]")


def list_providers():
    """List all supported providers and their API key status."""
    # (display name, env var to check, model syntax) — the env var mapping is
    # what the status display checks; the syntax shows the prefix format only,
    # any model ID the provider offers works.
    providers = [
        ("OpenAI", "OPENAI_API_KEY", "<model>"),
        ("Anthropic", "ANTHROPIC_API_KEY", "<model>"),
        ("Google", "GEMINI_API_KEY", "gemini/<model>"),
        ("xAI", "XAI_API_KEY", "xai/<model>"),
        ("Mistral", "MISTRAL_API_KEY", "mistral/<model>"),
        ("Groq", "GROQ_API_KEY", "groq/<model>"),
        ("Together", "TOGETHER_API_KEY", "together_ai/<vendor>/<model>"),
        ("OpenRouter", "OPENROUTER_API_KEY", "openrouter/<vendor>/<model>"),
        ("Deepseek", "DEEPSEEK_API_KEY", "deepseek/<model>"),
        ("Zhipu", "ZHIPUAI_API_KEY", "zhipu/<model>"),
    ]

    print("Supported providers:\n")

    for name, key, syntax in providers:
        status = "[set]" if os.environ.get(key) else "[not set]"
        print(f"  {name:12} {key:24} {status}")
        print(f"             Syntax: {syntax} (any model ID the provider offers)")
        print()

    # Codex CLI (uses ChatGPT subscription, not API key)
    codex_status = "[installed]" if CODEX_AVAILABLE else "[not installed]"
    print(f"  {'Codex CLI':12} {'(ChatGPT subscription)':24} {codex_status}")
    print(
        "             Models: codex/ (the CLI's configured default), or codex/<name> for any model your ChatGPT subscription offers (run codex and use /model to list)"
    )
    print(
        "             Reasoning: --codex-reasoning (minimal, low, medium, high, xhigh)"
    )
    print("             Install: npm install -g @openai/codex && codex login")
    print()

    # Copilot CLI (uses GitHub Copilot subscription, not API key)
    copilot_status = "[installed]" if COPILOT_AVAILABLE else "[not installed]"
    print(f"  {'Copilot CLI':12} {'(Copilot subscription)':24} {copilot_status}")
    print(
        "             Models: copilot/auto, or any /model picker entry lowercased with hyphens (e.g. copilot/gpt-5.6-terra)"
    )
    print("             Install: npm install -g @github/copilot && copilot login")
    print()


def list_focus_areas():
    """List available focus areas."""
    print("Available focus areas (--focus):\n")
    for name, description in FOCUS_AREAS.items():
        first_line = (
            description.strip().split("\n")[1]
            if "\n" in description
            else description[:60]
        )
        print(f"  {name:15} {first_line.strip()[:60]}")
    print()


def list_personas():
    """List available personas."""
    print("Available personas (--persona):\n")
    for name, description in PERSONAS.items():
        print(f"  {name}")
        print(f"    {description[:80]}...")
        print()


def get_available_providers() -> list[tuple[str, Optional[str], str]]:
    """
    Get list of providers with configured API keys.

    Returns:
        List of (provider_name, env_var, default_model) tuples for providers with API keys set.
        Note: env_var can be None for providers like Codex CLI that use alternative auth.
    """
    providers = [
        ("OpenAI", "OPENAI_API_KEY", "gpt-4o"),
        ("Anthropic", "ANTHROPIC_API_KEY", "claude-sonnet-4-20250514"),
        ("Google", "GEMINI_API_KEY", "gemini/gemini-2.0-flash"),
        ("xAI", "XAI_API_KEY", "xai/grok-3"),
        ("Mistral", "MISTRAL_API_KEY", "mistral/mistral-large"),
        ("Groq", "GROQ_API_KEY", "groq/llama-3.3-70b-versatile"),
        ("OpenRouter", "OPENROUTER_API_KEY", "openrouter/openai/gpt-4o"),
        ("Deepseek", "DEEPSEEK_API_KEY", "deepseek/deepseek-chat"),
        ("Zhipu", "ZHIPUAI_API_KEY", "zhipu/glm-4"),
    ]

    available: list[tuple[str, Optional[str], str]] = []
    for name, key, model in providers:
        if os.environ.get(key):
            available.append((name, key, model))

    # Add Codex CLI if available
    if CODEX_AVAILABLE:
        available.append(("Codex CLI", None, "codex/"))

    # Add Copilot CLI if available
    if COPILOT_AVAILABLE:
        available.append(("Copilot CLI", None, "copilot/auto"))

    return available


def get_default_model() -> Optional[str]:
    """
    Get a default model based on available API keys.

    Returns:
        Model name string, or None if no API keys are configured.
    """
    available = get_available_providers()
    if available:
        return available[0][2]  # Return default model from first available provider

    return None


def validate_model_credentials(models: list[str]) -> tuple[list[str], list[str]]:
    """
    Validate that API keys are available for requested models.

    Args:
        models: List of model identifiers.

    Returns:
        Tuple of (valid_models, invalid_models) where invalid_models lack credentials.
    """
    valid = []
    invalid = []

    provider_map = {
        "gpt-": "OPENAI_API_KEY",
        "o1": "OPENAI_API_KEY",
        "claude-": "ANTHROPIC_API_KEY",
        "gemini/": "GEMINI_API_KEY",
        "xai/": "XAI_API_KEY",
        "mistral/": "MISTRAL_API_KEY",
        "groq/": "GROQ_API_KEY",
        "deepseek/": "DEEPSEEK_API_KEY",
        "zhipu/": "ZHIPUAI_API_KEY",
        "codex/": None,  # Uses ChatGPT subscription, not API key
        "copilot/": None,  # Uses GitHub Copilot subscription, not API key
    }

    for model in models:
        # Check if it's a Codex model
        if model.startswith("codex/"):
            if CODEX_AVAILABLE:
                valid.append(model)
            else:
                invalid.append(model)
            continue

        # Check if it's a Copilot CLI model
        if model.startswith("copilot/"):
            if COPILOT_AVAILABLE:
                valid.append(model)
            else:
                invalid.append(model)
            continue

        # Find matching provider
        required_key = None
        for prefix, key in provider_map.items():
            if model.startswith(prefix):
                required_key = key
                break

        # If no provider match found, assume it needs validation later
        if required_key is None:
            valid.append(model)
            continue

        # Check if API key is set
        if os.environ.get(required_key):
            valid.append(model)
        else:
            invalid.append(model)

    return valid, invalid
