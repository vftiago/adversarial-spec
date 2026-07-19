"""Provider configuration and profile management."""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from prompts import FOCUS_AREAS, PERSONAS

PROFILES_DIR = Path.home() / ".config" / "adversarial-spec" / "profiles"

# Default reasoning effort for Codex CLI (minimal, low, medium, high, xhigh)
DEFAULT_CODEX_REASONING = "xhigh"


@dataclass
class CliProvider:
    """Registry entry for a subscription-funded CLI transport."""

    name: str  # display name, e.g. "Codex CLI"
    auth: str  # what funds it, e.g. "ChatGPT subscription"
    binary: str  # executable checked for availability
    install: str  # install + login one-liner
    default_model: str  # always-valid model string for auto-detection
    models_help: str  # "Models: ..." line for the providers listing
    notes: tuple[str, ...] = ()  # extra listing lines (flags etc.)
    available: bool = field(default=False)


# The CLI adapter registry. models.py maps the same prefixes to adapter
# functions; everything else (validation, listing, defaults, error hints)
# iterates this table.
CLI_PROVIDERS: dict[str, CliProvider] = {
    "codex/": CliProvider(
        name="Codex CLI",
        auth="ChatGPT subscription",
        binary="codex",
        install="npm install -g @openai/codex && codex login",
        default_model="codex/",
        models_help="Models: codex/ (the CLI's configured default), or codex/<name> for any model your ChatGPT subscription offers (run codex and use /model to list)",
        notes=("Reasoning: --codex-reasoning (minimal, low, medium, high, xhigh)",),
        available=shutil.which("codex") is not None,
    ),
    "copilot/": CliProvider(
        name="Copilot CLI",
        auth="Copilot subscription",
        binary="copilot",
        install="npm install -g @github/copilot && copilot login",
        default_model="copilot/auto",
        models_help="Models: copilot/auto, or any /model picker entry lowercased with hyphens (e.g. copilot/gpt-5.6-terra)",
        available=shutil.which("copilot") is not None,
    ),
    # Last so auto-detection prefers the other CLIs: a Claude Code host
    # fielding claude-cli/ opponents would share its own subscription quota.
    "claude-cli/": CliProvider(
        name="Claude CLI",
        auth="Claude subscription",
        binary="claude",
        install="npm install -g @anthropic-ai/claude-code (then run claude and /login)",
        default_model="claude-cli/",
        models_help="Models: claude-cli/ (the CLI's configured default), or claude-cli/<name> — an alias (sonnet, opus, haiku) or full model name; unknown or plan-gated models fail fast",
        available=shutil.which("claude") is not None,
    ),
}

# API-key providers: model prefix -> required env var. None of the CLI
# prefixes appear here; those are validated via CLI_PROVIDERS.
API_KEY_PREFIXES: dict[str, str] = {
    "gpt-": "OPENAI_API_KEY",
    "o1": "OPENAI_API_KEY",
    "claude-": "ANTHROPIC_API_KEY",
    "gemini/": "GEMINI_API_KEY",
    "xai/": "XAI_API_KEY",
    "mistral/": "MISTRAL_API_KEY",
    "groq/": "GROQ_API_KEY",
    "deepseek/": "DEEPSEEK_API_KEY",
    "zhipu/": "ZHIPUAI_API_KEY",
}


def cli_provider_for(model: str) -> Optional[CliProvider]:
    """Return the CLI provider whose prefix matches the model, if any."""
    for prefix, provider in CLI_PROVIDERS.items():
        if model.startswith(prefix):
            return provider
    return None


def missing_credential_hint(model: str) -> str:
    """One-line reason a model failed credential validation."""
    provider = cli_provider_for(model)
    if provider:
        return f"requires {provider.name}: {provider.install}"
    for prefix, key in API_KEY_PREFIXES.items():
        if model.startswith(prefix):
            return f"requires {key}"
    return "unknown provider"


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

    # CLI transports (subscription-funded, no API key)
    for provider in CLI_PROVIDERS.values():
        status = "[installed]" if provider.available else "[not installed]"
        print(f"  {provider.name:12} {'(' + provider.auth + ')':24} {status}")
        print(f"             {provider.models_help}")
        for note in provider.notes:
            print(f"             {note}")
        print(f"             Install: {provider.install}")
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

    for provider in CLI_PROVIDERS.values():
        if provider.available:
            available.append((provider.name, None, provider.default_model))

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

    for model in models:
        # CLI transports validate against binary availability
        provider = cli_provider_for(model)
        if provider:
            (valid if provider.available else invalid).append(model)
            continue

        # API providers validate against their env var; unknown prefixes are
        # assumed to need validation later
        required_key = None
        for prefix, key in API_KEY_PREFIXES.items():
            if model.startswith(prefix):
                required_key = key
                break

        if required_key is None or os.environ.get(required_key):
            valid.append(model)
        else:
            invalid.append(model)

    return valid, invalid
