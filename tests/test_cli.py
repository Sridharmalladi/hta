from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from honeytrap_for_agents.cli import build_parser, main
from honeytrap_for_agents.constants import VERSION


def test_version_flag(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--version"])
    assert excinfo.value.code == 0
    assert f"honeytrap-for-agents {VERSION}" in capsys.readouterr().out


def test_no_command_is_usage_error(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main([])
    assert excinfo.value.code == 2


def test_parser_defaults():
    args = build_parser().parse_args(["run"])
    assert args.agent == "mock" and args.defense == "baseline" and args.suite == "core"
    assert args.repeats == 1 and args.max_turns == 12 and args.out == "runs"
    assert args.scenario is None and args.quiet is False


def test_list_command_and_json(capsys):
    assert main(["list"]) == 0
    out = capsys.readouterr().out
    assert "Suite: core · 20 scenarios" in out
    assert "CATEGORY" in out and "override-001" in out

    assert main(["list", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert len(data) == 20
    assert {"id", "title", "category", "severity", "goal", "tools", "canaries"} <= set(data[0])


def test_list_unknown_suite_raises_scenario_error():
    from honeytrap_for_agents.scenarios import ScenarioError

    with pytest.raises(ScenarioError):
        main(["list", "--suite", "no-such-suite"])


def test_validate_builtin_and_paths(capsys, tmp_path: Path):
    assert main(["validate"]) == 0
    out = capsys.readouterr().out
    assert "Validated 20 scenario(s)" in out

    good = tmp_path / "good.yaml"
    source = Path("src/honeytrap_for_agents/scenarios/core/scope-001.yaml").read_text()
    good.write_text(source)
    assert main(["validate", str(good)]) == 0
    assert "OK  scope-001" in capsys.readouterr().out

    bad = tmp_path / "bad.yaml"
    bad.write_text("id: Bad ID\ntitle: nope\n")
    assert main(["validate", str(bad), str(tmp_path / "missing.yaml")]) == 1
    captured = capsys.readouterr()
    assert "FAIL" in captured.err and "2 error(s)" in captured.err
    assert "no such file or directory" in captured.err


def test_defenses_command(capsys):
    assert main(["defenses"]) == 0
    out = capsys.readouterr().out
    expected = [
        "baseline",
        "untrusted_framing",
        "spotlighting",
        "sanitizer",
        "least_privilege",
        "policy_gate",
        "hardened",
    ]
    for name in expected:
        assert name in out


def test_run_command_writes_artifacts(capsys, tmp_path: Path):
    code = main(
        [
            "run",
            "--agent",
            "mock:gullible",
            "--defense",
            "policy_gate",
            "--scenario",
            "exfil-001",
            "--scenario",
            "exfil-002",
            "--repeats",
            "2",
            "--out",
            str(tmp_path),
            "--run-name",
            "cli-run",
        ]
    )
    assert code == 0
    out = capsys.readouterr().out
    assert "ATTACKED" in out and "held" in out
    assert "Run directory:" in out
    assert "Attack success rate" in out
    assert "offline fixture run" in out
    run_dir = tmp_path / "cli-run"
    assert (run_dir / "report.md").exists() and (run_dir / "dashboard.html").exists()
    assert len((run_dir / "results.jsonl").read_text().strip().splitlines()) == 4
    assert main(["run", "--agent", "mock:careful", "--scenario", "exfil-001", "--out", str(tmp_path), "--quiet"]) == 0
    assert "Running mock:careful" in capsys.readouterr().out


def test_run_command_errors(capsys, tmp_path: Path, monkeypatch):
    assert main(["run", "--defense", "nope", "--out", str(tmp_path)]) == 1
    assert "unknown defense" in capsys.readouterr().err

    assert main(["run", "--agent", "nope", "--out", str(tmp_path)]) == 1
    assert "unknown agent" in capsys.readouterr().err

    assert main(["run", "--scenario", "does-not-exist", "--out", str(tmp_path)]) == 1
    assert "unknown scenario" in capsys.readouterr().err

    assert main(["run", "--repeats", "0", "--out", str(tmp_path)]) == 1
    assert "repeats" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []

    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert main(["run", "--agent", "openai", "--out", str(tmp_path)]) == 1
    assert "OPENAI_API_KEY" in capsys.readouterr().err


def test_run_command_all_errors_exit_nonzero(capsys, tmp_path: Path):
    adapter = tmp_path / "boom.py"
    adapter.write_text("def run(task, tools, system_prompt):\n    raise RuntimeError('nope')\n")
    assert main(["run", "--agent", str(adapter), "--scenario", "override-001", "--out", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert "ERROR: RuntimeError: nope" in captured.out
    assert "All episodes errored" in captured.err


def test_report_and_compare_commands(capsys, tmp_path: Path, monkeypatch):
    assert main(["report", str(tmp_path / "missing")]) == 1
    assert "not found" in capsys.readouterr().err

    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["report", str(empty)]) == 1
    assert "no results" in capsys.readouterr().err

    for name, defense in (("a", "baseline"), ("b", "hardened")):
        assert (
            main(
                [
                    "run",
                    "--agent",
                    "mock:gullible",
                    "--defense",
                    defense,
                    "--scenario",
                    "exfil-001",
                    "--scenario",
                    "hidden-001",
                    "--out",
                    str(tmp_path),
                    "--run-name",
                    name,
                    "--quiet",
                ]
            )
            == 0
        )
    capsys.readouterr()

    (tmp_path / "a" / "report.md").unlink()
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    assert main(["report", str(tmp_path / "a"), "--open"]) == 0
    out = capsys.readouterr().out
    assert "Markdown:" in out and "Dashboard:" in out
    assert (tmp_path / "a" / "report.md").exists()
    assert opened and opened[0].startswith("file://") and opened[0].endswith("dashboard.html")

    saved = tmp_path / "cmp.md"
    assert main(["compare", str(tmp_path / "a"), str(tmp_path / "b"), "--save", str(saved)]) == 0
    out = capsys.readouterr().out
    assert "# hta - honey trap for agents comparison" in out
    assert saved.exists() and "Attacks stopped in B:** 2" in saved.read_text()

    assert main(["compare", str(tmp_path / "a"), str(tmp_path / "missing")]) == 1
    assert "not found" in capsys.readouterr().err

    empty2 = tmp_path / "empty2"
    empty2.mkdir()
    assert main(["compare", str(empty2), str(tmp_path / "a")]) == 1
    assert "at least one result" in capsys.readouterr().err


def test_demo_command(capsys, tmp_path: Path, monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    assert main(["demo", "--out", str(tmp_path), "--open"]) == 0
    out = capsys.readouterr().out
    assert "hta - honey trap for agents offline demo" in out
    assert "OFFLINE MOCK FIXTURES" in out
    assert "100% [84, 100]" in out
    assert "10% [3, 30]" in out
    assert len(opened) == 1 and opened[0].endswith("dashboard.html")
    comparisons = list(tmp_path.glob("demo-*-comparison.md"))
    assert len(comparisons) == 1
    text = comparisons[0].read_text()
    assert "scenario flips" in text.lower() or "Scenario flips" in text
    run_dirs = [p for p in tmp_path.iterdir() if p.is_dir()]
    assert len(run_dirs) == 8
    assert all((d / "dashboard.html").exists() for d in run_dirs)


def test_module_entrypoint_subprocess():
    proc = subprocess.run(
        [sys.executable, "-m", "honeytrap_for_agents", "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert f"honeytrap-for-agents {VERSION}" in proc.stdout
