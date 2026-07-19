"""Tests for providers module."""

import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from providers import (
    CLI_PROVIDERS,  # noqa: E402
    load_profile,
    save_profile,
)


class TestProfiles:
    def test_save_and_load_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            profiles_dir = Path(tmpdir) / "profiles"

            with patch("providers.PROFILES_DIR", profiles_dir):
                config = {
                    "models": "gpt-4o,gemini/gemini-2.0-flash",
                    "focus": "security",
                    "persona": "security-engineer",
                }
                save_profile("test-profile", config)

                assert (profiles_dir / "test-profile.json").exists()

                loaded = load_profile("test-profile")
                assert loaded["models"] == "gpt-4o,gemini/gemini-2.0-flash"
                assert loaded["focus"] == "security"


class TestLoadProfileErrors:
    """Tests for load_profile error handling.

    Mutation targets:
    - sys.exit(2) calls
    - profile_path.exists() check
    """

    def test_exits_when_profile_not_found(self):
        import pytest

        with tempfile.TemporaryDirectory() as tmpdir:
            profiles_dir = Path(tmpdir) / "profiles"

            with patch("providers.PROFILES_DIR", profiles_dir):
                with pytest.raises(SystemExit) as exc_info:
                    load_profile("nonexistent")
                # Mutation: changing exit code would fail
                assert exc_info.value.code == 2

    def test_exits_on_invalid_json(self):
        import pytest

        with tempfile.TemporaryDirectory() as tmpdir:
            profiles_dir = Path(tmpdir) / "profiles"
            profiles_dir.mkdir(parents=True)
            (profiles_dir / "bad.json").write_text("{ invalid }")

            with patch("providers.PROFILES_DIR", profiles_dir):
                with pytest.raises(SystemExit) as exc_info:
                    load_profile("bad")
                # Mutation: changing exit code would fail
                assert exc_info.value.code == 2


class TestListProfilesBranches:
    """Tests for list_profiles edge cases.

    Mutation targets:
    - PROFILES_DIR.exists() check
    - empty profiles list check
    - preserve_intent ternary
    """

    def test_no_profiles_dir(self):
        from io import StringIO

        from providers import list_profiles

        with tempfile.TemporaryDirectory() as tmpdir:
            profiles_dir = Path(tmpdir) / "nonexistent"

            with patch("providers.PROFILES_DIR", profiles_dir):
                with patch("sys.stdout", new_callable=StringIO) as mock_out:
                    list_profiles()
                    output = mock_out.getvalue()
                    # Mutation: not checking exists() would crash
                    assert "No profiles found" in output
                    assert str(profiles_dir) in output

    def test_empty_profiles_dir(self):
        from io import StringIO

        from providers import list_profiles

        with tempfile.TemporaryDirectory() as tmpdir:
            profiles_dir = Path(tmpdir) / "profiles"
            profiles_dir.mkdir()

            with patch("providers.PROFILES_DIR", profiles_dir):
                with patch("sys.stdout", new_callable=StringIO) as mock_out:
                    list_profiles()
                    output = mock_out.getvalue()
                    # Mutation: not checking empty list would skip message
                    assert "No profiles found" in output

    def test_preserve_intent_true(self):
        from io import StringIO

        from providers import list_profiles

        with tempfile.TemporaryDirectory() as tmpdir:
            profiles_dir = Path(tmpdir) / "profiles"
            profiles_dir.mkdir()
            (profiles_dir / "test.json").write_text(
                json.dumps({"models": "gpt-4o", "preserve_intent": True})
            )

            with patch("providers.PROFILES_DIR", profiles_dir):
                with patch("sys.stdout", new_callable=StringIO) as mock_out:
                    list_profiles()
                    output = mock_out.getvalue()
                    # Mutation: wrong ternary would show "no"
                    assert "preserve-intent: yes" in output

    def test_preserve_intent_false(self):
        from io import StringIO

        from providers import list_profiles

        with tempfile.TemporaryDirectory() as tmpdir:
            profiles_dir = Path(tmpdir) / "profiles"
            profiles_dir.mkdir()
            (profiles_dir / "test.json").write_text(
                json.dumps({"models": "gpt-4o", "preserve_intent": False})
            )

            with patch("providers.PROFILES_DIR", profiles_dir):
                with patch("sys.stdout", new_callable=StringIO) as mock_out:
                    list_profiles()
                    output = mock_out.getvalue()
                    # Mutation: wrong ternary would show "yes"
                    assert "preserve-intent: no" in output


