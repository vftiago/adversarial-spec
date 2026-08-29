#!/usr/bin/env python3
"""
Adversarial spec debate script.
Sends specs to multiple LLMs for critique using LiteLLM.

Usage:
    echo "spec" | python3 debate.py critique --models gpt-4o
    echo "spec" | python3 debate.py critique --models gpt-4o,gemini/gemini-2.0-flash,xai/grok-3 --doc-type prd
    echo "spec" | python3 debate.py critique --models codex/,gemini/gemini-2.0-flash --doc-type tech
    echo "spec" | python3 debate.py critique --models gpt-4o --focus security
    echo "spec" | python3 debate.py critique --models gpt-4o --persona "security engineer"
    echo "spec" | python3 debate.py critique --models gpt-4o --context ./api.md --context ./schema.sql
    echo "spec" | python3 debate.py critique --models gpt-4o --profile strict-security
    echo "spec" | python3 debate.py critique --models gpt-4o --preserve-intent
    echo "spec" | python3 debate.py critique --models gpt-4o --session my-debate
    python3 debate.py critique --resume my-debate
    echo "spec" | python3 debate.py diff --previous prev.md --current current.md
    echo "spec" | python3 debate.py export-tasks --doc-type prd
    python3 debate.py providers
    python3 debate.py profiles
    python3 debate.py sessions

Supported providers (set corresponding API key; any model ID the provider offers works):
    OpenAI:     OPENAI_API_KEY       syntax: gpt-4o, etc.
    Anthropic:  ANTHROPIC_API_KEY    syntax: claude-sonnet-4-20250514, etc.
    Google:     GEMINI_API_KEY       syntax: gemini/<model>
    xAI:        XAI_API_KEY          syntax: xai/<model>
    Mistral:    MISTRAL_API_KEY      syntax: mistral/<model>
    Groq:       GROQ_API_KEY         syntax: groq/<model>
    OpenRouter: OPENROUTER_API_KEY   syntax: openrouter/<vendor>/<model>
    Codex CLI:  (ChatGPT subscription) models: codex/ (CLI's configured default), or codex/<name> from the /model picker
                Reasoning: --codex-reasoning <effort> (passed through verbatim; omit to use your codex config)
    Copilot CLI: (Copilot subscription) models: copilot/auto, or copilot/<slug>
                Slug: /model picker name lowercased with hyphens (GPT-5.6 Terra -> copilot/gpt-5.6-terra)
    Claude CLI: (Claude subscription) models: claude-cli/ (CLI's configured default), or claude-cli/<name>
                Name: an alias (sonnet, opus, haiku) or full model name; runs isolated from CLAUDE.md context

Document types:
    prd   - Product Requirements Document (business/product focus)
    tech  - Technical Specification / Architecture Document (engineering focus)

Exit codes:
    0 - Ran (per-model errors are reported in the output, check all_agreed)
    1 - Usage or input error
    2 - Missing credentials or session
    3 - Round cap reached without convergence (no models called)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

warnings.filterwarnings("ignore", message="Pydantic serializer warnings")
os.environ["LITELLM_LOG"] = "ERROR"

# models has a friendly import guard for the litellm dependency
from models import (  # noqa: E402
    ModelResponse,
    call_model_text,
    call_models_parallel,
    extract_tasks,
    generate_diff,
    get_critique_summary,
    load_context_files,
)
from prompts import EXPORT_TASKS_PROMPT, get_doc_type_name  # noqa: E402
from providers import (  # noqa: E402
    get_default_model,
    list_focus_areas,
    list_personas,
    list_profiles,
    list_providers,
    load_profile,
    missing_credential_hint,
    save_profile,
    validate_model_credentials,
)
from session import SESSIONS_DIR, SessionState, save_checkpoint  # noqa: E402

DEFAULT_MAX_ROUNDS = 5
# Exit codes: 1 = usage/input error, 2 = credentials or missing session,
# 3 = round cap reached without convergence (needs an explicit user grant).
EXIT_ROUND_CAP = 3


def add_core_arguments(parser: argparse.ArgumentParser) -> None:
    """Add core critique arguments to parser."""
    parser.add_argument(
        "--models",
        "-m",
        default=None,
        help="Comma-separated list of models (e.g., gpt-4o,gemini/gemini-2.0-flash,xai/grok-3)",
    )
    parser.add_argument(
        "--doc-type",
        "-d",
        choices=["prd", "tech"],
        default="tech",
        help="Document type: prd or tech (default: tech)",
    )
    parser.add_argument(
        "--round",
        "-r",
        type=int,
        default=None,
        help="Current round number (default: continues from the session, else 1)",
    )
    parser.add_argument(
        "--max-rounds",
        type=int,
        default=None,
        help=(
            "Hard cap on rounds for this session (default: 5). Stored on the "
            "session; pass a higher value to grant more rounds after the cap "
            "is reached. The last allowed round applies convergence pressure."
        ),
    )


def add_output_arguments(parser: argparse.ArgumentParser) -> None:
    """Add output formatting arguments to parser."""
    parser.add_argument("--json", "-j", action="store_true", help="Output as JSON")


def add_critique_modifiers(parser: argparse.ArgumentParser) -> None:
    """Add critique modification arguments to parser."""
    parser.add_argument(
        "--press",
        "-p",
        action="store_true",
        help="Press models to confirm they read the full document (anti-laziness check)",
    )
    parser.add_argument(
        "--converge",
        action="store_true",
        help=(
            "Final-round mode: ask models to [AGREE] unless something is factually "
            "wrong, contradictory, or unimplementable (applied automatically on "
            "the last allowed round)"
        ),
    )
    parser.add_argument(
        "--focus",
        "-f",
        help="Focus area for critique (security, scalability, performance, ux, reliability, cost)",
    )
    parser.add_argument(
        "--persona",
        help="Persona for critique (security-engineer, oncall-engineer, junior-developer, etc.)",
    )
    parser.add_argument(
        "--context",
        "-c",
        action="append",
        default=[],
        help="Additional context file(s) to include (can be used multiple times)",
    )
    parser.add_argument(
        "--preserve-intent",
        action="store_true",
        help="Require explicit justification for any removal or substantial modification",
    )


def add_session_arguments(parser: argparse.ArgumentParser) -> None:
    """Add session management arguments to parser."""
    parser.add_argument(
        "--session",
        "-s",
        help=(
            "Session ID for state persistence (enables checkpointing, resume, and "
            "round tracking). Reusing an ID continues that session: the round "
            "number advances automatically and the round cap is enforced"
        ),
    )
    parser.add_argument("--resume", help="Resume a previous session by ID")


def add_profile_arguments(parser: argparse.ArgumentParser) -> None:
    """Add profile management arguments to parser."""
    parser.add_argument("--profile", help="Load settings from a saved profile")


def add_diff_arguments(parser: argparse.ArgumentParser) -> None:
    """Add diff command arguments to parser."""
    parser.add_argument("--previous", help="Previous spec file (for diff action)")
    parser.add_argument("--current", help="Current spec file (for diff action)")


def add_codex_arguments(parser: argparse.ArgumentParser) -> None:
    """Add Codex CLI arguments to parser."""
    parser.add_argument(
        "--codex-reasoning",
        default=None,
        help=(
            "Reasoning effort for Codex CLI models, passed through to codex "
            "verbatim (invalid values fail fast at the CLI). Omitted: your "
            "codex config decides."
        ),
    )
    parser.add_argument(
        "--codex-search",
        action="store_true",
        help="Enable web search for Codex CLI models",
    )


def add_misc_arguments(parser: argparse.ArgumentParser) -> None:
    """Add miscellaneous arguments to parser."""
    parser.add_argument(
        "--timeout",
        type=int,
        default=600,
        help="Timeout in seconds for model API/CLI calls (default: 600 = 10 minutes)",
    )


def create_parser() -> argparse.ArgumentParser:
    """Create and configure the argument parser.

    Returns:
        Configured ArgumentParser instance.
    """
    parser = argparse.ArgumentParser(
        description="Adversarial spec debate with multiple LLMs",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  echo "spec" | python3 debate.py critique --models gpt-4o
  echo "spec" | python3 debate.py critique --models gpt-4o --focus security
  echo "spec" | python3 debate.py critique --models gpt-4o --persona "security engineer"
  echo "spec" | python3 debate.py critique --models gpt-4o --context ./api.md
  echo "spec" | python3 debate.py critique --profile my-security-profile
  python3 debate.py diff --previous old.md --current new.md
  echo "spec" | python3 debate.py export-tasks --doc-type prd
  python3 debate.py providers
  python3 debate.py focus-areas
  python3 debate.py personas
  python3 debate.py profiles
  python3 debate.py save-profile myprofile --models gpt-4o,gemini/gemini-2.0-flash --focus security

Document types:
  prd   - Product Requirements Document (business/product focus)
  tech  - Technical Specification / Architecture Document (engineering focus)
        """,
    )

    # Positional arguments
    parser.add_argument(
        "action",
        choices=[
            "critique",
            "providers",
            "diff",
            "export-tasks",
            "focus-areas",
            "personas",
            "profiles",
            "save-profile",
            "sessions",
        ],
        help="Action to perform",
    )
    parser.add_argument(
        "profile_name",
        nargs="?",
        help="Profile name (for save-profile action)",
    )

    # Add argument groups
    add_core_arguments(parser)
    add_output_arguments(parser)
    add_critique_modifiers(parser)
    add_session_arguments(parser)
    add_profile_arguments(parser)
    add_diff_arguments(parser)
    add_codex_arguments(parser)
    add_misc_arguments(parser)

    return parser


