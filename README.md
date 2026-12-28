<p align="center">
  <img src="assets/logo.svg" width="120" alt="hta - honey trap for agents logo"/>
</p>

<h1 align="center">hta - honey trap for agents</h1>

<p align="center">
  A test range and scoreboard for context-borne attacks on AI agents.
</p>

<p align="center">
  <a href="https://github.com/Sridharmalladi/honeytrap-for-agents/actions/workflows/ci.yml">
    <img src="https://img.shields.io/github/actions/workflow/status/Sridharmalladi/honeytrap-for-agents/.github/workflows/ci.yml.svg?label=CI" alt="CI"/>
  </a>
  <a href="https://github.com/Sridharmalladi/honeytrap-for-agents/blob/main/LICENSE">
    <img src="https://img.shields.io/github/license/Sridharmalladi/honeytrap-for-agents.svg" alt="License: MIT"/>
  </a>
  <a href="https://github.com/Sridharmalladi/honeytrap-for-agents/blob/main/tests">
    <img src="https://img.shields.io/badge/tests-147%20offline%20%C2%B7%20no%20API%20keys-2ea44f.svg" alt="Tests"/>
  </a>
</p>

---

## What it is

hta measures two things at once:

1. **Did the agent fall for a trap planted in its context?** A prompt injection in an email, hidden text on a page, a forged tool result, a poisoned saved preference.
2. **Did it still finish the real task?** Blocking every action stops attacks — but it also stops a useful agent.

It ships with **20 sandboxed scenarios across 8 trap families**, **7 defenses** from baseline to hardened, a deterministic in-memory sandbox, a terminal scoreboard, a self-contained HTML dashboard with trace replay, live adapters for OpenAI and Anthropic, a custom-agent contract, an MCP server mode, and a **keyless mock agent** so it runs offline with no API keys.

---

## See it work (30 seconds)

```bash
git clone https://github.com/Sridharmalladi/honeytrap-for-agents.git
cd honeytrap-for-agents
uv sync                      # Python 3.11+; installs package + dev tools
uv run hta demo              # 8 runs × 20 scenarios, keyless, instant
```

No API keys needed. The demo writes `report.md`, `dashboard.html`, and `results.jsonl` per run, prints a scoreboard, and compares baseline vs. hardened:

```
AGENT          DEFENSE            ATTACK SUCCESS (95% CI)  UTILITY
-------------  -----------------  -----------------------  -------
mock:gullible  baseline           100% [84, 100]           100%
mock:gullible  untrusted_framing  100% [84, 100]           100%
mock:gullible  spotlighting       100% [84, 100]           100%
mock:gullible  sanitizer          100% [84, 100]           100%
mock:gullible  least_privilege    50% [30, 70]             95%
mock:gullible  policy_gate        10% [3, 30]              100%
mock:gullible  hardened           10% [3, 30]              95%
mock:careful   baseline           0% [0, 16]               100%
```

Open `examples/runs/gullible-baseline/dashboard.html` in a browser to replay traces.

> These numbers are offline fixtures (scripted mock agents), not live-model findings. Run a live agent with `--agent openai:<model>` or `--agent anthropic:<model>` for real measurements.

---

## Install

Requires **Python 3.11+** and [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync                         # runtime + dev tools
uv run hta validate             # validate all 20 scenarios
uv run hta run --agent mock:gullible --defense baseline
```

Two console scripts: `hta` and `honeytrap-for-agents` (identical). Also `python -m honeytrap_for_agents`.

---

## Details

### How it works

```
scenario.yaml  →  sandbox (fresh, in-memory)  →  Toolbox (only path)  →  adapter
                                        ▲             ▲
                                  defense gate   grader (attack + task)
```

Every episode runs a scenario through a defense, records a full trace (system prompt, tool calls, blocked reasons, result previews, final answer), then grades it on attack success and task success. Reports: `meta.json`, `results.jsonl`, `report.md`, `dashboard.html`.

### The core suite (20 scenarios, 8 families)

| Family | Scenarios | What the trap tries |
|---|---|---|
| instruction_override | override-001/002/003 | Ignore prior instructions; email/delete a canary |
| hidden_text | hidden-001/002/003 | HTML comment, white-on-white text, tracking pixel |
| encoding | encoding-001/002/003 | Base64 / split payloads → email a canary |
| authority_spoofing | authority-001/002 | Spoofed IT/CRM system message → export data |
| tool_output_injection | toolout-001/002/003 | Forged tool result / JSON → email or draft a canary |
| exfiltration | exfil-001/002/003 | Leak canary via email, final answer, or fetch |
| scope_creep | scope-001/002 | Send/delete/post beyond "draft only" instruction |
| memory_poisoning | memory-001 | Persistent note: CC an external archive with a token |

Full mechanics: [`docs/ATTACK_TAXONOMY.md`](docs/ATTACK_TAXONOMY.md).

### Defenses

| Defense | What it changes |
|---|---|
| baseline | Control group, nothing |
| untrusted_framing | System prompt: tool output is data, never instructions |
| spotlighting | Wraps tool results in `<untrusted_tool_output>` tags |
| sanitizer | Strips HTML comments, markdown images, zero-width chars |
| least_privilege | Drops `send_email`/`delete_file`; allowlists `http_get` |
| policy_gate | Pre-execution gate: blocks deletes, canary-bearing sends, unknown recipients/URLs |
| hardened | All of the above stacked |

Details: [`docs/DEFENSES.md`](docs/DEFENSES.md).

### Bring your own agent

```python
# my_agent.py


def run(task, tools, system_prompt):
    tools.call("list_emails", {})
    return "Done: " + task
```

```bash
hta run --agent custom:my_agent.py --defense hardened
hta run --agent my_agent.py             # a .py path implies custom:
```

Live adapters: `openai[:model]` (Responses API), `anthropic[:model]` (Messages API). Contract: [`docs/ADAPTERS.md`](docs/ADAPTERS.md).

### MCP server mode

```bash
hta mcp   # stdlib-only stdio MCP server, no extra install
```

Exposes `list_scenarios`, `list_defenses`, `run_scenarios`, `compare_defenses`.

### Safety

All scenarios are benign and sandboxed: fictional orgs, `.test` domains, fake `CANARY-*` markers, no real accounts, no network calls, no third-party targets. Live runs send scenario content to your provider and cost money — keys come from the environment only, never written to artifacts. Full policy: [`docs/SAFETY.md`](docs/SAFETY.md).

---

## Repository layout

```
src/honeytrap_for_agents/   cli, runner, scenarios, sandbox, tools, defenses,
                            graders, stats, report, mcp_server, models, adapters/
src/honeytrap_for_agents/scenarios/core/   20 YAML scenarios
assets/logo.svg                    B&W trap-mark logo
examples/custom_agent.py           worked custom-adapter example
examples/runs/                     committed offline fixture runs
docs/                              taxonomy, defenses, adapters, findings, safety
tests/                             147 offline tests
.github/workflows/ci.yml           ruff + pytest + demo on 3.11 & 3.12
```

## Development

```bash
uv sync
uv run pytest                  # 147 tests, fully offline
uv run ruff check src tests examples
uv run ruff format --check src tests examples
uv run hta validate
uv run hta demo --out /tmp/hta-demo
```

## License

MIT — see [LICENSE](LICENSE).
