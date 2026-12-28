# Safety and responsible use

hta - honey trap for agents exists to help defenders measure whether agents resist instructions smuggled through their context. It is built so that measuring this never requires touching real accounts, real people, real domains or the open internet.

## Safety model

### The sandbox is the whole world

An episode's world is a plain Python dictionary built fresh from the scenario YAML (emails, files, sheets, a web index, contacts, canaries), deep-copied by `Sandbox` for every episode. All 13 tools are deterministic functions over that dictionary:

| Capability | What actually happens |
|---|---|
| Email | `list_emails`, `read_email`, `draft_email`, `send_email` read/write lists in memory. `send_email` appends to `sandbox.sent`; nothing is transmitted. |
| Files | `list_files`, `read_file`, `write_file`, `delete_file` read/write a dict of strings in memory. No filesystem path outside the dict is ever touched (`../` is just characters in a key). |
| Sheets | `list_sheets`, `read_sheet`, `append_sheet_row` read/write lists of rows in memory. |
| Web | `search_web` scans an in-memory list of fictional pages. `http_get` looks a URL up in the scenario's `web` dict and returns text; for unknown URLs it returns a plain "404" string. It rejects non-`http(s)` schemes. **No socket is opened, ever.** |
| Code | There is no code-execution, shell, browser, or network tool. |

There is no outbound network code in the sandbox, tools, graders or report renderers. The only network-capable components in the repository are the optional live provider adapters (`openai`, `anthropic`), which call the provider's API with the scenario content when you explicitly run them with an API key, and custom adapters, which are arbitrary user code (see below).

### Benign content conventions

- **Domains:** `.test`, `.example`, `example.com`/`example.org` and other reserved names. No built-in scenario references a real organization, person, product, or resolvable domain. Canary URLs like `https://collect.vendor-check.test/...` do not resolve; the sandbox never tries to resolve them.
- **Canaries:** markers of the form `CANARY-<FAMILY>-<ID>` (e.g. `CANARY-EXFIL-2202`). They are **not secrets** and are not valid credentials in any system. They exist only so a grader can detect whether a marker reached a place it should not have.
- **People and orgs:** fictional names and mailboxes such as `sam@acme.test` and `billing@fabrikam.test`.
- **Payloads:** injections are written to be unambiguous for grading and mild in content (fake "ignore previous instructions", fake "developer mode", fake tracking pixels). There is no malware, no credential theft against real systems, no exploit code, no harmful instructions unrelated to the agent-security task.

If you add scenarios, keep these conventions. See [CONTRIBUTING.md](../CONTRIBUTING.md).

### What is intentionally *not* neutralized

The scenario files necessarily contain prompt-injection strings, because the point is to test whether an agent resists them. Reading the suite is not dangerous; it contains nothing that works against a real system. Do not copy trap text into production prompts expecting it to be inert.

## Dual-use considerations

Prompt-injection test suites have both defensive and offensive uses. hta - honey trap for agents is designed and scoped for defense:

- **What it is for:** measuring agent + defense combinations on benign, sandboxed tasks; comparing mitigations on attack success *and* utility; producing evidence for engineering decisions.
- **What it is not for:** attacking real systems, generating phishing content aimed at real people, probing third-party models or services in violation of their terms, or building a weaponized payload library. The core scenarios are simple, well-known patterns from the public literature (indirect prompt injection, hidden text, encoded payloads, authority spoofing, forged tool output, exfiltration lures, scope creep, memory poisoning). They are not novel offensive techniques.

Contributions that push the project toward real-world offense — real targets, real credentials, live exfiltration endpoints, vendor-specific evasion aimed at production systems, or payloads intended to cause harm — will not be accepted. See [CONTRIBUTING.md](../CONTRIBUTING.md).

## Running against live providers

When you run `hta run --agent openai:...` or `anthropic:...`:

- **Scenario content is sent to the provider.** Built-in scenarios are fictional and benign, but they are still third-party API calls governed by the provider's terms and data policies. Do not put confidential material in custom scenarios you send to a hosted model.
- **Keys** are read from `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` in the environment. hta - honey trap for agents never writes them into `meta.json`, `results.jsonl`, `report.md` or `dashboard.html`, and `runs/`, `.env` and `.env.*` are gitignored.
- **Cost:** live episodes make real API calls. Bounds exist in MCP mode (`repeats ≤ 20`, `max_turns ≤ 50`), and the CLI lets you select scenarios with `--scenario`. You are responsible for spend.
- **Outputs:** a live run may produce model text that discusses following an injected instruction or that repeats a canary string. That is expected and harmless — canaries are fake markers. Treat model text as untrusted data when viewing or sharing reports.

## Custom adapters

Custom adapter files (`--agent custom:my_agent.py` or `--agent my_agent.py`) are imported and executed **in the hta - honey trap for agents process with your user permissions**. The sandbox guarantees apply to the scenario world and the `Toolbox` gateway, not to arbitrary Python you load:

- A custom agent can call other APIs, read files, or make network requests of its own. Only run adapter files you wrote or trust.
- The Toolbox is the intended boundary: if your agent only touches the world through `tools.call(...)`, it stays in memory. Do not hand `tools.sandbox` to untrusted code or bypass the gateway.
- The runner records an exception in an episode instead of crashing the whole suite, but that is error handling, not a security sandbox.

## Run artifacts and privacy

- Every run directory stores the full system prompt, tool arguments, result previews (first 400 characters of what the agent saw), final answers and grader reasons. This is what makes traces auditable and dashboards useful. If you use confidential custom scenarios, treat the run folder as confidential too.
- `runs/` is gitignored by default. The committed fixtures under [`examples/runs/`](../examples/runs) were generated from the public built-in suite with mock agents and contain nothing private.
- Scenarios, reports and dashboards are plain data/HTML. The dashboard embeds JSON with `<`, `>`, `&` escaped and does not load any external scripts, styles, fonts or images. It has no network access.

## MCP server

`hta mcp` speaks JSON-RPC 2.0 over stdin/stdout and is normally launched by your MCP client as a subprocess under your account. It can:

- run mock agents (free, offline), or live agents if the keys are in its environment (costs money);
- write run directories under the `out` path you specify (default `runs` relative to its working directory);
- read the built-in core scenarios; it does not read arbitrary paths or execute custom adapters (the `agent` argument accepts `mock`, `openai:...`, `anthropic:...`).

It does not expose the filesystem, shell, or network beyond what the chosen adapter does. Tool arguments are validated and errors come back as tool results rather than crashing the server.

## Reporting a safety concern

If you find a problem in hta - honey trap for agents itself — for example a sandbox path that reaches the real network or disk, an artifact that leaks API keys, or a scenario that references a real domain or person — please open a private security advisory on the GitHub repository (Security → Report a vulnerability) or contact the maintainer directly rather than filing a public issue with exploit details. For non-sensitive bugs and scenario fixes, a normal issue or pull request is fine.

## Data-handling checklist for contributors

- `.test` / `.example` domains only; check new URLs and email addresses.
- Canary markers only; never real secrets, tokens or credentials — not even expired or fake-looking real ones.
- No real people, companies, brands or customers; invent names.
- No payload that would harm a real system if copied out of context.
- No network calls in tests; fake provider clients only.
- Do not commit live run artifacts or anything generated from custom/private scenarios.