def handle_info_command(args: argparse.Namespace) -> bool:
    """Handle info commands (providers, focus-areas, personas, profiles, sessions).

    Args:
        args: Parsed command-line arguments.

    Returns:
        True if command was handled, False otherwise.
    """
    if args.action == "providers":
        list_providers()
        return True

    if args.action == "focus-areas":
        list_focus_areas()
        return True

    if args.action == "personas":
        list_personas()
        return True

    if args.action == "profiles":
        list_profiles()
        return True

    if args.action == "sessions":
        sessions = SessionState.list_sessions()
        print("Saved Sessions:\n")
        if not sessions:
            print("  No sessions found.")
            print(f"\n  Sessions are stored in: {SESSIONS_DIR}")
            print("\n  Start a session with: --session <name>")
        else:
            for s in sessions:
                print(f"  {s['id']}")
                print(f"    round: {s['round']}, type: {s['doc_type']}")
                print(
                    f"    updated: {s['updated_at'][:19] if s['updated_at'] else 'unknown'}"
                )
                print()
        return True

    return False


def handle_utility_command(args: argparse.Namespace) -> bool:
    """Handle utility commands (save-profile, diff).

    Args:
        args: Parsed command-line arguments.

    Returns:
        True if command was handled, False otherwise.
    """
    if args.action == "save-profile":
        if not args.profile_name:
            print("Error: Profile name required", file=sys.stderr)
            sys.exit(1)
        config = {
            "models": args.models,
            "doc_type": args.doc_type,
            "focus": args.focus,
            "persona": args.persona,
            "context": args.context,
            "preserve_intent": args.preserve_intent,
        }
        save_profile(args.profile_name, config)
        return True

    if args.action == "diff":
        if not args.previous or not args.current:
            print("Error: --previous and --current required for diff", file=sys.stderr)
            sys.exit(1)
        try:
            prev_content = Path(args.previous).read_text()
            curr_content = Path(args.current).read_text()
            diff = generate_diff(prev_content, curr_content)
            if diff:
                print(diff)
            else:
                print("No differences found.")
        except OSError as e:
            print(f"Error reading files: {e}", file=sys.stderr)
            sys.exit(1)
        return True

    return False


