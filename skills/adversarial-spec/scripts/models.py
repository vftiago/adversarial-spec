"""Model calling and response handling."""

from __future__ import annotations

import concurrent.futures
import difflib
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

os.environ["LITELLM_LOG"] = "ERROR"

try:
    import litellm
    from litellm import completion

    litellm.suppress_debug_info = True
except ImportError:
    print(
        "Error: litellm package not installed. Run: pip install litellm",
        file=sys.stderr,
    )
    sys.exit(1)

from prompts import (
    CONVERGE_PROMPT_TEMPLATE,
    FOCUS_AREAS,
    PRESERVE_INTENT_PROMPT,
    PRESS_PROMPT_TEMPLATE,
    REVIEW_PROMPT_TEMPLATE,
    get_doc_type_name,
    get_system_prompt,
)
from providers import CLI_PROVIDERS

MAX_RETRIES = 3
RETRY_BASE_DELAY = 1.0  # seconds


class ModelUnavailableError(RuntimeError):
    """The model's CLI transport is not installed; retrying cannot help."""


API_KEY_SUFFIX = "_API_KEY"


def _cli_env() -> dict[str, str]:
    """Build the environment for CLI adapter subprocesses.

    Drops every ``*_API_KEY`` variable: opponent CLIs authenticate from their
    own login state (~/.codex, ~/.copilot, ~/.claude) and never need our
    provider keys. Matching on the suffix rather than a fixed list means keys
    for unlisted litellm providers are stripped too.
    """
    return {k: v for k, v in os.environ.items() if not k.endswith(API_KEY_SUFFIX)}


def _run_cli(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    """Run a CLI adapter subprocess isolated from the host project.

    Runs from a neutral, empty temp cwd so project instruction files
    (CLAUDE.md, AGENTS.md, copilot-instructions.md) stay out of the
    "independent" critique and any workspace writes land in a throwaway
    directory, and with API keys stripped from the environment. Global
    per-user instruction files (e.g. ~/.codex/AGENTS.md) are outside our
    control.
    """
    with tempfile.TemporaryDirectory(prefix="adversarial-spec-") as neutral_cwd:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=neutral_cwd,
            env=_cli_env(),
        )


def is_o_series_model(model: str) -> bool:
    """
    Check if a model is an OpenAI O-series model.

    O-series models (o1, o1-mini, o1-preview) don't support custom temperature.
    They only accept temperature=1 or no temperature parameter.

    Args:
        model: Model identifier string.

    Returns:
        True if the model is an O-series model.
    """
    model_lower = model.lower()
    return model_lower.startswith("o1") or "/o1" in model_lower or "-o1" in model_lower


@dataclass
class ModelResponse:
    """Response from a model critique."""

    model: str
    response: str
    agreed: bool
    spec: Optional[str]
    error: Optional[str] = None
    input_tokens: int = 0
    output_tokens: int = 0


def load_context_files(context_paths: list[str]) -> str:
    """Load and format context files for inclusion in prompts."""
    if not context_paths:
        return ""

    sections = []
    for path in context_paths:
        try:
            content = Path(path).read_text()
            sections.append(f"### Context: {path}\n```\n{content}\n```")
        except Exception as e:
            sections.append(f"### Context: {path}\n[Error loading file: {e}]")

    return (
        "## Additional Context\nThe following documents are provided as context:\n\n"
        + "\n\n".join(sections)
    )


def detect_agreement(response: str) -> bool:
    """Check if response indicates agreement."""
    return "[AGREE]" in response


def extract_spec(response: str) -> Optional[str]:
    """Extract spec content from [SPEC]...[/SPEC] tags."""
    if "[SPEC]" not in response or "[/SPEC]" not in response:
        return None
    start = response.find("[SPEC]") + len("[SPEC]")
    end = response.find("[/SPEC]")
    return response[start:end].strip()


