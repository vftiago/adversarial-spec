# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

### Added

- Hard round cap, enforced in engine state. `--max-rounds N` (default 5) is stored on the session; reusing `--session ID` with a new spec on stdin now *continues* that session, so the round number advances automatically instead of every call reporting "Round 1". A call past the cap refuses with exit code 3, prints each model's unresolved objection from the last round, and instructs the host to present them to the user — more rounds require an explicit, higher `--max-rounds` on the same session. Motivated by a real run where a codex host reasoned past SKILL.md's advisory cap because the prompt said "until convergence" and burned the whole ChatGPT usage quota; the cap now binds in the engine, not in prose. `--round` is now an override (default: session round, else 1) rather than something the host has to track
- Convergence pressure on the last allowed round. A new final-round prompt (`--converge`, applied automatically on round N of N) makes opponents work through an explicit checklist — contradictions, factual errors, unimplementable requirements, each quoted or `NONE` — and output `[AGREE]` unless one is found, filing everything else under "Non-blocking notes". Tuned live against `claude-cli/haiku`: a first draft rubber-stamped a planted contradiction, a second refused a clean spec through the "unimplementable" door for a missing error-body schema; the shipped wording catches the contradiction and agrees on the clean spec with notes. `--press` takes precedence when both apply
- SKILL.md makes the cap absolute: a general "until convergence" instruction does not raise it, every critique call must carry `--session` and `--max-rounds`, each review cycle gets a fresh session ID, and at the cap the host stops, writes the document, presents the objections, and offers accept / revise / continue — only an explicit "continue" grants more rounds (non-interactive: report and end)

- Claude CLI support: models prefixed with `claude-cli/` are routed through `claude -p` on a Claude subscription, letting non-Claude hosts field Claude opponents without an `ANTHROPIC_API_KEY`. Bare `claude-cli/` uses the CLI's configured default; aliases and full model names pass through to `claude --model`, with unknown or plan-gated models failing fast. Critiques run isolated (neutral cwd, `--setting-sources ""`, `--tools ""`) so project CLAUDE.md/AGENTS.md context can't leak into the independent review

- Codex CLI as a third supported host (alongside Claude Code and Copilot CLI): codex adopted Claude Code's plugin format, so `codex plugin marketplace add` reads the repo's `.claude-plugin/marketplace.json` unmodified and `codex plugin add` lands the skill under `~/.codex/plugins/cache/`. The `DEBATE_PY` find path now searches `~/.codex`, and SKILL.md's shared-quota rule names the codex-host footgun explicitly (a Codex host must not field `codex/` opponents; `codex/` is a common auto-detect default, so a Codex host should always pass an explicit `--models` list). Verified end-to-end on codex 0.143.0: a non-interactive `codex exec` host drove a five-round debate against `claude-cli/haiku` through the full skill process — faithful SKILL.md following, active-participant critiques (including a justified rejection of an opponent claim), and a complete final tech spec — with only the closing summary cut short by a ChatGPT usage-limit wall

### Changed

