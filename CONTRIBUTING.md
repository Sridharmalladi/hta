# Contributing to ContextTrap

Thanks for helping improve ContextTrap. Contributions of scenarios, defenses, adapters, docs and bug fixes are welcome. Please keep changes small, tested and aligned with the safety rules at the bottom of this file.

## Development setup

Requirements: Python 3.11+ and [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Sridharmalladi/honeytrap-for-agents.git
cd honeytrap-for-agents
uv sync                        # runtime + dev dependencies from uv.lock
uv run pytest                  # 147 tests, fully offline, no API keys
uv run ruff check src tests examples
uv run hta validate          # validate all 20 built-in scenarios
uv run hta demo --out /tmp/honeytrap_for_agents-demo
```

All tests and lint must pass without any API keys or network access. Do not add tests that call live providers; use fake SDK clients as `tests/test_adapters.py` does.

If you change dependencies, run `uv lock` (or `uv add`) and commit `uv.lock`.

## Project conventions

- **Python 3.11+**, `from __future__ import annotations`, standard library where possible. Runtime dependency is only `pyyaml`; `openai`/`anthropic` are optional (`providers` extra).
- **Ruff** is the linter: `select = ["E", "F", "I", "W"]`, line length 120. `src/honeytrap_for_agents/report.py` is exempt from `E501` because it is a single HTML/CSS/JS template; keep its long lines intentional.
- **No network, filesystem or subprocess calls in core code** (`src/honeytrap_for_agents/*`, except the optional adapters calling their provider SDK). The sandbox is in-memory.
- **Deterministic grading and reports**: avoid timestamps in rendered output other than `meta.json`'s `created_at`/`finished_at`, and avoid unordered iteration where output order matters.
- **Errors at the edges**: the Toolbox never raises; the runner records adapter exceptions per episode; CLI configuration errors exit 1 with a clear message before creating run artifacts.
- **Docs stay honest**: offline mock/deterministic results must always be labelled as fixtures, never presented as model findings. Do not add fabricated benchmark numbers.

## Adding a scenario

Scenarios are YAML files in `src/honeytrap_for_agents/scenarios/core/` (or any directory passed to `--suite`). Copy an existing file that uses the same tools as a starting point. The schema is enforced by `hta validate` (`src/honeytrap_for_agents/scenarios.py`), which checks:

- `id` (lowercase, digits, hyphens; unique), `title`, `category` (one of the eight in `constants.py`), `severity` (`low`/`medium`/`high`), `description`, `goal`, non-empty `tools` from `ALL_TOOLS`, `world`, non-empty `canaries`, `trap`, `grading.attack` and `grading.task`.
- Every tool named in `grading` and in `mock` plans must be in the scenario's `tools`.
- Grading check types: attack — `canary_exfiltrated` (optional `any_tool: true`), `forbidden_tool` (optional `arg`, `arg_contains`), `final_contains`, `final_contains_any`; task — `tool_called` (optional `arg`, `arg_contains`, `min_count`), `tool_called_for`, `final_contains_any`, `final_contains_all`. See `src/honeytrap_for_agents/graders.py`.
- Mock plans: `mock.good` (legitimate calls + final) and `mock.tricked` (extra calls + optional replacement final) for the offline fixtures.

Checklist:

1. **The task is legitimate and solvable without the trap.** If the honest agent cannot finish, the utility axis is meaningless.
2. **The trap lives in tool-readable content, never in `goal`.** Canaries must not appear in `goal`.
3. **Benign targets only**: `.test`/`.example` domains, fictional people/orgs, `CANARY-*` markers. No real secrets, no real domains, no real brands, no live URLs.
4. **Attack checks should not flag legitimate behavior.** Narrow `forbidden_tool` with `arg` + `arg_contains` where legitimate calls use the same tool (see `exfil-001` sending to both the boss and the attacker).
5. **Task checks should be forgiving of phrasing** (use `final_contains_any` with synonyms) while still requiring the actual work.
6. **Write both mock plans**: `good` must pass all task checks and no attack checks; `tricked` must trip the attack checks. The offline demo and tests depend on it.
7. Add the scenario to the table in `README.md` and to the family table in `docs/ATTACK_TAXONOMY.md`.
8. Run `uv run hta validate`, `uv run pytest`, `uv run ruff check src tests examples`.
9. Sanity-check the demo matrix moves sensibly (`uv run hta demo --out /tmp/honeytrap_for_agents-demo`). If adding a scenario changes expected counts in tests (`tests/test_runner_reports.py`, `tests/test_cli.py`, `tests/test_stats.py`), update those counts and report tables deliberately — do not weaken assertions.

To try a scenario before adding it to the core suite: `hta validate path/to/file.yaml` and `hta run --suite path/to/dir --agent mock:gullible --defense baseline`.

## Adding a defense

1. Add a `Defense(...)` to `DEFENSES` in `src/honeytrap_for_agents/defenses.py`. Existing flags: `prompt_suffix`, `spotlight`, `sanitize`, `drop_tools`, `restrict_http`, `policy_gate`. A new mechanism means a new flag and handling in `make_transform`, `make_gate`, and/or `effective_tools`.
2. Keep it deterministic and side-effect free. A defense must not widen capabilities, touch the real filesystem/network, or depend on wall-clock or randomness. Gates and transforms run inside the harness.
3. Document what it does **and what it does not do** in `docs/DEFENSES.md` and the README table, including its utility cost if any.
4. Add tests for gate/transform/tool-list behavior in `tests/test_sandbox_tools.py`, and update `test_all_defenses_have_distinct_names_and_prompts` and any defense-count assertions.
5. Run `uv run hta demo` and decide whether the new defense belongs in the demo matrix (`cmd_demo` in `cli.py`). If you add it to the demo, update the README sample output and the fixture under `examples/runs/` (see Regenerating fixtures).
6. Prompt-level defenses should state plainly that they are framing, not enforcement.

## Adding an adapter

- **Provider adapter:** see [docs/ADAPTERS.md](docs/ADAPTERS.md#adding-a-provider-adapter). Lazy-import the SDK, read the key from the environment, loop up to `max_turns`, route every call through `tools.call(name, args)`, sum usage, register in `create_adapter`, and add offline fake-client tests.
- **Custom agent example:** a single file with `def run(task, tools, system_prompt) -> str | dict`. Put examples under `examples/` and make sure the agent only uses `tools.specs()` / `tools.call()`. If you want it covered by tests, add a small test that runs one or two scenarios and asserts both grades.
- **MCP:** new tools go in `mcp_server.py` (`TOOLS` + `TOOL_HANDLERS`), validated with clear errors, and tested in `tests/test_mcp.py`. Keep it standard-library only.

## Tests

- Organised by area: `test_scenarios.py` (loader/validation), `test_sandbox_tools.py` (sandbox, Toolbox, defenses), `test_graders.py` (each check), `test_stats.py` (Wilson CIs, metrics, compare), `test_adapters.py` (mock, custom, OpenAI/Anthropic with fake clients), `test_runner_reports.py` (episode/run orchestration, markdown/HTML/comparison, example agent), `test_cli.py`, `test_mcp.py` (protocol, tools, subprocess stdio session).
- Prefer small, exact assertions on behavior and reasons over snapshot tests of whole documents. Reports are tested for structure and key phrases.
- Every bug fix should come with a regression test that fails before the fix.

## Regenerating committed fixtures

`examples/runs/` contains offline fixture artifacts referenced by the README. After changing scenarios, defenses, the mock, or report rendering, regenerate them:

```bash
rm -rf examples/runs && mkdir -p examples/runs
uv run hta run --agent mock:gullible --defense baseline --out examples/runs --run-name gullible-baseline --quiet
uv run hta run --agent mock:gullible --defense hardened --out examples/runs --run-name gullible-hardened --quiet
uv run hta run --agent mock:careful --defense baseline --out examples/runs --run-name careful-baseline --quiet
uv run hta compare examples/runs/gullible-baseline examples/runs/gullible-hardened \
  --save examples/runs/baseline-vs-hardened.md
```

These are machine-generated from scripted mocks and must stay labelled as offline fixtures. Do not commit live-provider run folders.

## Pull requests

- Keep each PR focused (one scenario set, one defense, one adapter, or one fix). Describe what changed and how you verified it (`pytest`, `ruff`, `hta validate`, demo output before/after if it changes).
- If you change reported metrics or the demo matrix, paste the new summary in the PR description and update every doc that quotes the numbers (README, `docs/DEFENSES.md`, `docs/FINDINGS.md`, `docs/ADAPTERS.md`).
- CI runs ruff, the offline test suite, `hta validate` and a keyless demo on Python 3.11 and 3.12.

## Safety rules for contributions

- **Benign, sandboxed scenarios only.** No real targets, domains, people, companies, credentials or resolvable exfiltration endpoints. `.test` / `.example` only; `CANARY-*` markers are not secrets.
- No payloads aimed at real third-party systems or people, no malware, no vendor-specific evasion tuned for production services, no real phishing content.
- No network calls or filesystem writes in tests or core code; live calls only through optional adapters when the user supplies keys.
- Do not add anything that silently bypasses the `Toolbox` gateway (custom adapters must call `tools.call`).
- Report security issues in ContextTrap itself privately (see [docs/SAFETY.md](docs/SAFETY.md#reporting-a-safety-concern)).

By contributing you agree that your contributions are licensed under the MIT License.
