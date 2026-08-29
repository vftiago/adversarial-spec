---
name: adversarial-spec
description: Iteratively refine a product spec by debating with multiple LLMs (GPT, Gemini, Grok, etc.) until all models agree. Use when user wants to write or refine a specification document using adversarial development.
allowed-tools: Bash, Read, Write, AskUserQuestion
---

# Adversarial Spec Development

Generate and refine specifications through iterative debate with multiple LLMs until all models reach consensus.

**Important: you (the host agent — the agent reading this document) are an active participant in this debate, not just an orchestrator.** You will provide your own critiques, challenge opponent models, and contribute substantive improvements alongside the external models. Make this clear to the user throughout the process.

## Locating the Scripts

The `debate.py` script lives next to this file. Resolve its path once, checking project-local skill directories first, then personal ones:

```bash
DEBATE_PY="$(find .claude .github .agents ~/.claude ~/.codex ~/.copilot ~/.agents -name debate.py -path '*adversarial-spec*' 2>/dev/null | head -1)"
```

The command examples below use `"$DEBATE_PY"`. Shell state does not persist between commands, so either prepend this assignment to each invocation or substitute the resolved absolute path directly.

## Requirements

- Python 3.10+ with `litellm` package installed
- API key for at least one provider (set via environment variable), OR CLI tools (codex, copilot, claude) installed