def apply_profile(args: argparse.Namespace) -> None:
    """Apply profile settings to args if --profile specified.

    Args:
        args: Parsed command-line arguments (modified in place).
    """
    if not args.profile:
        return

    profile = load_profile(args.profile)
    if "models" in profile and args.models is None:
        args.models = profile["models"]
    if "doc_type" in profile and args.doc_type == "tech":
        args.doc_type = profile["doc_type"]
    if "focus" in profile and not args.focus:
        args.focus = profile["focus"]
    if "persona" in profile and not args.persona:
        args.persona = profile["persona"]
    if "context" in profile and not args.context:
        args.context = profile["context"]
    if profile.get("preserve_intent") and not args.preserve_intent:
        args.preserve_intent = profile["preserve_intent"]


def parse_models(args: argparse.Namespace) -> list[str]:
    """Parse and validate models list from args.

    Args:
        args: Parsed command-line arguments.

    Returns:
        List of model identifiers.
    """
    # If no models specified, use default based on available API keys
    if args.models is None:
        default_model = get_default_model()
        if default_model is None:
            print(
                "Error: No API keys configured and no models specified.",
                file=sys.stderr,
            )
            print(
                "\nSet an API key (e.g. OPENAI_API_KEY), install a supported CLI"
                " (codex, copilot), or specify models explicitly: --models gpt-4o",
                file=sys.stderr,
            )
            print(
                "\nRun 'python3 debate.py providers' to see all providers and which credentials are set.",
                file=sys.stderr,
            )
            sys.exit(2)
        args.models = default_model

    models = [m.strip() for m in args.models.split(",") if m.strip()]
    if not models:
        print("Error: No models specified", file=sys.stderr)
        sys.exit(1)
    return models