class TestListProviders:
    """Tests for list_providers function.

    Mutation targets:
    - os.environ.get() checks
    - CODEX_AVAILABLE check
    """

    def test_shows_api_key_status(self):
        from io import StringIO

        from providers import list_providers

        with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}, clear=False):
            with patch("sys.stdout", new_callable=StringIO) as mock_out:
                list_providers()
                output = mock_out.getvalue()
                # Mutation: wrong check would show wrong status
                assert "OpenAI" in output
                assert "[set]" in output

    def test_shows_codex_status(self):
        from io import StringIO

        from providers import list_providers

        with patch.object(CLI_PROVIDERS["codex/"], "available", True):
            with patch("sys.stdout", new_callable=StringIO) as mock_out:
                list_providers()
                output = mock_out.getvalue()
                # Mutation: wrong check would show wrong status
                assert "Codex CLI" in output
                assert "[installed]" in output

    def test_shows_copilot_status(self):
        from io import StringIO

        from providers import list_providers

        with patch.object(CLI_PROVIDERS["copilot/"], "available", True):
            with patch("sys.stdout", new_callable=StringIO) as mock_out:
                list_providers()
                output = mock_out.getvalue()
                # Mutation: wrong check would show wrong status
                assert "Copilot CLI" in output
                assert "[installed]" in output


class TestListFocusAreas:
    """Tests for list_focus_areas function.

    Mutation target: newline split logic
    """

    def test_lists_all_focus_areas(self):
        from io import StringIO

        from providers import list_focus_areas

        with patch("sys.stdout", new_callable=StringIO) as mock_out:
            list_focus_areas()
            output = mock_out.getvalue()
            # Mutation: wrong split would show garbled text
            assert "security" in output
            assert "scalability" in output
            assert "performance" in output


class TestListPersonas:
    """Tests for list_personas function."""

    def test_lists_all_personas(self):
        from io import StringIO

        from providers import list_personas

        with patch("sys.stdout", new_callable=StringIO) as mock_out:
            list_personas()
            output = mock_out.getvalue()
            assert "security-engineer" in output
            assert "oncall-engineer" in output


class TestGetAvailableProviders:
    def test_returns_providers_with_keys_set(self):
        from providers import get_available_providers

        with patch.dict(
            "os.environ",
            {
                "OPENAI_API_KEY": "test-key",
                "ANTHROPIC_API_KEY": "test-key",
            },
            clear=False,
        ):
            available = get_available_providers()
            provider_names = [name for name, _, _ in available]
            assert "OpenAI" in provider_names
            assert "Anthropic" in provider_names

    def test_excludes_providers_without_keys(self):
        from providers import get_available_providers

        with patch.dict(
            "os.environ",
            {
                "OPENAI_API_KEY": "test-key",
            },
            clear=True,
        ):
            available = get_available_providers()
            provider_names = [name for name, _, _ in available]
            assert "OpenAI" in provider_names
            assert "Anthropic" not in provider_names

    def test_returns_default_models(self):
        from providers import get_available_providers

        with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}, clear=False):
            available = get_available_providers()
            for name, key, model in available:
                if name == "OpenAI":
                    assert model == "gpt-4o"

    def test_includes_codex_cli_when_available(self):
        from providers import get_available_providers

        with patch.dict("os.environ", {}, clear=True):
            with patch.object(CLI_PROVIDERS["codex/"], "available", True):
                available = get_available_providers()
                provider_names = [name for name, _, _ in available]
                assert "Codex CLI" in provider_names
                # Bare codex/ default: the CLI picks its own configured model
                for name, key, model in available:
                    if name == "Codex CLI":
                        assert model == "codex/"
                        assert key is None

    def test_includes_copilot_cli_when_available(self):
        from providers import get_available_providers

        with patch.dict("os.environ", {}, clear=True):
            with patch.object(CLI_PROVIDERS["codex/"], "available", False):
                with patch.object(CLI_PROVIDERS["copilot/"], "available", True):
                    available = get_available_providers()
                    provider_names = [name for name, _, _ in available]
                    assert "Copilot CLI" in provider_names
                    # Verify the default model for Copilot CLI
                    for name, key, model in available:
                        if name == "Copilot CLI":
                            assert model == "copilot/auto"
                            assert key is None  # No API key required


class TestGetDefaultModel:
    def test_returns_first_available_model(self):
        from providers import get_default_model

        with patch.dict("os.environ", {"GEMINI_API_KEY": "test-key"}, clear=True):
            default = get_default_model()
            assert default == "gemini/gemini-2.0-flash"

    def test_returns_none_when_no_keys(self):
        from providers import get_default_model

        with patch.dict("os.environ", {}, clear=True):
            with patch.object(CLI_PROVIDERS["codex/"], "available", False):
                with patch.object(CLI_PROVIDERS["copilot/"], "available", False):
                    with patch.object(CLI_PROVIDERS["claude-cli/"], "available", False):
                        default = get_default_model()
                        assert default is None