- CI installs the pinned dependencies from `requirements.txt` and `requirements-dev.txt` instead of unpinned latest. The first run on the fork installed litellm 1.98.0, which imports `typing.NotRequired` and so cannot load on Python 3.10; the pinned 1.80.13 works. The litellm import guard now only reports "not installed" when the `litellm` module itself is missing — a broken transitive import inside litellm propagates as the real error instead of being masked
- Documented auth precedence between exported API keys and CLI logins, verified live: Claude CLI prefers an exported `ANTHROPIC_API_KEY` over its claude.ai login (so `claude-cli/` opponents bill the key, and a bad key hangs to the timeout), while Codex and Copilot use their login state regardless. SKILL.md's "Troubleshooting Auth Conflicts" section — which described a "both a token and an API key are set" error that current Claude CLI no longer raises — is replaced by an "Auth Precedence" section covering all three CLIs and telling the host to warn the user before fielding `claude-cli/` opponents with the key set
- Migration notes for the round cap: the cap also applies to sessionless calls — `--round 6` with the default cap of 5 exits 3 without calling any model, so scripts that tracked rounds themselves must pass `--max-rounds`. Pre-existing session files carry their stored `round` into the new cap (they load with `max_rounds` = 5); start a fresh session ID for a new debate. Flags removed earlier in this cycle (`--telegram`, `--poll-timeout`, `--rounds`, `--show-cost`, `--region`, the `bedrock` action, `gemini-cli/` models) now fail at argument parsing with exit 2
- Text output shows `Round r/N` and marks the final round; when a model agrees, its notes (press verification or final-round non-blocking notes) are printed above `[AGREE]` instead of being hidden. JSON output gains `max_rounds`, `final_round`, and `cap_reached`
- Session history entries now record a summary of each model's critique, so the cap message can say what is unresolved
- README's API Opponents section now says where keys come from — the process environment (`export` in a shell profile, or direnv for per-project scoping) — and states explicitly that a project `.env` file is not read, which previously had to be inferred
- SKILL.md no longer carries CLI install instructions and explicitly forbids the host from installing transports itself: a missing CLI fails fast, and the host relays the install hint from the `providers` output or pre-flight error — installation is the user's decision. The focus-area and persona enumerations (duplicates of `focus-areas`/`personas` command output) are replaced with pointers to those commands
- README restructured around the two opponent transports: a CLI-first quick start (zero config with an installed agent CLI), a "CLI Opponents" section, and a provider-neutral "API Opponents" section. The dedicated OpenRouter section is gone — aggregator and native keys are presented as equal options with the trade-offs left to the user. Per-CLI install instructions are gone too (matching their earlier removal from SKILL.md): installing and authenticating agent CLIs is the user's business, a missing transport fails fast with a hint, and the only install the README documents is the skill's own
- All CLI adapters now run their subprocess from a neutral, empty temporary directory, extending the isolation the Claude CLI adapter shipped with: project instruction files (`AGENTS.md`, `.github/copilot-instructions.md`, `CLAUDE.md`) can no longer steer the "independent" critique, and codex's workspace write access is confined to a throwaway directory instead of the caller's project. Global per-user instruction files (e.g. `~/.codex/AGENTS.md`) remain outside our control
- Model dispatch is consolidated behind an adapter registry: `CLI_PROVIDERS` (availability, install hints, defaults) and a matching prefix→adapter table, with litellm as the single no-prefix fallback. `call_single_model` and `call_model_text` now share one dispatch point and one retry loop instead of four hand-rolled copies; validation, the providers listing, auto-detect defaults, and missing-credential hints all read the same table
- A missing CLI binary now fails fast with the install hint instead of being retried three times with exponential backoff

- Model names are no longer enumerated in code or docs: bare `codex/` now omits `--model` so the Codex CLI's own configured default is used (and is the auto-detect default, like `copilot/auto`), and provider docs show prefix syntax with a single example instead of model lists that go stale
- `--codex-reasoning` now accepts `minimal`, which the docs already claimed but the argument parser rejected. Note: `minimal` can be rejected upstream (HTTP 400) if the Codex config enables tools like web search that require higher reasoning effort
- `--codex-reasoning` no longer forces `xhigh`: when the flag is omitted, no reasoning override is passed and the Codex CLI's own config decides (users who never touched their codex config drop from forced-`xhigh` to codex's stock default). A given value is passed through verbatim with no argparse `choices` enumeration of vendor-defined levels — invalid values fail fast at the CLI. The "xhigh gives deeper critiques" recommendation moved to docs prose
- Codex CLI invocation uses `--sandbox workspace-write` instead of the `--full-auto` alias, which codex 0.143.0 deprecated

### Removed