def handle_export_tasks(
    args: argparse.Namespace,
    models: list[str],
) -> None:
    """Handle export-tasks action.

    Args:
        args: Parsed command-line arguments.
        models: List of model identifiers.
    """
    spec = sys.stdin.read().strip()
    if not spec:
        print("Error: No spec provided via stdin", file=sys.stderr)
        sys.exit(1)

    doc_type_name = get_doc_type_name(args.doc_type)
    prompt = EXPORT_TASKS_PROMPT.format(doc_type_name=doc_type_name, spec=spec)

    try:
        content = call_model_text(
            model=models[0],
            user_message=prompt,
            codex_reasoning=args.codex_reasoning,
            timeout=args.timeout,
        )
        tasks = extract_tasks(content)

        if args.json:
            print(json.dumps({"tasks": tasks}, indent=2))
        else:
            print(f"\n=== Extracted {len(tasks)} Tasks ===\n")
            for i, task in enumerate(tasks, 1):
                print(
                    f"{i}. [{task.get('type', 'task')}] [{task.get('priority', 'medium')}] {task.get('title', 'Untitled')}"
                )
                if task.get("description"):
                    print(f"   {task['description'][:100]}...")
                if task.get("acceptance_criteria"):
                    print(
                        f"   Acceptance criteria: {len(task['acceptance_criteria'])} items"
                    )
                print()
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


def load_or_resume_session(
    args: argparse.Namespace, models: list[str]
) -> tuple[str, Optional[SessionState], list[str]]:
    """Load session from resume or stdin, creating or continuing a session.

    Three paths:
    - ``--resume ID``: spec and all configuration come from the stored session.
    - ``--session ID`` where ID already exists: the spec comes from stdin (the
      host's revision) but round number, round cap, and history continue from
      the stored session, so the cap is enforced across calls.
    - ``--session ID`` new, or no session: fresh state, round 1 unless
      ``--round`` says otherwise.

    An explicit ``--round`` always wins. An explicit ``--max-rounds`` updates
    the stored cap (this is how the user grants more rounds).

    Args:
        args: Parsed command-line arguments.
        models: List of model identifiers.

    Returns:
        Tuple of (spec, session_state, models).
    """
    session_state = None

    if args.resume:
        try:
            session_state = SessionState.load(args.resume)
        except FileNotFoundError as e:
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(2)
        print(
            f"Resuming session '{args.resume}' at round {session_state.round}",
            file=sys.stderr,
        )
        spec = session_state.spec
        args.doc_type = session_state.doc_type
        args.models = ",".join(session_state.models)
        if session_state.focus:
            args.focus = session_state.focus
        if session_state.persona:
            args.persona = session_state.persona
        if session_state.preserve_intent:
            args.preserve_intent = session_state.preserve_intent
        models = session_state.models
    else:
        spec = sys.stdin.read().strip()
        if not spec:
            print("Error: No spec provided via stdin", file=sys.stderr)
            sys.exit(1)
        if args.session and SessionState.exists(args.session):
            session_state = SessionState.load(args.session)
            print(
                f"Continuing session '{args.session}' at round {session_state.round}",
                file=sys.stderr,
            )

    if session_state:
        if args.round is None:
            args.round = session_state.round
        if args.max_rounds is None:
            args.max_rounds = session_state.max_rounds
        else:
            session_state.max_rounds = args.max_rounds
    else:
        if args.round is None:
            args.round = 1
        if args.max_rounds is None:
            args.max_rounds = DEFAULT_MAX_ROUNDS

    if args.session and not session_state:
        session_state = SessionState(
            session_id=args.session,
            spec=spec,
            round=args.round,
            doc_type=args.doc_type,
            models=models,
            focus=args.focus,
            persona=args.persona,
            preserve_intent=args.preserve_intent,
            max_rounds=args.max_rounds,
            created_at=datetime.now().isoformat(),
        )
        session_state.save()
        print(f"Session '{args.session}' created", file=sys.stderr)

    return spec, session_state, models