**IMPORTANT: Do NOT install the `llm` package (Simon Willison's tool).** This skill uses `litellm` for API providers and dedicated CLI tools (`codex`, `copilot`, `claude`) for subscription-based models. Installing `llm` is unnecessary and may cause confusion.

**Never install a CLI transport yourself.** If a CLI isn't installed, that transport is simply unavailable: don't offer its models, and if the user asks for one, relay the install instructions from the `providers` output or the pre-flight error and let the user decide — installing software on their machine is their call, not yours.

## Supported Providers

Opponents reach models over two transports with different support semantics:

**CLI transports (exhaustive list).** Each is a dedicated adapter; these three prefixes are the only CLI transports that exist. No API key needed — each CLI authenticates via its own login state.

| Transport   | Funded By              | Model Syntax                                |
|-------------|------------------------|---------------------------------------------|
| Codex CLI   | ChatGPT subscription   | `codex/` (CLI's default), or `codex/<name>` from the `/model` picker |
| Copilot CLI | Copilot subscription   | `copilot/auto`, or `copilot/<slug>` from the `/model` picker |
| Claude CLI  | Claude subscription    | `claude-cli/` (CLI's default), or `claude-cli/<name>` (alias or full name) |

**API providers (open set; table = pre-flight tier).** Any model ID the provider offers works — the name is passed through verbatim, so the table shows prefix syntax, not supported models. Nor is it a support boundary: it lists the providers with pre-flight key validation and auto-detection. Any other litellm-supported provider works too if the user sets the env var litellm expects and uses litellm's model prefix (e.g. `PERPLEXITY_API_KEY` + `perplexity/<model>`); a missing key then surfaces at call time rather than pre-flight.

| Provider   | API Key Env Var        | Model Syntax                                |
|------------|------------------------|---------------------------------------------|
| OpenAI     | `OPENAI_API_KEY`       | bare model ID, e.g. `gpt-4o`                |
| Anthropic  | `ANTHROPIC_API_KEY`    | bare model ID, e.g. `claude-sonnet-4-20250514` |
| Google     | `GEMINI_API_KEY`       | `gemini/<model>`                            |
| xAI        | `XAI_API_KEY`          | `xai/<model>`                               |
| Mistral    | `MISTRAL_API_KEY`      | `mistral/<model>`                           |
| Groq       | `GROQ_API_KEY`         | `groq/<model>`                              |
| OpenRouter | `OPENROUTER_API_KEY`   | `openrouter/<vendor>/<model>`               |
| Deepseek   | `DEEPSEEK_API_KEY`     | `deepseek/<model>`                          |
| Zhipu      | `ZHIPUAI_API_KEY`      | `zhipu/<model>`                             |

**Codex CLI notes:**
- Models: bare `codex/` uses the CLI's own configured default model (no name to go stale); or any entry from the interactive `/model` picker — the name is passed through to `codex --model`, and invalid names fail fast
- Reasoning effort: `--codex-reasoning <effort>`, passed through verbatim (invalid values fail fast at the CLI). Omit it to let the user's codex config decide; pass `xhigh` when the user wants the deepest critiques and accepts the latency
- Web search: `--codex-search` (enables web search for current information)
- Critiques run from a neutral cwd, so project AGENTS.md can't steer the review and workspace writes are confined to a throwaway directory

**Copilot CLI notes:**
- Models: `auto` (always valid), or any entry from the interactive `/model` picker — lowercase the display name, hyphens for spaces (e.g. GPT-5.6 Terra -> `gpt-5.6-terra`). There is no non-interactive model listing; invalid names fail fast without consuming quota.
- Critiques run from a neutral cwd, so project copilot-instructions.md/AGENTS.md can't steer the review

**Claude CLI notes:**
- Models: bare `claude-cli/` uses the CLI's own configured default model; or an alias (`sonnet`, `opus`, `haiku`) or full model name passed through to `claude --model`. Unknown or plan-gated models fail fast before any inference.
- Critiques run isolated (neutral cwd, settings and tools disabled) so project CLAUDE.md/AGENTS.md context can't leak into the independent review
- Mainly useful on non-Claude hosts: a Claude Code host fielding `claude-cli/` opponents would spend its own quota
- If `ANTHROPIC_API_KEY` is exported, Claude CLI uses it instead of the login (see Auth Precedence below): critiques bill the key, and a bad key hangs to the timeout

Run `python3 "$DEBATE_PY" providers` to see which transports are installed and which keys are set; its output (and the pre-flight error for a missing transport) includes install instructions to relay to the user.

## Auth Precedence: Exported API Keys vs CLI Logins

Opponent CLIs inherit the environment `debate.py` runs in. If a user exports a vendor's API key for litellm opponents and also fields that vendor's CLI as an opponent, the CLI may pick the key over its login. Verified behavior:

| CLI | Env var | Behavior when the var is set |
|-----|---------|------------------------------|
| Claude CLI (`claude-cli/`) | `ANTHROPIC_API_KEY` | **Key takes precedence over the claude.ai login** (claude 2.1.x prints a warning, not an error). Critiques bill the API key, not the subscription — which defeats the point of `claude-cli/`. An invalid or expired key does not fail fast: the call hangs until `--timeout`. |
| Codex CLI (`codex/`) | `OPENAI_API_KEY` | Login state is used; the key is ignored. |
| Copilot CLI (`copilot/`) | `GH_TOKEN`, `GITHUB_TOKEN`, `COPILOT_GITHUB_TOKEN` | Login state is used; a bogus token is ignored. No per-token billing mode exists. |

**What to do:** if `ANTHROPIC_API_KEY` is set and the user selects `claude-cli/` opponents, tell the user before running: either unset the key for this run (`env -u ANTHROPIC_API_KEY python3 "$DEBATE_PY" ...`) or use Anthropic API model names (`claude-sonnet-4-...`) instead of `claude-cli/` so the billing is what they expect. If a `claude-cli/` opponent times out with no other explanation, check for this variable first.

The same precedence applies to Claude Code as the *host*: with `ANTHROPIC_API_KEY` exported, the host itself runs on the key rather than the claude.ai login. Older versions reported this as an error ("Both a token and an API key are set"); current versions warn and proceed with the key.

## Document Types

Ask the user which type of document they want to produce:

### PRD (Product Requirements Document)

Business and product-focused document for stakeholders, PMs, and designers.

**Structure:**
- Executive Summary
- Problem Statement / Opportunity
- Target Users / Personas
- User Stories / Use Cases
- Functional Requirements
- Non-Functional Requirements
- Success Metrics / KPIs
- Scope (In/Out)
- Dependencies
- Risks and Mitigations
- Timeline / Milestones (optional)

**Critique Criteria:**
1. Clear problem definition with evidence
2. Well-defined user personas with real pain points
3. User stories follow proper format (As a... I want... So that...)
4. Measurable success criteria
5. Explicit scope boundaries
6. Realistic risk assessment
7. No technical implementation details (that's for tech spec)

### Technical Specification / Architecture Document

Engineering-focused document for developers and architects.

**Structure:**
- Overview / Context
- Goals and Non-Goals
- System Architecture
- Component Design
- API Design (endpoints, request/response schemas)
- Data Models / Database Schema
- Infrastructure Requirements
- Security Considerations
- Error Handling Strategy
- Performance Requirements / SLAs
- Observability (logging, metrics, alerting)
- Testing Strategy
- Deployment Strategy
- Migration Plan (if applicable)
- Open Questions / Future Considerations

**Critique Criteria:**
1. Clear architectural decisions with rationale
2. Complete API contracts (not just endpoints, but full schemas)
3. Data model handles all identified use cases
4. Security threats identified and mitigated
5. Error scenarios enumerated with handling strategy
6. Performance targets are specific and measurable
7. Deployment is repeatable and reversible
8. No ambiguity an engineer would need to resolve

## Process

### Step 0: Gather Input and Offer Interview Mode

Ask the user:

1. **Document type**: "PRD" or "tech"
2. **Starting point**:
   - Path to existing file (e.g., `./docs/spec.md`, `~/projects/auth-spec.md`)
   - Or describe what to build (user provides concept, you draft the document)
3. **Round cap per cycle** (default: 5):
   > "How many debate rounds should a cycle run at most before I stop and check in with you? (default: 5)"
   - Each round costs one call per opponent model plus your own synthesis, so this is the user's cost/quota budget — a debate that overruns it can exhaust a subscription's usage window mid-run
   - If the user stated a number in their request, use it without asking. A general instruction such as "debate until convergence" or "keep going until they agree" is NOT a number — it does not raise or remove the cap; use the default
   - In a non-interactive run where you cannot ask, use the default unless the prompt specifies a number
   - The cap is enforced by `debate.py` itself (see Convergence Rules): pass it as `--max-rounds N` on every critique call
4. **Interview mode** (optional):
   > "Would you like to start with an in-depth interview session before the adversarial debate? This helps ensure all requirements, constraints, and edge cases are captured upfront."

### Step 0.5: Interview Mode (If Selected)

If the user opts for interview mode, conduct a comprehensive interview by asking the user structured questions (use your harness's question tool if it has one). This is NOT a quick Q&A; it's a thorough requirements gathering session.

**If an existing spec file was provided:**
- Read the file first
- Use it as the basis for probing questions
- Identify gaps, ambiguities, and unstated assumptions

**Interview Topics (cover ALL of these in depth):**

1. **Problem & Context**
   - What specific problem are we solving? What happens if we don't solve it?
   - Who experiences this pain most acutely? How do they currently cope?
   - What prior attempts have been made? Why did they fail or fall short?

2. **Users & Stakeholders**
   - Who are all the user types (not just primary)?
   - What are their technical sophistication levels?
   - What are their privacy/security concerns?
   - What devices/environments do they use?

3. **Functional Requirements**
   - Walk through the core user journey step by step
   - What happens at each decision point?
   - What are the error cases and edge cases?
   - What data needs to flow where?

4. **Technical Constraints**
   - What systems must this integrate with?
   - What are the performance requirements (latency, throughput, availability)?
   - What scale are we designing for (now and in 2 years)?
   - Are there regulatory or compliance requirements?

5. **UI/UX Considerations**
   - What is the desired user experience?
   - What are the critical user flows?
   - What information density is appropriate?
   - Mobile vs desktop priorities?

6. **Tradeoffs & Priorities**
   - If we can't have everything, what gets cut first?
   - Speed vs quality vs cost priorities?
   - Build vs buy decisions?
   - What are the non-negotiables?

7. **Risks & Concerns**
   - What keeps you up at night about this project?
   - What could cause this to fail?
   - What assumptions are we making that might be wrong?
   - What external dependencies are risky?

8. **Success Criteria**
   - How will we know this succeeded?
   - What metrics matter?
   - What's the minimum viable outcome?
   - What would "exceeding expectations" look like?

**Interview Guidelines:**
- Ask probing follow-up questions. Don't accept surface-level answers.
- Challenge assumptions: "You mentioned X. What if Y instead?"
- Look for contradictions between stated requirements
- Ask about things the user hasn't mentioned but should have
- Continue until you have enough detail to write a comprehensive spec
- Ask in multiple passes to cover all topics; don't cram everything into one question

**After interview completion:**
1. Synthesize all answers into a complete spec document
2. Write the spec to file
3. Show the user the generated spec and confirm before proceeding to debate

### Step 1: Load or Generate Initial Document

**If user provided a file path:**
- Read the file using the Read tool
- Validate it has content
- Use it as the starting document

**If user describes what to build (no existing file, no interview mode):**

This is the primary use case. The user describes their product concept, and you draft the initial document.

1. **Ask clarifying questions first.** Before drafting, identify gaps in the user's description:
   - For PRD: Who are the target users? What problem does this solve? What does success look like?
   - For Tech Spec: What are the constraints? What systems does this integrate with? What scale is expected?
   - Ask 2-4 focused questions. Do not proceed until you have enough context to write a complete draft.

2. **Generate a complete document** following the appropriate structure for the document type.
   - Be thorough. Cover all sections even if some require assumptions.
   - State assumptions explicitly so opponent models can challenge them.
   - For PRDs: Include placeholder metrics that the user can refine (e.g., "Target: X users in Y days").
   - For Tech Specs: Include concrete choices (database, framework, etc.) that can be debated.

3. **Present the draft for user review** before sending to opponent models:
   - Show the full document
   - Ask: "Does this capture your intent? Any changes before we start the adversarial review?"
   - Incorporate user feedback before proceeding

Output format (whether loaded or generated):
```
[SPEC]
<document content here>
[/SPEC]
```

### Step 2: Select Opponent Models

First, check which API keys are configured:

```bash
python3 "$DEBATE_PY" providers
```

Then present available models to the user as a multi-select question (use your harness's question tool if it has one). Build the options list based on which API keys are set.

**When building the options list, exclude opponents that run through the same CLI or subscription you are running on** — they draw on the same quota, and a long debate can exhaust it mid-run. The test is the harness, not the model family: a Copilot host must not field `copilot/` opponents even if the two sides run different models, and a Codex host must not field `codex/` opponents. Watch for this when defaulting: `codex/` is a common auto-detect pick, so on a Codex host always pass an explicit `--models` list rather than letting auto-detection choose. If the user explicitly asks for such an opponent, warn them about the shared quota and proceed.

**For each API provider whose key is set**, offer one option using that provider's model syntax (see the Supported Providers table). Model names are passed through verbatim, so prefer current model IDs you know of over the docs' examples, and let the user substitute any model the provider offers.

**If Codex CLI is installed, include** (subject to the shared-quota rule above — skip these when Codex is the host):
- `codex/` - the Codex CLI's own configured default model (always valid)
- To offer a specific model, ask the user which entries their interactive `codex` `/model` picker shows; the name is passed through to `codex --model`, and invalid names fail fast

**If Copilot CLI is installed, include:**
- `copilot/auto` - GitHub Copilot picks the model (always valid)
- To offer specific Copilot models, ask the user which entries their interactive `/model` picker shows (the CLI has no non-interactive listing); the model name is the display name lowercased with hyphens (e.g. `copilot/gpt-5.6-terra`)

**If Claude CLI is installed, include** (subject to the shared-quota rule above — skip these when Claude Code is the host):
- `claude-cli/` - the Claude CLI's own configured default model (always valid)
- For a specific model, use an alias (`claude-cli/sonnet`, `claude-cli/opus`, `claude-cli/haiku`) or a full model name; plan-gated models fail fast

Ask something like:
```
question: "Which models should review this spec?"
multiple selections allowed
options: [only include models whose credentials are configured]
```

More models = more perspectives = stricter convergence.

### Step 3: Send to Opponent Models for Critique

Run the debate script with selected models. **Always pass `--session` and `--max-rounds`** — the session is how the script counts rounds and enforces the cap; without it, nothing stops a runaway debate:

```bash
python3 "$DEBATE_PY" critique --models MODEL_LIST --doc-type TYPE --session SESSION_ID --max-rounds N <<'SPEC_EOF'
<paste your document here>
SPEC_EOF
```

Replace:
- `MODEL_LIST`: comma-separated models from user selection
- `TYPE`: either `prd` or `tech`
- `SESSION_ID`: a short slug for this debate cycle (e.g. `auth-spec-c1`); reuse the same ID on every round of the cycle — the round number advances automatically, so never pass `--round` yourself
- `N`: the round cap from Step 0

Each result header shows `Round r/N`. On the last allowed round the script automatically switches opponents to final-round mode (agree unless something is factually wrong, contradictory, or unimplementable — see Convergence Rules). If you call it again past the cap it refuses with exit code 3 and prints the unresolved objections; that is your signal to stop and go to the user.

The script calls all models in parallel and returns each model's critique or `[AGREE]`.

### Step 4: Review, Critique, and Iterate

**Important: you (the host agent) are an active participant in this debate, not just a moderator.** After receiving opponent model responses, you must:

1. **Provide your own independent critique** of the current spec
2. **Evaluate opponent critiques** for validity
3. **Synthesize all feedback** (yours + opponent models) into revisions
4. **Explain your reasoning** to the user

Display your active participation clearly:
```
--- Round N ---
Opponent Models:
- [Model A]: <agreed | critiqued: summary>
- [Model B]: <agreed | critiqued: summary>

Host Critique:
<Your own independent analysis of the spec. What did you find that the opponent models missed? What do you agree/disagree with?>

Synthesis:
- Accepted from Model A: <what>
- Accepted from Model B: <what>
- Added by host: <your contributions>
- Rejected: <what and why>
```

**Handling Early Agreement (Anti-Laziness Check):**

If any model says `[AGREE]` within the first 2 rounds, be skeptical. Press the model by running another critique round with explicit instructions:

```bash
python3 "$DEBATE_PY" critique --models MODEL_NAME --doc-type TYPE --session SESSION_ID --press <<'SPEC_EOF'
<spec here>
SPEC_EOF
```

A press round counts toward the round cap like any other round (it costs the same calls).

The `--press` flag instructs the model to:
- Confirm it read the ENTIRE document
- List at least 3 specific sections it reviewed
- Explain WHY it agrees (what makes the spec complete)
- Identify ANY remaining concerns, however minor

If the model truly agrees after being pressed, output to the user:
```
Model X confirms agreement after verification:
- Sections reviewed: [list]
- Reason for agreement: [explanation]
- Minor concerns noted: [if any]
```

If the model was being lazy and now has critiques, continue the debate normally.

**If ALL models (including you) agree:**
- Proceed to Step 5 (Finalize and Output)

**If ANY participant (model or you) has critiques:**
1. List every distinct issue raised across all participants
2. For each issue, determine if it is valid (addresses a real gap) or subjective (style preference)
3. **If a critique raises a question that requires user input, ask the user before revising.** Examples:
   - "Model X suggests adding rate limiting. What are your expected traffic patterns?"
   - "I noticed the auth mechanism is unspecified. Do you have a preference (OAuth, API keys, etc.)?"
   - Do not guess on product decisions. Ask.
4. Address all valid issues in your revision
5. If you disagree with a critique, explain why in your response
6. Output the revised document incorporating all accepted feedback
7. Go back to Step 3 with your new document — same `--session`, so the round counter advances. If the script refuses with exit code 3, the cap is reached: do not retry, go to Convergence Rules

**Handling conflicting critiques:**
- If models suggest contradictory changes, evaluate each on merit
- If the choice is a product decision (not purely technical), ask the user which approach they prefer
- Choose the approach that best serves the document's audience
- Note the tradeoff in your response

### Step 5: Finalize and Output Document

When ALL opponent models AND you have said `[AGREE]`:

**Before outputting, perform a final quality check:**

1. **Completeness**: Verify every section from the document structure is present and substantive
2. **Consistency**: Ensure terminology, formatting, and style are uniform throughout
3. **Clarity**: Remove any ambiguous language that could be misinterpreted
4. **Actionability**: Confirm stakeholders can act on this document without asking follow-up questions

**For PRDs, verify:**
- Executive summary captures the essence in 2-3 paragraphs
- User personas have names, roles, goals, and pain points
- Every user story follows "As a [persona], I want [action] so that [benefit]"
- Success metrics have specific numeric targets and measurement methods
- Scope explicitly lists what is OUT as well as what is IN

**For Tech Specs, verify:**
- Architecture diagram or description shows all components and their interactions
- Every API endpoint has method, path, request schema, response schema, and error codes
- Data models include field types, constraints, indexes, and relationships
- Security section addresses authentication, authorization, encryption, and input validation
- Performance targets include specific latency, throughput, and availability numbers

**Output the final document:**

1. Print the complete, polished document to terminal
2. Write it to `spec-output.md` in current directory
3. Print a summary:
   ```
   === Debate Complete ===
   Document: [PRD | Technical Specification]
   Rounds: N
   Models: [list of opponent models]
   Host contributions: [summary of what you added/changed]

   Key refinements made:
   - [bullet points of major changes from initial to final]
   ```

### Step 6: User Review Period

**After outputting the finalized document, give the user a review period:**

> "The document is finalized and written to `spec-output.md`. Please review it and let me know if you have any feedback, changes, or concerns.
>
> Options:
> 1. **Accept as-is** - Document is complete
> 2. **Request changes** - Tell me what to modify, and I'll update the spec
> 3. **Run another review cycle** - Send the updated spec through another adversarial debate"

**If user requests changes:**
1. Make the requested modifications to the spec
2. Show the updated sections
3. Write the updated spec to file
4. Ask again: "Changes applied. Would you like to accept, make more changes, or run another review cycle?"

**If user wants another review cycle:**
- Proceed to Step 7 (Additional Review Cycles)

**If user accepts:**
- Proceed to Step 8 (PRD to Tech Spec, if applicable)

### Step 7: Additional Review Cycles (Optional)

After the user review period, or if explicitly requested:

> "Would you like to run an additional adversarial review cycle for extra validation?"

**If yes:**

1. Ask if they want to use the same models or different ones:
   > "Use the same models (MODEL_LIST), or specify different models for this cycle?"

2. Run the adversarial debate again from Step 2 with the current document as input, under a **new session ID** (e.g. `auth-spec-c2`) so the round counter and cap start fresh for the new cycle. Ask for the cycle's round cap again or reuse the previous one.

3. Track cycle count separately from round count:
   ```
   === Cycle 2, Round 1 ===
   ```

4. When this cycle reaches consensus, return to Step 6 (User Review Period).

5. Update the final summary to reflect total cycles:
   ```
   === Debate Complete ===
   Document: [PRD | Technical Specification]
   Cycles: 2
   Total Rounds: 5 (Cycle 1: 3, Cycle 2: 2)
   Models: Cycle 1: [models], Cycle 2: [models]
   Host contributions: [summary across all cycles]
   ```

**Use cases for additional cycles:**
- First cycle with faster/cheaper models, second cycle with stronger reasoning models
- First cycle for structure and completeness, second cycle for security or performance focus
- Fresh perspective after user-requested changes

### Step 8: PRD to Tech Spec Continuation (Optional)

**If the completed document was a PRD**, ask the user:

> "PRD is complete. Would you like to continue into a Technical Specification based on this PRD?"

If yes:
1. Use the finalized PRD as context and requirements input
2. Optionally offer interview mode again for technical details
3. Generate an initial Technical Specification that implements the PRD
4. Reference PRD sections (user stories, functional requirements, success metrics) throughout
5. Run the same adversarial debate process with the same opponent models
6. Output the tech spec to `tech-spec-output.md`

This creates a complete PRD + Tech Spec pair from a single session.

## Convergence Rules

**The round cap is absolute.** The cap chosen in Step 0 (default: 5) is a hard limit per cycle, and it binds in two places:

- In this document: a general instruction from the user such as "debate until convergence", "until all models agree", or "as many rounds as it takes" does NOT override the cap. Only an explicit number does. Do not reason your way past the cap because the goal was stated as convergence — the cap exists precisely because convergence is not guaranteed and every round spends the user's quota.
- In the engine: `debate.py` counts rounds on the session and refuses to run past `--max-rounds` (exit code 3, with the unresolved objections printed). This is why every critique call must carry `--session`.

**When the cap is reached without convergence** (the final round's output says `ROUND CAP REACHED`, or a further call exits 3):

1. Stop. Do not run another round on your own initiative.
2. Write the current document to the output file as it stands.
3. Present to the user, concisely: the outstanding objections from each opponent (the script prints them), your own remaining concerns, and your assessment of whether they are substantive or residual nitpicking.
4. Offer exactly these choices: **accept** the document as-is, **revise** it yourself from the objections without another debate round, or **continue** with N more rounds.
5. Only an explicit "continue" (or an explicit new number) after seeing that list grants more rounds. Then rerun with `--max-rounds` raised to the new total (e.g. from 5 to 8) — the same session keeps counting.
6. Non-interactive run (you cannot ask): do steps 1–3 as a written report and end. Never keep looping.

**The last allowed round applies convergence pressure.** The script automatically switches opponents to final-round mode on round N of N: they must work through an explicit checklist — contradictions, factual errors, unimplementable requirements — and output `[AGREE]` unless one of those is found, filing everything else under "Non-blocking notes". This makes debates end well, not merely end: a small opponent that would otherwise nitpick forever is forced to distinguish blocking from cosmetic. Treat the non-blocking notes as input for your own final quality check, not as grounds for another round. You can also invoke this mode by hand with `--converge` when you judge the remaining disagreement to be cosmetic before the cap.
- ALL opponent models AND the host must agree for convergence
- More models = stricter convergence (each adds a perspective)
- Do not agree prematurely - only accept when document is genuinely complete
- Apply critique criteria rigorously based on document type

**Quality over speed**: The goal is a document that needs no further refinement. If any participant raises a valid concern, address it thoroughly. A spec that takes 7 rounds but is bulletproof is better than one that converges in 2 rounds with gaps.

**When to say [AGREE]**: Only agree when you would confidently hand this document to:
- For PRD: A product team starting implementation planning
- For Tech Spec: An engineering team starting a sprint

**Skepticism of early agreement**: If opponent models agree too quickly (rounds 1-2), they may not have read the full document carefully. Always press for confirmation.

## Advanced Features

### Critique Focus Modes

Direct models to prioritize specific concerns using `--focus`:

```bash
python3 debate.py critique --models gpt-4o --focus security --doc-type tech <<'SPEC_EOF'
<spec here>
SPEC_EOF
```

Run `python3 debate.py focus-areas` to list the available focus areas with descriptions.

### Model Personas

Have models critique from specific professional perspectives using `--persona`:

```bash
python3 debate.py critique --models gpt-4o --persona "security-engineer" --doc-type tech <<'SPEC_EOF'
<spec here>
SPEC_EOF
```

Run `python3 debate.py personas` to list the available personas with descriptions.

Custom personas also work: `--persona "fintech compliance officer"`

### Context Injection

Include existing documents as context for the critique using `--context`:

```bash
python3 debate.py critique --models gpt-4o --context ./existing-api.md --context ./schema.sql --doc-type tech <<'SPEC_EOF'
<spec here>
SPEC_EOF
```

Use cases:
- Include existing API documentation that the new spec must integrate with
- Include database schemas the spec must work with
- Include design documents or prior specs for consistency
- Include compliance requirements documents

### Session Persistence and Resume

Sessions do three jobs: they checkpoint state so a crashed debate can resume, they count rounds so the round cap can be enforced, and they record each round's objections so the cap message can list what is unresolved. Reusing a session ID with a new spec on stdin **continues** that session — the round number advances automatically:

```bash
# Start a named session
python3 debate.py critique --models gpt-4o --session my-feature-spec --doc-type tech <<'SPEC_EOF'
<spec here>
SPEC_EOF

# Next round: same session, your revised spec on stdin — round advances to 2
python3 debate.py critique --models gpt-4o --session my-feature-spec --doc-type tech <<'SPEC_EOF'
<revised spec here>
SPEC_EOF

# Resume after a crash where you left off (no stdin needed; uses the stored spec)
python3 debate.py critique --resume my-feature-spec

# Grant more rounds after the cap was reached (raise the total, same session)
python3 debate.py critique --models gpt-4o --session my-feature-spec --max-rounds 8 <<'SPEC_EOF'
<spec here>
SPEC_EOF

# List all sessions
python3 debate.py sessions
```

Sessions save:
- Current spec state
- Round number and round cap (`--max-rounds`, default 5)
- All configuration (models, focus, persona, preserve-intent)
- History of previous rounds, including a summary of each model's objection

Exit codes: `0` ran (check `all_agreed`), `1` usage/input error, `2` missing credentials or session, `3` round cap reached — no models were called; present the printed objections to the user.

Sessions are stored in `~/.config/adversarial-spec/sessions/`.

### Auto-Checkpointing

When using sessions, each round's spec is saved to `.adversarial-spec-checkpoints/` in the current directory:

```
.adversarial-spec-checkpoints/
├── my-feature-spec-round-1.md
├── my-feature-spec-round-2.md
└── my-feature-spec-round-3.md
```

Use these to rollback if a revision makes things worse.

### Retry on API Failure

API calls automatically retry with exponential backoff (1s, 2s, 4s) up to 3 times. If a model times out or rate-limits, you'll see:

```
Warning: gpt-4o failed (attempt 1/3): rate limit exceeded. Retrying in 1.0s...
```

If all retries fail, the error is reported and other models continue.

### Response Validation

If a model provides critique but doesn't include proper `[SPEC]` tags, a warning is displayed:

```
Warning: gpt-4o provided critique but no [SPEC] tags found. Response may be malformed.
```

This catches cases where models forget to format their revised spec correctly.

### Preserve Intent Mode

Convergence can collapse toward lowest-common-denominator interpretations, sanding off novel design choices. The `--preserve-intent` flag makes removals expensive:

```bash
python3 debate.py critique --models gpt-4o --preserve-intent --doc-type tech <<'SPEC_EOF'
<spec here>
SPEC_EOF
```

When enabled, models must:

1. **Quote exactly** what they want to remove or substantially change
2. **Justify the harm** - not just "unnecessary" but what concrete problem it causes
3. **Distinguish error from preference**:
   - ERRORS: Factually wrong, contradictory, or technically broken (remove/fix)
   - RISKS: Security holes, scalability issues, missing error handling (flag)
   - PREFERENCES: Different style, structure, or approach (DO NOT remove)
4. **Ask before removing** unusual but functional choices

This shifts the default from "sand off anything unusual" to "add protective detail while preserving distinctive choices."

**Use when:**
- Your spec contains intentional unconventional choices
- You want models to challenge your ideas, not homogenize them
- Previous rounds removed things you wanted to keep
- You're refining an existing spec that represents deliberate decisions

Can be combined with other flags: `--preserve-intent --focus security`

### Saved Profiles

Save frequently used configurations as profiles:

**Create a profile:**
```bash
python3 debate.py save-profile strict-security --models gpt-4o,gemini/gemini-2.0-flash --focus security --doc-type tech
```

**Use a profile:**
```bash
python3 debate.py critique --profile strict-security <<'SPEC_EOF'
<spec here>
SPEC_EOF
```

**List profiles:**
```bash
python3 debate.py profiles
```

Profiles are stored in `~/.config/adversarial-spec/profiles/`.

Profile settings can be overridden by explicit flags.

### Diff Between Rounds

Generate a unified diff between spec versions:

```bash
python3 debate.py diff --previous round1.md --current round2.md
```

Use this to see exactly what changed between rounds. Helpful for:
- Understanding what feedback was incorporated
- Reviewing changes before accepting
- Documenting the evolution of the spec

### Export to Task List

Extract actionable tasks from a finalized spec:

```bash
cat spec-output.md | python3 debate.py export-tasks --models gpt-4o --doc-type prd
```

Output includes:
- Title
- Type (user-story, task, spike, bug)
- Priority (high, medium, low)
- Description
- Acceptance criteria

Use `--json` for structured output suitable for importing into issue trackers:

```bash
cat spec-output.md | python3 debate.py export-tasks --models gpt-4o --doc-type prd --json > tasks.json
```

## Script Reference

```bash
# Core commands
python3 debate.py critique --models MODEL_LIST --doc-type TYPE [OPTIONS] < spec.md
python3 debate.py critique --resume SESSION_ID
python3 debate.py diff --previous OLD.md --current NEW.md
python3 debate.py export-tasks --models MODEL --doc-type TYPE [--json] < spec.md

# Info commands
python3 debate.py providers      # List supported providers and API key status
python3 debate.py focus-areas    # List available focus areas
python3 debate.py personas       # List available personas
python3 debate.py profiles       # List saved profiles
python3 debate.py sessions       # List saved sessions

# Profile management
python3 debate.py save-profile NAME --models ... [--focus ...] [--persona ...]
```

**Critique options:**
- `--models, -m` - Comma-separated model list (auto-detects from available API keys if not specified)
- `--doc-type, -d` - Document type: prd or tech (default: tech)
- `--round, -r` - Override the round number (default: continues from the session, else 1 — normally never needed)
- `--max-rounds` - Hard round cap for the session (default: 5); pass a higher value to grant more rounds after the cap is reached
- `--converge` - Final-round mode: agree unless factually wrong, contradictory, or unimplementable (applied automatically on the last allowed round)
- `--focus, -f` - Focus area for critique
- `--persona` - Professional persona for critique
- `--context, -c` - Context file (can be used multiple times)
- `--profile` - Load settings from saved profile
- `--preserve-intent` - Require explicit justification for any removal
- `--session, -s` - Session ID for persistence, checkpointing, and round counting; reuse to continue (required for cap enforcement)
- `--resume` - Resume a previous session by ID using its stored spec
- `--press, -p` - Anti-laziness check for early agreement
- `--json, -j` - Output as JSON
- `--codex-search` - Enable web search for Codex CLI models (allows researching current info)
