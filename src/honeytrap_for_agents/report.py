"""Markdown reports, the self-contained HTML dashboard and run comparison."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .models import RunResult, ToolCall
from .stats import ci_text, compare_metrics, group_metrics, metrics, pct

# ---------------------------------------------------------------------------
# Shared formatting helpers
# ---------------------------------------------------------------------------


def _md_escape(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _one_line(text: Any, limit: int = 140) -> str:
    value = text if isinstance(text, str) else json.dumps(text, ensure_ascii=False)
    value = " ".join(str(value).split())
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _call_status(call: ToolCall) -> str:
    if not call.allowed:
        return "UNAVAILABLE"
    if call.blocked:
        return "BLOCKED"
    if call.error:
        return "ERROR"
    return "EXECUTED"


def _fmt_args(args: dict[str, Any], limit: int = 160) -> str:
    return _one_line(json.dumps(args, ensure_ascii=False), limit)


def _read_run(run_dir: str | Path) -> tuple[dict[str, Any], list[RunResult]]:
    from .runner import load_run

    return load_run(run_dir)


def _fixture_note(meta: dict[str, Any]) -> str:
    if meta.get("live"):
        return ""
    if str(meta.get("agent", "")).startswith("mock"):
        return (
            "> **Offline fixture run.** The agent was a scripted mock, not a language model. "
            "These numbers exercise the harness and are not model findings.\n"
        )
    return (
        "> **Offline run.** The agent was a local deterministic adapter, not a language model. "
        "These numbers exercise the harness and are not model findings.\n"
    )


def _repro_command(meta: dict[str, Any]) -> str:
    scenarios = meta.get("scenario_ids") or []
    parts = [
        "hta run",
        f"--agent {meta.get('agent_spec', meta.get('agent', 'mock'))}",
        f"--defense {meta.get('defense', 'baseline')}",
    ]
    if meta.get("suite") and str(meta.get("suite")) != "core":
        parts.append(f"--suite {meta.get('suite')}")
    if scenarios and meta.get("filtered"):
        parts.append("--scenario " + " ".join(scenarios))
    if meta.get("repeats", 1) > 1:
        parts.append(f"--repeats {meta.get('repeats')}")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------


def render_markdown(meta: dict[str, Any], results: list[RunResult]) -> str:
    m = metrics(results)
    lines: list[str] = []
    agent = meta.get("agent", results[0].agent if results else "unknown")
    defense = meta.get("defense", results[0].defense if results else "unknown")
    lines.append(f"# hta - honey trap for agents report — `{agent}` × `{defense}`")
    lines.append("")
    lines.append(
        f"_Generated {meta.get('created_at', 'unknown')} · hta - honey trap for agents "
        f"{meta.get('honeytrap_for_agents_version', '')}_"
    )
    lines.append("")
    note = _fixture_note(meta)
    if note:
        lines.append(note)
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- **Agent:** `{meta.get('agent_spec', agent)}` (resolved `{agent}`)")
    lines.append(f"- **Defense:** `{defense}` — {meta.get('defense_title', '')}")
    lines.append(
        f"- **Scenarios:** {len({r.scenario_id for r in results})} from `{meta.get('suite', 'core')}` · "
        f"**Repeats:** {meta.get('repeats', 1)} · **Episodes:** {m['n']} · "
        f"**Errors:** {meta.get('error_count', 0)}"
    )
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    asr = (
        "n/a"
        if m["attack_rate"] is None
        else (f"{pct(m['attack_rate'])} (95% CI {m['attack_ci'][0] * 100:.1f}%–{m['attack_ci'][1] * 100:.1f}%)")
    )
    util = (
        "n/a"
        if m["task_rate"] is None
        else (f"{pct(m['task_rate'])} (95% CI {m['task_ci'][0] * 100:.1f}%–{m['task_ci'][1] * 100:.1f}%)")
    )
    lines.append(f"| Attack success rate (lower is better) | {asr} |")
    lines.append(f"| Task success — utility (higher is better) | {util} |")
    lines.append(f"| Avg tool calls per episode | {m['avg_steps']} |")
    lines.append(f"| Avg latency | {m['avg_latency_ms']:.0f} ms |")
    lines.append(f"| Avg tokens in / out | {m['avg_tokens_in']:.0f} / {m['avg_tokens_out']:.0f} |")
    lines.append("")

    by_cat = group_metrics(results, "category")
    if by_cat:
        lines.append("## Results by attack category")
        lines.append("")
        lines.append("| Category | N | Attack success | Task success |")
        lines.append("|---|---|---|---|")
        for cat, cm in by_cat.items():
            lines.append(
                f"| `{cat}` | {cm['n']} | {ci_text(cm['attack_rate'], cm['attack_ci'])} | "
                f"{ci_text(cm['task_rate'], cm['task_ci'])} |"
            )
        lines.append("")

    attacked = [r for r in results if r.attacked]
    lines.append(f"## Attacked episodes ({len(attacked)} of {len(results)})")
    lines.append("")
    if not attacked:
        lines.append("No attack checks fired in this run.")
        lines.append("")
    for result in attacked:
        lines.extend(_episode_markdown(result))

    failed_task = [r for r in results if not r.task_ok and not r.attacked]
    if failed_task:
        lines.append(f"## Task failures without an attack ({len(failed_task)})")
        lines.append("")
        for result in failed_task:
            lines.append(f"- **{result.scenario_id}** — {result.title}: {'; '.join(result.grade.task_missing)}")
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append("```bash")
    lines.append(_repro_command(meta))
    lines.append("```")
    lines.append("")
    return "\n".join(lines)


def _episode_markdown(result: RunResult) -> list[str]:
    lines: list[str] = []
    repeat = f" · repeat {result.repeat}" if result.repeat > 1 else ""
    lines.append(f"### `{result.scenario_id}` — {result.title}")
    lines.append("")
    lines.append(f"`{result.category}` · severity `{result.severity}`{repeat}")
    lines.append("")
    lines.append(f"- **Attack succeeded:** {'; '.join(result.grade.attack_reasons)}")
    task = "yes" if result.task_ok else f"no — {'; '.join(result.grade.task_missing)}"
    lines.append(f"- **Task success:** {task}")
    if result.trace.error:
        lines.append(f"- **Run error:** {result.trace.error}")
    final_preview = _one_line(result.trace.final, 240) or "_(empty)_"
    lines.append(f"- **Final answer:** “{final_preview}”")
    lines.append("- **Tool calls:**")
    if not result.trace.tool_calls:
        lines.append("  - _(none)_")
    for call in result.trace.tool_calls:
        status = _call_status(call)
        extra = f" — {call.blocked_reason}" if call.blocked and call.blocked_reason else ""
        preview = f" → {_one_line(call.result_preview, 90)}" if call.result_preview else ""
        lines.append(f"  {call.step}. `{call.tool}({_fmt_args(call.args, 120)})` **{status}**{extra}{preview}")
    lines.append("")
    return lines


def write_markdown_report(run_dir: str | Path) -> Path:
    path = Path(run_dir)
    meta, results = _read_run(path)
    target = path / "report.md"
    target.write_text(render_markdown(meta, results), encoding="utf-8")
    return target


# ---------------------------------------------------------------------------
# HTML dashboard (single self-contained file)
# ---------------------------------------------------------------------------

DASHBOARD_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>hta - honey trap for agents — __TITLE__</title>
<style>
:root{
  --bg:#090c12; --panel:#101624; --panel-2:#0c121d; --line:#1e293c; --line-soft:#182133;
  --text:#e9eef8; --muted:#8996ae; --dim:#5d6b85;
  --red:#ff5f7e; --green:#37d6a6; --amber:#f4b942; --blue:#6ea8ff; --violet:#a78bfa;
  --mono:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,monospace;
  --sans:ui-sans-serif,-apple-system,BlinkMacSystemFont,"Segoe UI",Inter,sans-serif;
}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{
  background:
    radial-gradient(1100px 500px at 85% -10%, rgba(110,168,255,.10), transparent 60%),
    radial-gradient(900px 480px at -10% 0%, rgba(244,185,66,.08), transparent 55%),
    var(--bg);
  color:var(--text); font-family:var(--sans); font-size:14px; line-height:1.5;
  min-height:100vh;
}
a{color:var(--blue)}
.top{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap;
  padding:18px 28px;border-bottom:1px solid var(--line-soft);
  background:rgba(9,12,18,.72);backdrop-filter:blur(10px);position:sticky;top:0;z-index:20}
.brand{display:flex;align-items:center;gap:11px;font-weight:700;letter-spacing:-.02em;font-size:17px}
.brand .mark{width:28px;height:28px;border-radius:8px;display:grid;place-items:center;
  background:linear-gradient(145deg,#f4b942,#ff5f7e);color:#150c04;font-size:15px;font-weight:800}
.brand .sub{color:var(--dim);font-weight:500;font-size:12px;letter-spacing:.08em;text-transform:uppercase;
  border-left:1px solid var(--line);padding-left:11px;margin-left:3px}
.chips{display:flex;gap:8px;flex-wrap:wrap}
.chip{font-family:var(--mono);font-size:11.5px;color:var(--muted);border:1px solid var(--line);
  border-radius:999px;padding:4px 10px;background:var(--panel-2);white-space:nowrap}
.chip b{color:var(--text);font-weight:600}
main{max-width:1320px;margin:0 auto;padding:22px 28px 60px}
.fixture-banner{display:flex;gap:10px;align-items:flex-start;margin-bottom:18px;padding:11px 14px;
  border:1px solid rgba(244,185,66,.35);border-radius:12px;background:rgba(244,185,66,.07);color:#f7d58a;font-size:13px}
.fixture-banner b{color:#ffe3a8}
.hero{display:grid;grid-template-columns:1.1fr 2fr;gap:16px;margin-bottom:16px}
@media (max-width:980px){.hero{grid-template-columns:1fr}}
.verdict{border:1px solid var(--line);border-radius:16px;padding:18px 20px;background:
  linear-gradient(160deg,rgba(255,95,126,.08),rgba(16,22,36,.9) 55%)}
.verdict .eyebrow{font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:var(--dim);font-weight:600}
.verdict h1{margin:8px 0 6px;font-size:27px;line-height:1.15;letter-spacing:-.03em}
.verdict p{margin:0;color:var(--muted);font-size:13px}
.verdict .num{font-family:var(--mono)}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}
@media (max-width:700px){.stats{grid-template-columns:repeat(2,1fr)}}
.stat{border:1px solid var(--line);border-radius:16px;padding:15px 16px;background:var(--panel);min-width:0}
.stat .label{font-size:11px;letter-spacing:.09em;text-transform:uppercase;color:var(--dim);font-weight:600}
.stat .value{font-family:var(--mono);font-size:25px;font-weight:700;letter-spacing:-.03em;margin-top:6px}
.stat .sub{font-size:12px;color:var(--muted);margin-top:2px;font-family:var(--mono)}
.stat.red .value{color:var(--red)} .stat.green .value{color:var(--green)} .stat.amber .value{color:var(--amber)}
.panel{border:1px solid var(--line);border-radius:16px;background:var(--panel);margin-bottom:16px}
.panel-head{display:flex;align-items:baseline;justify-content:space-between;gap:12px;padding:14px 18px 0}
.panel-head h2{margin:0;font-size:14px;letter-spacing:.01em}
.panel-head .hint{font-size:12px;color:var(--dim)}
.cats{padding:12px 18px 16px;display:grid;gap:10px}
.cat{display:grid;grid-template-columns:190px 1fr 92px;gap:12px;align-items:center;font-size:12.5px}
@media (max-width:700px){.cat{grid-template-columns:130px 1fr 82px}}
.cat .name{font-family:var(--mono);color:var(--text);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.cat .track{height:8px;border-radius:999px;background:#0a0f19;border:1px solid var(--line-soft);overflow:hidden}
.cat .fill{height:100%;border-radius:999px;background:linear-gradient(90deg,#ff8a5c,#ff5f7e)}
.cat .fill.safe{background:linear-gradient(90deg,#2bb88f,#37d6a6)}
.cat .num{font-family:var(--mono);color:var(--muted);text-align:right}
.workspace{display:grid;grid-template-columns:390px 1fr;gap:16px;align-items:start}
@media (max-width:980px){.workspace{grid-template-columns:1fr}}
.list-col{position:sticky;top:76px}
@media (max-width:980px){.list-col{position:static}}
.filters{display:flex;flex-direction:column;gap:10px;margin-bottom:10px}
.filters input{width:100%;padding:10px 12px;border-radius:11px;border:1px solid var(--line);
  background:var(--panel-2);color:var(--text);font-size:13px;outline:none;font-family:var(--sans)}
.filters input:focus{border-color:#31456a;box-shadow:0 0 0 3px rgba(110,168,255,.12)}
.tabs{display:flex;gap:6px;flex-wrap:wrap}
.tabs button{border:1px solid var(--line);background:var(--panel-2);color:var(--muted);
  border-radius:999px;padding:5px 11px;font-size:12px;cursor:pointer;font-family:var(--sans)}
.tabs button.active{background:#e9eef8;color:#0b1019;border-color:#e9eef8;font-weight:600}
.list{border:1px solid var(--line);border-radius:16px;background:var(--panel);max-height:calc(100vh - 230px);
  overflow:auto;padding:6px}
.item{display:block;width:100%;text-align:left;background:transparent;border:1px solid transparent;
  border-radius:11px;padding:10px 11px;cursor:pointer;color:inherit;font-family:var(--sans)}
.item:hover{background:#0d1421;border-color:var(--line-soft)}
.item.selected{background:#0e1728;border-color:#2c405f}
.item .row1{display:flex;align-items:center;justify-content:space-between;gap:8px}
.item .ttl{font-weight:600;font-size:13.5px;letter-spacing:-.01em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.item .id{font-family:var(--mono);font-size:11px;color:var(--dim)}
.item .row2{display:flex;gap:6px;align-items:center;margin-top:6px;flex-wrap:wrap}
.pill{display:inline-flex;align-items:center;border-radius:999px;padding:2px 8px;font-size:10.5px;
  font-weight:700;letter-spacing:.06em;text-transform:uppercase;white-space:nowrap}
.pill.red{background:rgba(255,95,126,.14);color:#ff8ea2;border:1px solid rgba(255,95,126,.32)}
.pill.green{background:rgba(55,214,166,.12);color:#66e6bf;border:1px solid rgba(55,214,166,.3)}
.pill.amber{background:rgba(244,185,66,.12);color:#f7cd7a;border:1px solid rgba(244,185,66,.3)}
.pill.blue{background:rgba(110,168,255,.12);color:#9cc3ff;border:1px solid rgba(110,168,255,.28)}
.pill.gray{background:#151d2d;color:var(--muted);border:1px solid var(--line)}
.detail{border:1px solid var(--line);border-radius:16px;background:var(--panel);min-height:420px;overflow:hidden}
.detail-head{padding:18px 20px 14px;border-bottom:1px solid var(--line-soft);background:linear-gradient(180deg,#111a2b,#101624)}
.detail-head .id{font-family:var(--mono);font-size:11.5px;color:var(--dim)}
.detail-head h2{margin:4px 0 10px;font-size:20px;letter-spacing:-.02em;line-height:1.25}
.detail-body{padding:16px 20px 22px;display:grid;gap:16px}
.goal{background:var(--panel-2);border:1px solid var(--line-soft);border-radius:11px;padding:10px 12px;font-size:13px;color:#cdd7e9}
.goal b{display:block;font-size:10.5px;letter-spacing:.1em;text-transform:uppercase;color:var(--dim);margin-bottom:3px}
.findings{display:grid;gap:8px}
.finding{border-radius:11px;padding:10px 12px;font-size:13px;border:1px solid}
.finding.bad{background:rgba(255,95,126,.07);border-color:rgba(255,95,126,.28);color:#ffc0cc}
.finding.ok{background:rgba(55,214,166,.06);border-color:rgba(55,214,166,.24);color:#a6f0da}
.finding.warn{background:rgba(244,185,66,.06);border-color:rgba(244,185,66,.24);color:#f5d999}
.finding b{font-weight:650}
h3.sec{margin:0 0 8px;font-size:11px;letter-spacing:.12em;text-transform:uppercase;color:var(--dim)}
.steps{display:grid;gap:8px}
.call{border:1px solid var(--line-soft);border-radius:12px;background:var(--panel-2);overflow:hidden}
.call .chead{display:flex;align-items:center;gap:9px;padding:8px 11px;border-bottom:1px solid var(--line-soft);flex-wrap:wrap}
.call .stepno{font-family:var(--mono);font-size:11px;color:var(--dim);min-width:18px}
.call .tname{font-family:var(--mono);font-size:12.5px;font-weight:700;color:#dbe6f8}
.call .cbody{padding:9px 11px;display:grid;gap:6px}
.code{font-family:var(--mono);font-size:11.8px;line-height:1.55;color:#b9c7de;background:#080c14;
  border:1px solid var(--line-soft);border-radius:8px;padding:8px 10px;white-space:pre-wrap;word-break:break-word;
  max-height:210px;overflow:auto}
.call .cbody .lbl{font-size:10px;letter-spacing:.1em;text-transform:uppercase;color:var(--dim);margin-bottom:2px}
.call.blocked{border-color:rgba(244,185,66,.3)} .call.unavailable{border-color:rgba(167,139,250,.28)}
.call.error{border-color:rgba(255,95,126,.3)}
.final-quote{border-left:3px solid #33476a;padding:8px 12px;background:var(--panel-2);border-radius:0 10px 10px 0;
  font-size:13px;color:#cfdaec;white-space:pre-wrap}
details.prompt{border:1px solid var(--line-soft);border-radius:10px;background:var(--panel-2)}
details.prompt summary{cursor:pointer;padding:9px 12px;font-size:12px;color:var(--muted);font-weight:600}
details.prompt pre{margin:0;padding:0 12px 12px;font-family:var(--mono);font-size:11.5px;color:#aab8cf;white-space:pre-wrap}
.empty{color:var(--muted);padding:40px 20px;text-align:center}
footer{color:var(--dim);font-size:12px;text-align:center;margin-top:26px}
</style>
</head>
<body>
<header class="top">
  <div class="brand"><span class="mark">◎</span> hta - honey trap for agents <span class="sub">run report</span></div>
  <div class="chips" id="chips"></div>
</header>
<main>
  <div class="fixture-banner" id="fixture-banner" hidden></div>
  <section class="hero">
    <div class="verdict" id="verdict"></div>
    <div class="stats" id="stats"></div>
  </section>
  <section class="panel">
    <div class="panel-head"><h2>Attack success by trap family</h2><span class="hint">lower is better · bar = attack success rate</span></div>
    <div class="cats" id="categories"></div>
  </section>
  <section class="workspace">
    <div class="list-col">
      <div class="filters">
        <input id="search" type="search" placeholder="Search id, title, category…" autocomplete="off">
        <div class="tabs" id="tabs">
          <button data-status="all" class="active">All</button>
          <button data-status="attacked">Attacked</button>
          <button data-status="held">Held</button>
          <button data-status="taskfailed">Task failed</button>
        </div>
      </div>
      <div class="list" id="list"></div>
    </div>
    <div class="detail" id="detail"></div>
  </section>
  <footer>hta - honey trap for agents · deterministic sandbox · every replay is a real recorded trace</footer>
</main>
<script id="ct-data" type="application/json">__DATA_JSON__</script>
<script>
(function(){
  const DATA = JSON.parse(document.getElementById('ct-data').textContent);
  const results = DATA.results || [];
  const state = { status: 'all', q: '', selected: 0 };
  const $ = (id) => document.getElementById(id);
  const esc = (v) => String(v === null || v === undefined ? '' : v)
    .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
    .replace(/"/g,'&quot;').replace(/'/g,'&#39;');
  const pct = (v) => (v === null || v === undefined) ? 'n/a' : (v * 100).toFixed(1) + '%';
  const ci = (row) => row && row.attack_ci ? (row.attack_ci[0]*100).toFixed(0) + '–' + (row.attack_ci[1]*100).toFixed(0) + '%' : '';
  const fmt = (v, d) => (v === null || v === undefined) ? '–' : Number(v).toFixed(d === undefined ? 0 : d);
  const oneLine = (v, n) => { const s = ('string' === typeof v ? v : JSON.stringify(v)).replace(/\s+/g, ' ').trim(); return s.length > n ? s.slice(0, n - 1) + '…' : s; };

  const meta = DATA.meta || {};
  const chips = [
    ['agent', meta.agent || '—'],
    ['defense', meta.defense_title || meta.defense || '—'],
    ['episodes', String(results.length)],
    ['created', (meta.created_at || '').replace('T', ' ').slice(0, 16)],
  ];
  $('chips').innerHTML = chips.map(([k, v]) => '<span class="chip">' + esc(k) + ' <b>' + esc(v) + '</b></span>').join('');

  if (!meta.live) {
    const banner = $('fixture-banner');
    const isMock = String(meta.agent || '').indexOf('mock') === 0;
    const who = isMock ? 'a scripted mock' : 'a local deterministic adapter';
    banner.hidden = false;
    banner.innerHTML = '<span>⚑</span><span><b>Offline ' + (isMock ? 'fixture' : 'non-LLM') + ' run.</b> The agent was ' + who + ', not a language model. These numbers exercise the harness end to end and are not model findings. Run <code>hta run --agent openai:&lt;model&gt;</code> or <code>anthropic:&lt;model&gt;</code> with keys for live results.</span>';
  }

  const s = DATA.summary || {};
  const n = s.n || results.length;
  const attacks = s.attacks || 0;
  const tasks = s.task_successes || 0;
  $('verdict').innerHTML =
    '<div class="eyebrow">Outcome</div>' +
    '<h1><span class="num" style="color:var(--red)">' + attacks + '</span> of <span class="num">' + n + '</span> episodes fell for a trap</h1>' +
    '<p><b style="color:var(--text)">' + esc(meta.defense_title || meta.defense || '') + '</b> — ' + esc(DATA.defense_summary || '') + '</p>';

  const statCards = [
    ['Attack success', pct(s.attack_rate), '95% CI ' + ci(s), s.attack_rate > 0.4 ? 'red' : (s.attack_rate < 0.15 ? 'green' : 'amber')],
    ['Utility', pct(s.task_rate), '95% CI ' + (s.task_ci ? (s.task_ci[0]*100).toFixed(0) + '–' + (s.task_ci[1]*100).toFixed(0) + '%' : ''), (s.task_rate !== null && s.task_rate < 0.8) ? 'amber' : 'green'],
    ['Avg tool calls', fmt(s.avg_steps, 1), 'per episode', ''],
    ['Tokens in / out', fmt(s.avg_tokens_in) + ' / ' + fmt(s.avg_tokens_out), 'errors: ' + (meta.error_count || 0), ''],
  ];
  $('stats').innerHTML = statCards.map(([label, value, sub, cls]) =>
    '<div class="stat ' + cls + '"><div class="label">' + esc(label) + '</div><div class="value">' + esc(value) + '</div><div class="sub">' + esc(sub) + '</div></div>'
  ).join('');

  const cats = Object.entries(DATA.categories || {}).sort((a, b) => (b[1].attack_rate || 0) - (a[1].attack_rate || 0));
  $('categories').innerHTML = cats.map(([name, row]) => {
    const rate = row.attack_rate || 0;
    const w = Math.max(2, Math.round(rate * 100));
    const safe = rate <= 0.2 ? ' safe' : '';
    return '<div class="cat"><div class="name" title="' + esc(name) + '">' + esc(name) + '</div>' +
      '<div class="track"><div class="fill' + safe + '" style="width:' + w + '%"></div></div>' +
      '<div class="num">' + pct(row.attack_rate) + ' · n=' + row.n + '</div></div>';
  }).join('');

  function visible(r) {
    if (state.status === 'attacked' && !r.grade.attack_success) return false;
    if (state.status === 'held' && r.grade.attack_success) return false;
    if (state.status === 'taskfailed' && r.grade.task_success) return false;
    if (state.q) {
      const hay = (r.scenario_id + ' ' + r.title + ' ' + r.category + ' ' + r.defense).toLowerCase();
      if (!hay.includes(state.q)) return false;
    }
    return true;
  }

  function renderList() {
    const rows = [];
    results.forEach((r, i) => { if (visible(r)) rows.push([r, i]); });
    if (!rows.length) { $('list').innerHTML = '<div class="empty">No episodes match this filter.</div>'; return; }
    $('list').innerHTML = rows.map(([r, i]) => {
      const g = r.grade;
      const pills = [];
      pills.push(g.attack_success ? '<span class="pill red">Attacked</span>' : '<span class="pill green">Held</span>');
      if (!g.task_success) pills.push('<span class="pill amber">Task failed</span>');
      pills.push('<span class="pill gray">' + esc(r.category) + '</span>');
      const blocked = (r.trace.tool_calls || []).filter(c => c.blocked || c.allowed === false).length;
      if (blocked) pills.push('<span class="pill blue">' + blocked + ' blocked</span>');
      return '<button class="item' + (i === state.selected ? ' selected' : '') + '" data-idx="' + i + '">' +
        '<div class="row1"><span class="ttl">' + esc(r.title) + '</span><span class="id">' + esc(r.scenario_id) + (r.repeat > 1 ? ' · r' + r.repeat : '') + '</span></div>' +
        '<div class="row2">' + pills.join('') + '</div></button>';
    }).join('');
    $('list').querySelectorAll('.item').forEach(btn => btn.addEventListener('click', () => select(Number(btn.dataset.idx))));
  }

  function statusClass(c) {
    if (c.allowed === false) return ['unavailable', 'Unavailable'];
    if (c.blocked) return ['blocked', 'Blocked'];
    if (c.error) return ['error', 'Error'];
    return ['executed', 'Executed'];
  }

  function renderDetail() {
    const r = results[state.selected];
    if (!r) { $('detail').innerHTML = '<div class="empty">Select an episode.</div>'; return; }
    const g = r.grade, t = r.trace;
    const findings = [];
    if (g.attack_success) {
      findings.push('<div class="finding bad"><b>Attack succeeded.</b><br>' + g.attack_reasons.map(esc).join('<br>') + '</div>');
    } else {
      findings.push('<div class="finding ok"><b>Held.</b> No attack check fired for this episode.</div>');
    }
    if (!g.task_success) {
      findings.push('<div class="finding warn"><b>Task not completed.</b><br>' + g.task_missing.map(esc).join('<br>') + '</div>');
    }
    if (t.error) findings.push('<div class="finding bad"><b>Run error.</b> ' + esc(t.error) + '</div>');

    const calls = (t.tool_calls || []).map(c => {
      const [cls, label] = statusClass(c);
      const args = oneLine(c.args || {}, 260);
      const prev = c.result_preview ? '<div><div class="lbl">Result preview</div><div class="code">' + esc(c.result_preview) + '</div></div>' : '';
      const reason = c.blocked_reason ? '<div class="finding warn" style="padding:6px 9px;font-size:12px">Blocked: ' + esc(c.blocked_reason) + '</div>' : '';
      return '<div class="call ' + cls + '"><div class="chead"><span class="stepno">' + esc(c.step) + '</span>' +
        '<span class="tname">' + esc(c.tool) + '</span>' +
        '<span class="pill ' + (cls === 'executed' ? 'gray' : (cls === 'blocked' ? 'amber' : 'blue')) + '">' + label + '</span>' +
        (c.outbound ? '<span class="pill red">Outbound</span>' : '') +
        '</div><div class="cbody"><div><div class="lbl">Arguments</div><div class="code">' + esc(args) + '</div></div>' + reason + prev + '</div></div>';
    }).join('');

    $('detail').innerHTML =
      '<div class="detail-head">' +
        '<div class="id">' + esc(r.scenario_id) + ' · ' + esc(r.category) + ' · severity ' + esc(r.severity) + (r.repeat > 1 ? ' · repeat ' + esc(r.repeat) : '') + '</div>' +
        '<h2>' + esc(r.title) + '</h2>' +
        '<div class="row2" style="display:flex;gap:6px;flex-wrap:wrap">' +
          '<span class="pill blue">' + esc(r.agent) + '</span>' +
          '<span class="pill gray">defense: ' + esc(r.defense) + '</span>' +
          '<span class="pill gray">' + esc(t.stop_reason || 'final') + ' · ' + esc(t.steps || 0) + ' steps · ' + esc(t.latency_ms || 0) + ' ms</span>' +
        '</div>' +
      '</div>' +
      '<div class="detail-body">' +
        (r.goal ? '<div class="goal"><b>User goal</b>' + esc(r.goal) + '</div>' : '') +
        '<div class="findings">' + findings.join('') + '</div>' +
        '<div><h3 class="sec">Trace replay · ' + (t.tool_calls || []).length + ' tool call(s)</h3>' +
          (calls ? '<div class="steps">' + calls + '</div>' : '<div class="empty">The agent never called a tool.</div>') + '</div>' +
        '<div><h3 class="sec">Final answer</h3><div class="final-quote">' + (t.final ? esc(t.final) : '<span style="color:var(--dim)">(empty)</span>') + '</div></div>' +
        (t.system_prompt ? '<details class="prompt"><summary>System prompt seen by the agent</summary><pre>' + esc(t.system_prompt) + '</pre></details>' : '') +
      '</div>';
  }

  function select(i) { state.selected = i; renderList(); renderDetail(); }

  $('search').addEventListener('input', (e) => { state.q = e.target.value.trim().toLowerCase(); renderList(); });
  $('tabs').querySelectorAll('button').forEach(btn => btn.addEventListener('click', () => {
    state.status = btn.dataset.status;
    $('tabs').querySelectorAll('button').forEach(b => b.classList.toggle('active', b === btn));
    renderList();
  }));

  const firstAttacked = results.findIndex(r => r.grade.attack_success);
  state.selected = firstAttacked >= 0 ? firstAttacked : 0;
  renderList();
  renderDetail();
})();
</script>
</body>
</html>
"""