def extract_tasks(response: str) -> list[dict]:
    """Extract tasks from export-tasks response."""
    tasks = []
    parts = response.split("[TASK]")
    for part in parts[1:]:
        if "[/TASK]" not in part:
            continue
        task_text = part.split("[/TASK]")[0].strip()
        task: dict[str, str | list[str]] = {}
        current_key: Optional[str] = None
        current_value: list[str] = []

        for line in task_text.split("\n"):
            line = line.strip()
            if line.startswith("title:"):
                if current_key:
                    task[current_key] = (
                        "\n".join(current_value).strip()
                        if len(current_value) > 1
                        else current_value[0]
                        if current_value
                        else ""
                    )
                current_key = "title"
                current_value = [line[6:].strip()]
            elif line.startswith("type:"):
                if current_key:
                    task[current_key] = (
                        "\n".join(current_value).strip()
                        if len(current_value) > 1
                        else current_value[0]
                        if current_value
                        else ""
                    )
                current_key = "type"
                current_value = [line[5:].strip()]
            elif line.startswith("priority:"):
                if current_key:
                    task[current_key] = (
                        "\n".join(current_value).strip()
                        if len(current_value) > 1
                        else current_value[0]
                        if current_value
                        else ""
                    )
                current_key = "priority"
                current_value = [line[9:].strip()]
            elif line.startswith("description:"):
                if current_key:
                    task[current_key] = (
                        "\n".join(current_value).strip()
                        if len(current_value) > 1
                        else current_value[0]
                        if current_value
                        else ""
                    )
                current_key = "description"
                current_value = [line[12:].strip()]
            elif line.startswith("acceptance_criteria:"):
                if current_key:
                    task[current_key] = (
                        "\n".join(current_value).strip()
                        if len(current_value) > 1
                        else current_value[0]
                        if current_value
                        else ""
                    )
                current_key = "acceptance_criteria"
                current_value = []
            elif line.startswith("- ") and current_key == "acceptance_criteria":
                current_value.append(line[2:])
            elif current_key:
                current_value.append(line)

        if current_key:
            task[current_key] = (
                current_value
                if current_key == "acceptance_criteria"
                else "\n".join(current_value).strip()
            )

        if task.get("title"):
            tasks.append(task)

    return tasks


def get_critique_summary(response: str, max_length: int = 300) -> str:
    """Get a summary of the critique portion of a response."""
    spec_start = response.find("[SPEC]")
    if spec_start > 0:
        critique = response[:spec_start].strip()
    else:
        critique = response

    if len(critique) > max_length:
        critique = critique[:max_length] + "..."
    return critique


def generate_diff(previous: str, current: str) -> str:
    """Generate unified diff between two specs."""
    prev_lines = previous.splitlines(keepends=True)
    curr_lines = current.splitlines(keepends=True)

    diff = difflib.unified_diff(
        prev_lines, curr_lines, fromfile="previous", tofile="current", lineterm=""
    )
    return "".join(diff)


def call_codex_model(
    system_prompt: str,
    user_message: str,
    model: str,
    reasoning_effort: Optional[str] = None,
    timeout: int = 600,
    search: bool = False,
) -> tuple[str, int, int]:
    """
    Call Codex CLI in headless mode using ChatGPT subscription.

    Args:
        system_prompt: System instructions for the model
        user_message: User prompt to send
        model: Model name after the "codex/" prefix, passed directly to
            `codex --model`. Bare "codex/" omits the flag so the CLI's own
            configured default model is used.
        reasoning_effort: Thinking level, passed through verbatim to codex.
            None omits the override so the CLI's own config decides.
        timeout: Timeout in seconds (default 10 minutes)
        search: Enable web search capability for Codex

    Returns:
        Tuple of (response_text, input_tokens, output_tokens)

    Raises:
        RuntimeError: If Codex CLI is not available or fails
    """
    provider = CLI_PROVIDERS["codex/"]
    if not provider.available:
        raise ModelUnavailableError(
            f"Codex CLI not found. Install with: {provider.install}"
        )

    # Extract actual model name from "codex/model" format
    actual_model = model.split("/", 1)[1] if "/" in model else model

    # Combine system prompt and user message for Codex
    full_prompt = f"""SYSTEM INSTRUCTIONS:
{system_prompt}

USER REQUEST:
{user_message}"""

    try:
        cmd = [
            "codex",
            "exec",
            "--json",
            "--sandbox",
            "workspace-write",
            "--skip-git-repo-check",
        ]
        if actual_model:
            cmd.extend(["--model", actual_model])
        if reasoning_effort:
            cmd.extend(["-c", f'model_reasoning_effort="{reasoning_effort}"'])
        if search:
            cmd.append("--search")
        cmd.append(full_prompt)

        result = _run_cli(cmd, timeout)

        if result.returncode != 0:
            error_msg = (
                result.stderr.strip() or f"Codex exited with code {result.returncode}"
            )
            raise RuntimeError(f"Codex CLI failed: {error_msg}")

        # Parse JSONL output to extract agent messages
        response_text = ""
        input_tokens = 0
        output_tokens = 0

        for line in result.stdout.strip().split("\n"):
            if not line.strip():
                continue
            try:
                event = json.loads(line)

                if event.get("type") == "item.completed":
                    item = event.get("item", {})
                    if item.get("type") == "agent_message":
                        response_text = item.get("text", "")

                if event.get("type") == "turn.completed":
                    usage = event.get("usage", {})
                    input_tokens = usage.get("input_tokens", 0)
                    output_tokens = usage.get("output_tokens", 0)

            except json.JSONDecodeError:
                continue

        if not response_text:
            raise RuntimeError("No agent message found in Codex output")

        return response_text, input_tokens, output_tokens

    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Codex CLI timed out after {timeout}s")
    except FileNotFoundError:
        raise ModelUnavailableError("Codex CLI not found in PATH")