- AWS Bedrock support: the `bedrock` subcommand family, the global config file at `~/.claude/adversarial-spec/config.json`, the friendly-name model map, `--region`, and the `bedrock_mode` routing in the dispatchers, along with related tests and docs. Users who need Bedrock can still pass `bedrock/<model-id>` model names with standard AWS environment variables — litellm supports Bedrock natively; it is just no longer configured, documented, or tested here
- Telegram integration: `telegram_bot.py`, the `send-final` action, and the `--telegram`, `--poll-timeout`, and `--rounds` flags, along with related tests and documentation
- Cost calculation: the hardcoded `MODEL_COSTS` pricing table, `CostTracker`, the `--show-cost` flag, and `cost` fields in output, along with related tests and documentation. Token counts are still reported where the transport returns real ones (API usage fields, Codex JSONL); the character-count estimates for Gemini CLI are gone
- Gemini CLI support: the `gemini-cli/` adapter, routing, availability checks, and docs, along with related tests. Google discontinued Gemini Code Assist for individuals, so gemini-cli headless auth fails with `IneligibleTierError`. The API-key path (`gemini/` via `GEMINI_API_KEY`) is unaffected

### Fixed

- `openrouter/` models now get pre-flight key validation; the prefix was missing from the validation map, so a missing `OPENROUTER_API_KEY` only surfaced as a call-time error. Docs now also explain that providers outside the table (any litellm-supported provider) work via litellm's own env-var discovery, without pre-flight validation

- Added `--skip-git-repo-check` flag to Codex CLI calls for non-git directory support
- Script paths now use dynamic lookup to work with both manual and marketplace installations
- Replaced hardcoded `gpt-4o` default model with dynamic detection based on available API keys
- Added pre-flight validation to check that models have required API keys before running critique
- Added clear error messages when API keys are missing, showing which key is needed for each model
- Fixed model selection to prioritize available providers in order: Bedrock, OpenAI, Anthropic, Google, xAI, etc.
- Added documentation for resolving Claude Code auth conflicts (claude.ai token vs ANTHROPIC_API_KEY)
- Updated documentation to include Anthropic provider in supported models table

### Changed

- `--models` argument now auto-detects default model from available API keys instead of assuming `gpt-4o`
- Script now fails fast with helpful error messages if no API keys are configured
- Profile loading now correctly handles the new dynamic default model selection

### Added

- New `get_available_providers()` function to detect configured API keys
- New `get_default_model()` function to select appropriate default based on available keys
- New `validate_model_credentials()` function to pre-validate model API key requirements
- Comprehensive test coverage for new validation functions (11 new tests, 297 total)

## [1.0.0] - 2025-01-11

### Added

- Multi-model adversarial debate for spec refinement
- Support for multiple LLM providers via LiteLLM:
  - OpenAI (gpt-4o, gpt-4-turbo, o1)
  - Google (gemini/gemini-2.0-flash, gemini/gemini-pro)
  - xAI (xai/grok-3, xai/grok-beta)
  - Mistral (mistral/mistral-large, mistral/codestral)
  - Groq (groq/llama-3.3-70b-versatile)
  - Deepseek (deepseek/deepseek-chat)
  - Zhipu (zhipu/glm-4, zhipu/glm-4-plus)
- Codex CLI integration for ChatGPT subscription models
- AWS Bedrock integration for enterprise users
- OpenAI-compatible endpoint support for local/self-hosted models
- Document types: PRD (product) and Tech Spec (engineering)
- Interview mode for in-depth requirements gathering
- Claude's active participation in debates alongside opponent models
- Early agreement verification to prevent rubber-stamping
- User review period with change request workflow
- PRD to Tech Spec flow for complete documentation
- Critique focus modes: security, scalability, performance, ux, reliability, cost
- Professional personas: security-engineer, oncall-engineer, junior-developer, qa-engineer, etc.
- Context injection for existing documents
- Session persistence and resume functionality
- Auto-checkpointing for rollback capability
- Preserve intent mode requiring justification for removals
- Cost tracking with per-model breakdown
- Saved profiles for frequently used configurations
- Diff between spec versions
- Export to task list (with JSON output option)
- Telegram integration for async notifications and human-in-the-loop feedback
- Retry with exponential backoff for API resilience
- Response validation warnings for malformed outputs

### Technical

- Modular codebase: debate.py, models.py, providers.py, session.py, prompts.py, telegram_bot.py
- Full type hints with py.typed marker
- Google-style docstrings
- Input validation for security-sensitive operations
- Structured logging for exception handling
- Unit tests with pytest (194 tests, 91% coverage)
- CI workflow with linting (ruff), type checking (mypy), tests with coverage threshold
- Pre-commit hooks for code quality