class TestValidateModelCredentials:
    def test_validates_openai_models(self):
        from providers import validate_model_credentials

        with patch.dict("os.environ", {"OPENAI_API_KEY": "test-key"}, clear=True):
            valid, invalid = validate_model_credentials(["gpt-4o", "gpt-4-turbo"])
            assert valid == ["gpt-4o", "gpt-4-turbo"]
            assert invalid == []

    def test_detects_missing_keys(self):
        from providers import validate_model_credentials

        with patch.dict("os.environ", {}, clear=True):
            valid, invalid = validate_model_credentials(["gpt-4o"])
            assert valid == []
            assert invalid == ["gpt-4o"]

    def test_validates_mixed_providers(self):
        from providers import validate_model_credentials

        with patch.dict(
            "os.environ",
            {
                "OPENAI_API_KEY": "test-key",
                "XAI_API_KEY": "test-key",
            },
            clear=True,
        ):
            valid, invalid = validate_model_credentials(
                ["gpt-4o", "xai/grok-3", "gemini/gemini-2.0-flash"]
            )
            assert "gpt-4o" in valid
            assert "xai/grok-3" in valid
            assert "gemini/gemini-2.0-flash" in invalid

    def test_validates_codex_availability(self):
        from providers import validate_model_credentials

        with patch.object(CLI_PROVIDERS["codex/"], "available", True):
            valid, invalid = validate_model_credentials(["codex/gpt-5.2-codex"])
            assert valid == ["codex/gpt-5.2-codex"]
            assert invalid == []

        with patch.object(CLI_PROVIDERS["codex/"], "available", True):
            valid, invalid = validate_model_credentials(["codex/"])
            assert valid == ["codex/"]
            assert invalid == []

        with patch.object(CLI_PROVIDERS["codex/"], "available", False):
            valid, invalid = validate_model_credentials(["codex/gpt-5.2-codex"])
            assert valid == []
            assert invalid == ["codex/gpt-5.2-codex"]

    def test_validates_copilot_availability(self):
        from providers import validate_model_credentials

        with patch.object(CLI_PROVIDERS["copilot/"], "available", True):
            valid, invalid = validate_model_credentials(["copilot/claude-sonnet-4.6"])
            assert valid == ["copilot/claude-sonnet-4.6"]
            assert invalid == []

        with patch.object(CLI_PROVIDERS["copilot/"], "available", False):
            valid, invalid = validate_model_credentials(["copilot/claude-sonnet-4.6"])
            assert valid == []
            assert invalid == ["copilot/claude-sonnet-4.6"]

    def test_validates_openrouter_key(self):
        from providers import validate_model_credentials

        with patch.dict("os.environ", {}, clear=True):
            valid, invalid = validate_model_credentials(["openrouter/openai/gpt-4o"])
            assert invalid == ["openrouter/openai/gpt-4o"]

        with patch.dict("os.environ", {"OPENROUTER_API_KEY": "test-key"}, clear=True):
            valid, invalid = validate_model_credentials(["openrouter/openai/gpt-4o"])
            assert valid == ["openrouter/openai/gpt-4o"]

    def test_validates_claude_cli_availability(self):
        from providers import validate_model_credentials

        with patch.object(CLI_PROVIDERS["claude-cli/"], "available", True):
            valid, invalid = validate_model_credentials(["claude-cli/"])
            assert valid == ["claude-cli/"]
            assert invalid == []

        with patch.object(CLI_PROVIDERS["claude-cli/"], "available", False):
            valid, invalid = validate_model_credentials(["claude-cli/sonnet"])
            assert valid == []
            assert invalid == ["claude-cli/sonnet"]

    def test_claude_cli_prefix_does_not_require_api_key(self):
        """claude-cli/ models validate by binary, not ANTHROPIC_API_KEY, even
        though the model string also matches the claude- API prefix."""
        from providers import validate_model_credentials

        with patch.dict("os.environ", {}, clear=True):
            with patch.object(CLI_PROVIDERS["claude-cli/"], "available", True):
                valid, invalid = validate_model_credentials(
                    ["claude-cli/opus", "claude-sonnet-4-20250514"]
                )
                # CLI model valid without any key; API model still needs one
                assert valid == ["claude-cli/opus"]
                assert invalid == ["claude-sonnet-4-20250514"]