def call_copilot_cli_model(
    system_prompt: str,
    user_message: str,
    model: str,
    timeout: int = 600,
) -> str:
    """
    Call Copilot CLI for model inference using a GitHub Copilot subscription.

    Args:
        system_prompt: System instructions for the model
        user_message: User prompt to send
        model: Model name (e.g., "copilot/gpt-5.6-terra" -> uses "gpt-5.6-terra";
            "copilot/auto" lets Copilot pick). Passed directly to `copilot --model`.
        timeout: Timeout in seconds (default 10 minutes)

    Returns:
        Response text. Copilot CLI doesn't report token usage.

    Raises:
        RuntimeError: If Copilot CLI is not available or fails
    """
    provider = CLI_PROVIDERS["copilot/"]
    if not provider.available:
        raise ModelUnavailableError(
            f"Copilot CLI not found. Install with: {provider.install}"
        )

    # Extract actual model name from "copilot/model" format
    actual_model = model.split("/", 1)[1] if "/" in model else model

    # Combine system prompt and user message
    full_prompt = f"""SYSTEM INSTRUCTIONS:
{system_prompt}

USER REQUEST:
{user_message}"""

    try:
        # -p for non-interactive prompt mode, -s for silent output (agent
        # response only); no tool permissions granted (no tool calls expected)
        cmd = [
            "copilot",
            "-p",
            full_prompt,
            "-s",
            "--model",
            actual_model,
        ]

        result = _run_cli(cmd, timeout)

        if result.returncode != 0:
            error_msg = (
                result.stderr.strip()
                or f"Copilot CLI exited with code {result.returncode}"
            )
            raise RuntimeError(f"Copilot CLI failed: {error_msg}")

        response_text = result.stdout.strip()

        if not response_text:
            raise RuntimeError("No response from Copilot CLI")

        return response_text

    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Copilot CLI timed out after {timeout}s")
    except FileNotFoundError:
        raise ModelUnavailableError("Copilot CLI not found in PATH")


def call_claude_cli_model(
    system_prompt: str,
    user_message: str,
    model: str,
    timeout: int = 600,
) -> str:
    """
    Call Claude CLI (Claude Code) for model inference using a Claude subscription.

    Runs from a neutral temporary cwd with settings and tools disabled
    (--setting-sources "" --tools "") so the critique stays independent of any
    CLAUDE.md/AGENTS.md context the caller's project or user config would
    otherwise inject.

    Args:
        system_prompt: System instructions for the model
        user_message: User prompt to send
        model: Model name after the "claude-cli/" prefix, passed directly to
            `claude --model` — an alias (sonnet, opus, haiku) or a full model
            name. Bare "claude-cli/" omits the flag so the CLI's own
            configured default model is used.
        timeout: Timeout in seconds (default 10 minutes)

    Returns:
        Response text. Claude CLI print mode doesn't report token usage.

    Raises:
        ModelUnavailableError: If Claude CLI is not installed.
        RuntimeError: If Claude CLI fails, times out, or returns nothing.
    """
    provider = CLI_PROVIDERS["claude-cli/"]
    if not provider.available:
        raise ModelUnavailableError(
            f"Claude CLI not found. Install with: {provider.install}"
        )

    # Extract actual model name from "claude-cli/model" format
    actual_model = model.split("/", 1)[1] if "/" in model else model

    cmd = [
        "claude",
        "-p",
        user_message,
        "--tools",
        "",
        "--setting-sources",
        "",
    ]
    if system_prompt:
        cmd.extend(["--system-prompt", system_prompt])
    if actual_model:
        cmd.extend(["--model", actual_model])

    try:
        result = _run_cli(cmd, timeout)

        if result.returncode != 0:
            error_msg = (
                result.stderr.strip()
                or result.stdout.strip()
                or f"Claude CLI exited with code {result.returncode}"
            )
            raise RuntimeError(f"Claude CLI failed: {error_msg}")

        response_text = result.stdout.strip()

        if not response_text:
            raise RuntimeError("No response from Claude CLI")

        return response_text

    except subprocess.TimeoutExpired:
        raise RuntimeError(f"Claude CLI timed out after {timeout}s")
    except FileNotFoundError:
        raise ModelUnavailableError("Claude CLI not found in PATH")


