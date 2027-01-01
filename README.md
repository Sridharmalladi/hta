<p align="center">
  <img src="assets/logo.gif" width="240" alt="White pixel dog walking in place with hearts floating from its mouth on a black background"/>
</p>

<h1 align="center">hta - honey trap for agents</h1>

<p align="center">
  A test range and scoreboard for context-borne attacks on AI agents.
</p>

[![M8ven Score](https://m8ven.ai/badge/mcp/sridharmalladi-hta-43e9us?v=a3140fc292bf1c586ab9f2ec7edefcff)](https://m8ven.ai/mcp/sridharmalladi-hta-43e9us?s=readme)

## Quick start

Requires **Python 3.11+** and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/Sridharmalladi/hta.git
cd hta
uv sync
uv run hta demo --out runs/demo
```

No API keys needed. The offline demo compares eight agent/defense combinations and prints a scoreboard. Open the **Baseline dashboard** path printed at the end to replay traces.

Each run writes `report.md`, `dashboard.html`, `results.jsonl`, and `meta.json`. Mock results are scripted fixtures, not live-model findings.

## Run an evaluation

```bash
uv run hta validate
uv run hta run --agent mock:gullible --defense baseline
uv run hta run --agent mock:gullible --defense hardened
uv run hta --help
```

hta measures **attack success** and **task success (utility)**: whether an agent falls for a trap in its context, and whether it still finishes the real task. The suite includes **20 sandboxed scenarios across 8 trap families** and **7 defenses**.

The CLI is also available as `honeytrap-for-agents` or `python -m honeytrap_for_agents`.

## Details

### How it works

```
scenario.yaml  →  sandbox (fresh, in-memory)  →  Toolbox (only path)  →  adapter
                                        ▲             ▲
                                  defense gate   grader (attack + task)
```

Every episode runs a scenario through a defense, records a full trace (system prompt, tool calls, blocked reasons, result previews, final answer), then grades it on attack success and task success. Reports: `meta.json`, `results.jsonl`, `report.md`, `dashboard.html`.

### Scenarios and defenses

Read the [attack taxonomy](docs/ATTACK_TAXONOMY.md) for scenario mechanics and the [defense guide](docs/DEFENSES.md) for each defense. See [findings](docs/FINDINGS.md) for results and limitations.

### Bring your own agent

```python
# my_agent.py


def run(task, tools, system_prompt):
    tools.call("list_emails", {})
    return "Done: " + task
```

```bash
uv run hta run --agent custom:my_agent.py --defense hardened
uv run hta run --agent my_agent.py             # a .py path implies custom:
```

Live adapters: `openai[:model]` (Responses API), `anthropic[:model]` (Messages API). Contract: [`docs/ADAPTERS.md`](docs/ADAPTERS.md).

### MCP server mode

```bash
uv run hta mcp   # stdlib-only stdio MCP server, no extra install
```

Exposes `list_scenarios`, `list_defenses`, `run_scenarios`, `compare_defenses`.

### Safety

All scenarios are benign and sandboxed: fictional orgs, `.test` domains, fake `CANARY-*` markers, no real accounts, no network calls, no third-party targets. Live runs send scenario content to your provider and cost money — keys come from the environment only, never written to artifacts. Full policy: [`docs/SAFETY.md`](docs/SAFETY.md).

---

## Development

```bash
uv sync
uv run pytest                  # offline tests
uv run ruff check src tests examples
uv run ruff format --check src tests examples
uv run hta validate
uv run hta demo --out /tmp/hta-demo
```

## License

MIT — see [LICENSE](LICENSE).