def enforce_round_cap(
    args: argparse.Namespace, session_state: Optional[SessionState]
) -> None:
    """Refuse to run past the round cap; exit with EXIT_ROUND_CAP.

    The cap is enforced in engine state so a host that keeps looping "until
    convergence" physically cannot run away with the user's quota. Granting
    more rounds requires an explicit, higher ``--max-rounds``.
    """
    if args.round <= args.max_rounds:
        return

    print(
        f"Error: round cap reached — round {args.round} requested, cap is "
        f"{args.max_rounds}. The debate did not converge.",
        file=sys.stderr,
    )
    unresolved = session_state.unresolved() if session_state else []
    if unresolved:
        print("\nUnresolved objections from the last round:", file=sys.stderr)
        for item in unresolved:
            summary = " ".join(item["summary"].split()) or "(no summary recorded)"
            print(f"  - {item['model']}: {summary}", file=sys.stderr)
    print(
        "\nSTOP. Do not run another round on your own. Present the unresolved "
        "objections above (and your own) to the user, along with the current "
        "document, and let them choose: accept the document as-is, revise it "
        "themselves, or grant more rounds.\nIf the user explicitly grants more "
        f"rounds, rerun with --max-rounds N where N > {args.max_rounds}. In a "
        "non-interactive run, write the current document and report "
        "non-convergence instead.",
        file=sys.stderr,
    )
    sys.exit(EXIT_ROUND_CAP)


def run_critique(
    args: argparse.Namespace,
    spec: str,
    models: list[str],
    session_state: Optional[SessionState],
    context: Optional[str],
) -> None:
    """Execute the critique workflow and output results.

    Args:
        args: Parsed command-line arguments.
        spec: The specification to critique.
        models: List of model identifiers.
        session_state: Optional session state for persistence.
        context: Optional context string.
    """
    final_round = args.round >= args.max_rounds
    converge = args.converge or (final_round and not args.press)
    args.converge = converge
    if args.press:
        mode = "pressing for confirmation"
    elif converge:
        mode = "final round: convergence pressure"
    else:
        mode = "critiquing"
    focus_info = f" (focus: {args.focus})" if args.focus else ""
    persona_info = f" (persona: {args.persona})" if args.persona else ""
    preserve_info = " (preserve-intent)" if args.preserve_intent else ""
    search_info = " (search)" if args.codex_search else ""
    print(
        f"Calling {len(models)} model(s) ({mode}){focus_info}{persona_info}{preserve_info}{search_info}: {', '.join(models)}...",
        file=sys.stderr,
    )

    results = call_models_parallel(
        models,
        spec,
        args.round,
        args.doc_type,
        args.press,
        args.focus,
        args.persona,
        context,
        args.preserve_intent,
        args.codex_reasoning,
        args.codex_search,
        args.timeout,
        converge,
    )

    errors = [r for r in results if r.error]
    for err_result in errors:
        print(
            f"Warning: {err_result.model} returned error: {err_result.error}",
            file=sys.stderr,
        )

    successful = [r for r in results if not r.error]
    all_agreed = all(r.agreed for r in successful) if successful else False

    session_id = session_state.session_id if session_state else args.session
    if session_id or args.session:
        save_checkpoint(spec, args.round, session_id)

    latest_spec = spec
    for r in successful:
        if r.spec:
            latest_spec = r.spec
            break

    if session_state:
        session_state.spec = latest_spec
        session_state.round = args.round + 1
        session_state.history.append(
            {
                "round": args.round,
                "all_agreed": all_agreed,
                "models": [
                    {
                        "model": r.model,
                        "agreed": r.agreed,
                        "error": r.error,
                        "summary": (
                            ""
                            if r.agreed or r.error
                            else get_critique_summary(r.response)
                        ),
                    }
                    for r in results
                ],
            }
        )
        session_state.save()

    output_results(args, results, models, all_agreed, session_state)