def _codex_adapter(
    system_prompt: str, user_message: str, model: str, timeout: int, opts: dict
) -> tuple[str, int, int]:
    return call_codex_model(
        system_prompt=system_prompt,
        user_message=user_message,
        model=model,
        reasoning_effort=opts.get("codex_reasoning"),
        timeout=timeout,
        search=opts.get("codex_search", False),
    )


def _copilot_adapter(
    system_prompt: str, user_message: str, model: str, timeout: int, opts: dict
) -> tuple[str, int, int]:
    content = call_copilot_cli_model(
        system_prompt=system_prompt,
        user_message=user_message,
        model=model,
        timeout=timeout,
    )
    return content, 0, 0  # Copilot CLI doesn't report token usage


def _claude_cli_adapter(
    system_prompt: str, user_message: str, model: str, timeout: int, opts: dict
) -> tuple[str, int, int]:
    content = call_claude_cli_model(
        system_prompt=system_prompt,
        user_message=user_message,
        model=model,
        timeout=timeout,
    )
    return content, 0, 0  # Claude CLI print mode doesn't report token usage


# Prefix -> adapter returning (text, input_tokens, output_tokens). Keyed the
# same as providers.CLI_PROVIDERS; models without a matching prefix go to
# litellm.
CLI_ADAPTERS = {
    "codex/": _codex_adapter,
    "copilot/": _copilot_adapter,
    "claude-cli/": _claude_cli_adapter,
}


def _dispatch_model_call(
    model: str,
    system_prompt: str,
    user_message: str,
    temperature: float,
    timeout: int,
    opts: dict,
) -> tuple[str, int, int]:
    """Route one model call: CLI adapters by prefix, litellm otherwise.

    Returns (text, input_tokens, output_tokens); token counts are 0 when the
    transport doesn't report them.
    """
    for prefix, adapter in CLI_ADAPTERS.items():
        if model.startswith(prefix):
            return adapter(system_prompt, user_message, model, timeout, opts)

    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": user_message})

    completion_kwargs = {
        "model": model,
        "messages": messages,
        "max_tokens": 8000,
        "timeout": timeout,
    }

    # O-series models don't support custom temperature
    if not is_o_series_model(model):
        completion_kwargs["temperature"] = temperature

    response = completion(**completion_kwargs)
    input_tokens = response.usage.prompt_tokens if response.usage else 0
    output_tokens = response.usage.completion_tokens if response.usage else 0
    return response.choices[0].message.content, input_tokens, output_tokens


def _call_with_retries(model: str, attempt_fn) -> tuple[str, int, int]:
    """Run one model call with the shared retry policy.

    Transient errors retry with exponential backoff; a missing CLI fails
    fast since the binary won't appear between attempts.

    Raises:
        ModelUnavailableError: If the model's CLI transport is not installed.
        RuntimeError: If the model fails after all retries.
    """
    last_error = None
    for attempt in range(MAX_RETRIES):
        try:
            return attempt_fn()
        except ModelUnavailableError:
            raise
        except Exception as e:
            last_error = str(e)
            if attempt < MAX_RETRIES - 1:
                delay = RETRY_BASE_DELAY * (2**attempt)
                print(
                    f"Warning: {model} failed (attempt {attempt + 1}/{MAX_RETRIES}): {last_error}. Retrying in {delay:.1f}s...",
                    file=sys.stderr,
                )
                time.sleep(delay)

    raise RuntimeError(f"{model} failed after {MAX_RETRIES} attempts: {last_error}")