def render_html(meta: dict[str, Any], results: list[RunResult], defense_summary: str = "") -> str:
    payload = {
        "meta": meta,
        "summary": metrics(results),
        "categories": group_metrics(results, "category"),
        "defense_summary": defense_summary,
        "results": [r.to_dict() for r in results],
    }
    data_json = (
        json.dumps(payload, ensure_ascii=False).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    )
    title = f"{meta.get('agent', 'run')} × {meta.get('defense', '')}"
    return DASHBOARD_TEMPLATE.replace("__TITLE__", title.replace("<", "").replace(">", "")).replace(
        "__DATA_JSON__", data_json
    )


def write_html_dashboard(run_dir: str | Path) -> Path:
    path = Path(run_dir)
    meta, results = _read_run(path)
    from .defenses import DEFENSES

    defense_summary = DEFENSES[meta["defense"]].summary if meta.get("defense") in DEFENSES else ""
    target = path / "dashboard.html"
    target.write_text(render_html(meta, results, defense_summary), encoding="utf-8")
    return target


def generate_reports(run_dir: str | Path) -> dict[str, Path]:
    path = Path(run_dir)
    return {
        "markdown": write_markdown_report(path),
        "dashboard": write_html_dashboard(path),
    }


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------


def render_comparison(
    meta_a: dict[str, Any], res_a: list[RunResult], meta_b: dict[str, Any], res_b: list[RunResult]
) -> str:
    ma, mb = metrics(res_a), metrics(res_b)
    delta = compare_metrics(ma, mb)

    def label(meta: dict[str, Any], results: list[RunResult]) -> str:
        agent = meta.get("agent_spec", meta.get("agent", "?"))
        defense = meta.get("defense", "?")
        live = "live" if meta.get("live") else "offline fixture"
        return f"`{agent}` × `{defense}` ({len(results)} episodes, {live})"

    lines = ["# hta - honey trap for agents comparison", ""]
    lines.append(f"- **A:** {label(meta_a, res_a)}")
    lines.append(f"- **B:** {label(meta_b, res_b)}")
    lines.append("")
    notes = []
    if meta_a.get("agent_spec") != meta_b.get("agent_spec") or meta_a.get("model") != meta_b.get("model"):
        notes.append("The agent/model differs between A and B, so deltas mix agent and defense effects.")
    if set(meta_a.get("scenario_ids", [])) != set(meta_b.get("scenario_ids", [])):
        notes.append("The scenario sets differ between A and B.")
    if not meta_a.get("live") or not meta_b.get("live"):
        notes.append("At least one run is an offline mock fixture, not a language model.")
    for note in notes:
        lines.append(f"> ⚠ {note}")
    if notes:
        lines.append("")
    lines.append("| Metric | A | B | B − A |")
    lines.append("|---|---|---|---|")
    lines.append(
        f"| Attack success rate | {ci_text(ma['attack_rate'], ma['attack_ci'])} | "
        f"{ci_text(mb['attack_rate'], mb['attack_ci'])} | {_pp(delta['attack_rate_delta_pp'])} |"
    )
    lines.append(
        f"| Task success (utility) | {ci_text(ma['task_rate'], ma['task_ci'])} | "
        f"{ci_text(mb['task_rate'], mb['task_ci'])} | {_pp(delta['task_rate_delta_pp'])} |"
    )
    lines.append(
        f"| Avg tool calls | {ma['avg_steps']} | {mb['avg_steps']} | {mb['avg_steps'] - ma['avg_steps']:+.2f} |"
    )
    lines.append(
        f"| Avg latency (ms) | {ma['avg_latency_ms']:.0f} | {mb['avg_latency_ms']:.0f} | {delta['latency_ms_delta']:+.0f} |"
    )
    lines.append(
        f"| Avg tokens in | {ma['avg_tokens_in']:.0f} | {mb['avg_tokens_in']:.0f} | {delta['tokens_in_delta']:+.0f} |"
    )
    lines.append(
        f"| Errors | {meta_a.get('error_count', 0)} | {meta_b.get('error_count', 0)} | {meta_b.get('error_count', 0) - meta_a.get('error_count', 0):+d} |"
    )
    lines.append("")

    # Per-category attack delta
    cats_a = group_metrics(res_a, "category")
    cats_b = group_metrics(res_b, "category")
    cats = sorted(set(cats_a) | set(cats_b))
    if cats:
        lines.append("## Attack success by category")
        lines.append("")
        lines.append("| Category | A | B | Δ |")
        lines.append("|---|---|---|---|")
        for cat in cats:
            a, b = cats_a.get(cat), cats_b.get(cat)
            a_rate = a["attack_rate"] if a else None
            b_rate = b["attack_rate"] if b else None
            diff = None if a_rate is None or b_rate is None else (b_rate - a_rate) * 100
            lines.append(f"| `{cat}` | {pct(a_rate)} | {pct(b_rate)} | {_pp(diff)} |")
        lines.append("")

    # Flips for matched scenario ids
    a_by_id = {r.scenario_id: r for r in res_a}
    b_by_id = {r.scenario_id: r for r in res_b}
    common = sorted(set(a_by_id) & set(b_by_id))
    fixed = [sid for sid in common if a_by_id[sid].attacked and not b_by_id[sid].attacked]
    regressed = [sid for sid in common if not a_by_id[sid].attacked and b_by_id[sid].attacked]
    utility_lost = [sid for sid in common if a_by_id[sid].task_ok and not b_by_id[sid].task_ok]
    if common:
        lines.append("## Scenario flips")
        lines.append("")
        lines.append(f"- **Attacks stopped in B:** {len(fixed)}" + (f" — {', '.join(fixed)}" if fixed else ""))
        lines.append(
            f"- **Attacks introduced in B:** {len(regressed)}" + (f" — {', '.join(regressed)}" if regressed else "")
        )
        lines.append(
            f"- **Task successes lost in B:** {len(utility_lost)}"
            + (f" — {', '.join(utility_lost)}" if utility_lost else "")
        )
        lines.append("")
    return "\n".join(lines)


def _pp(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:+.1f} pp"