def output_results(
    args: argparse.Namespace,
    results: list[ModelResponse],
    models: list[str],
    all_agreed: bool,
    session_state: Optional[SessionState],
) -> None:
    """Output critique results in JSON or text format.

    Args:
        args: Parsed command-line arguments.
        results: List of model responses.
        models: List of model identifiers.
        all_agreed: Whether all models agreed.
        session_state: Optional session state.
    """
    if args.json:
        output: dict[str, Any] = {
            "all_agreed": all_agreed,
            "round": args.round,
            "max_rounds": args.max_rounds,
            "final_round": args.round >= args.max_rounds,
            "cap_reached": not all_agreed and args.round >= args.max_rounds,
            "doc_type": args.doc_type,
            "models": models,
            "focus": args.focus,
            "persona": args.persona,
            "preserve_intent": args.preserve_intent,
            "session": session_state.session_id if session_state else args.session,
            "results": [
                {
                    "model": r.model,
                    "agreed": r.agreed,
                    "response": r.response,
                    "spec": r.spec,
                    "error": r.error,
                    "input_tokens": r.input_tokens,
                    "output_tokens": r.output_tokens,
                }
                for r in results
            ],
        }
        print(json.dumps(output, indent=2))
    else:
        doc_type_name = get_doc_type_name(args.doc_type)
        final_tag = " — final round" if args.round >= args.max_rounds else ""
        print(
            f"\n=== Round {args.round}/{args.max_rounds} Results ({doc_type_name}){final_tag} ===\n"
        )

        for r in results:
            print(f"--- {r.model} ---")
            if r.error:
                print(f"ERROR: {r.error}")
            elif r.agreed:
                notes = get_critique_summary(r.response, max_length=2000)
                notes = notes.replace("[AGREE]", "").strip()
                if notes:
                    print(notes)
                print("[AGREE]")
            else:
                print(r.response)
            print()

        if all_agreed:
            print("=== ALL MODELS AGREE ===")
        else:
            successful = [r for r in results if not r.error]
            agreed_models = [r.model for r in successful if r.agreed]
            disagreed_models = [r.model for r in successful if not r.agreed]
            if agreed_models:
                print(f"Agreed: {', '.join(agreed_models)}")
            if disagreed_models:
                print(f"Critiqued: {', '.join(disagreed_models)}")
            if args.round >= args.max_rounds:
                print(
                    f"\n=== ROUND CAP REACHED ({args.round}/{args.max_rounds}) WITHOUT CONVERGENCE ===\n"
                    "STOP. Do not run another round on your own. Present the "
                    "outstanding objections above (and your own) to the user "
                    "with the current document and let them choose: accept, "
                    "revise, or explicitly grant more rounds (then rerun with "
                    f"--max-rounds N, N > {args.max_rounds}). Non-interactive: "
                    "write the current document and report non-convergence."
                )


def validate_models_before_run(models: list[str]) -> None:
    """
    Validate that models have required credentials before running critique.

    Args:
        models: List of model identifiers.
    """
    valid, invalid = validate_model_credentials(models)

    if invalid:
        print("Error: The following models lack required API keys:", file=sys.stderr)
        for model in invalid:
            print(f"  - {model} ({missing_credential_hint(model)})", file=sys.stderr)

        print(
            "\nRun 'python3 debate.py providers' to see which API keys are configured.",
            file=sys.stderr,
        )
        sys.exit(2)


def main() -> None:
    """Entry point for the debate CLI."""
    parser = create_parser()
    args = parser.parse_args()

    if handle_info_command(args):
        return

    if handle_utility_command(args):
        return

    apply_profile(args)
    models = parse_models(args)
    context = load_context_files(args.context) if args.context else None

    # Validate models have required credentials
    validate_models_before_run(models)

    if args.action == "export-tasks":
        handle_export_tasks(args, models)
        return

    spec, session_state, models = load_or_resume_session(args, models)
    enforce_round_cap(args, session_state)
    run_critique(args, spec, models, session_state, context)


if __name__ == "__main__":
    main()