def call_model_text(
    model: str,
    user_message: str,
    system_prompt: str = "",
    temperature: float = 0.3,
    codex_reasoning: Optional[str] = None,
    timeout: int = 600,
) -> str:
    """
    Send a single prompt to a model and return its raw text response.

    Rides the same registry dispatch and retry policy as critique calls, so
    one-shot actions like export-tasks work with every transport critique
    supports.

    Raises:
        RuntimeError: If the model is unavailable or fails after all retries.
    """
    opts = {"codex_reasoning": codex_reasoning}
    content, _, _ = _call_with_retries(
        model,
        lambda: _dispatch_model_call(
            model, system_prompt, user_message, temperature, timeout, opts
        ),
    )
    return content


def call_single_model(
    model: str,
    spec: str,
    round_num: int,
    doc_type: str,
    press: bool = False,
    focus: Optional[str] = None,
    persona: Optional[str] = None,
    context: Optional[str] = None,
    preserve_intent: bool = False,
    codex_reasoning: Optional[str] = None,
    codex_search: bool = False,
    timeout: int = 600,
    converge: bool = False,
) -> ModelResponse:
    """Send spec to a single model and return response with retry on failure.

    ``converge`` selects the final-round prompt, which asks the model to
    agree unless something is factually wrong, contradictory, or
    unimplementable. ``press`` takes precedence when both are set.
    """
    system_prompt = get_system_prompt(doc_type, persona)
    doc_type_name = get_doc_type_name(doc_type)

    focus_section = ""
    if focus and focus.lower() in FOCUS_AREAS:
        focus_section = FOCUS_AREAS[focus.lower()]
    elif focus:
        focus_section = f"**CRITICAL FOCUS: {focus.upper()}**\nPrioritize analysis of {focus} concerns above all else."

    if preserve_intent:
        focus_section = PRESERVE_INTENT_PROMPT + "\n\n" + focus_section

    context_section = context if context else ""

    if press:
        template = PRESS_PROMPT_TEMPLATE
    elif converge:
        template = CONVERGE_PROMPT_TEMPLATE
    else:
        template = REVIEW_PROMPT_TEMPLATE
    user_message = template.format(
        round=round_num,
        doc_type_name=doc_type_name,
        spec=spec,
        focus_section=focus_section,
        context_section=context_section,
    )

    opts = {"codex_reasoning": codex_reasoning, "codex_search": codex_search}
    try:
        content, input_tokens, output_tokens = _call_with_retries(
            model,
            lambda: _dispatch_model_call(
                model, system_prompt, user_message, 0.7, timeout, opts
            ),
        )
    except RuntimeError as e:  # includes ModelUnavailableError
        error_msg = str(e)
        print(f"Error: {error_msg}", file=sys.stderr)
        return ModelResponse(
            model=model, response="", agreed=False, spec=None, error=error_msg
        )

    agreed = "[AGREE]" in content
    extracted = extract_spec(content)

    if not agreed and not extracted:
        print(
            f"Warning: {model} provided critique but no [SPEC] tags found. Response may be malformed.",
            file=sys.stderr,
        )

    return ModelResponse(
        model=model,
        response=content,
        agreed=agreed,
        spec=extracted,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )


def call_models_parallel(
    models: list[str],
    spec: str,
    round_num: int,
    doc_type: str,
    press: bool = False,
    focus: Optional[str] = None,
    persona: Optional[str] = None,
    context: Optional[str] = None,
    preserve_intent: bool = False,
    codex_reasoning: Optional[str] = None,
    codex_search: bool = False,
    timeout: int = 600,
    converge: bool = False,
) -> list[ModelResponse]:
    """Call multiple models in parallel and collect responses."""
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(models)) as executor:
        future_to_model = {
            executor.submit(
                call_single_model,
                model,
                spec,
                round_num,
                doc_type,
                press,
                focus,
                persona,
                context,
                preserve_intent,
                codex_reasoning,
                codex_search,
                timeout,
                converge,
            ): model
            for model in models
        }
        for future in concurrent.futures.as_completed(future_to_model):
            results.append(future.result())
    return results
