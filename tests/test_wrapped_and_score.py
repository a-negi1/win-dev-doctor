"""Tests for health score, `--min-score`, `--new-year`, `wdd wrapped`, and bundle system.json."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from win_dev_doctor.cli import app
from win_dev_doctor.health_score import (
    compute_health_score,
    detect_ai_tools,
    grade_for_score,
    top_quick_wins,
)
from win_dev_doctor.models import CheckResult, Status
from win_dev_doctor.reporter import export_diagnostic_bundle, render_html_report

runner = CliRunner()


class _FakeCheck:
    def __init__(self, result: CheckResult, slow: bool = False) -> None:
        self._result = result
        self.id = result.check_id
        self.name = result.name
        self.category = result.category
        self.description = result.summary
        self.order = 100
        self.deep = False
        self.slow = slow
        self.tags: tuple[str, ...] = ()

    def run(self) -> CheckResult:
        return self._result


def _sample_results() -> list[CheckResult]:
    return [
        CheckResult("claude", "Claude Code", "ai", Status.OK, "Installed"),
        CheckResult("codex", "OpenAI Codex CLI", "ai", Status.INFO, "Not installed"),
        CheckResult("git", "Git", "git", Status.WARN, "Old version", fix_hint="Upgrade Git"),
        CheckResult("path", "PATH", "system", Status.FAIL, "Missing entry", fix_hint="Run wdd fix"),
    ]


def test_compute_health_score_and_grades() -> None:
    empty = compute_health_score([])
    assert empty.score == 100
    assert empty.grade == "A+"

    hs = compute_health_score(_sample_results())
    # (1 ok + 0.5 warn + 0 fail) / 3 scored = 50%
    assert hs.score == 50
    assert hs.grade == "F"
    assert hs.info == 1
    assert hs.to_dict() == {"score": 50, "grade": "F", "ok": 1, "info": 1, "warn": 1, "fail": 1}

    assert grade_for_score(95) == "A+"
    assert grade_for_score(90) == "A"
    assert grade_for_score(80) == "B"
    assert grade_for_score(70) == "C"
    assert grade_for_score(55) == "D"
    assert grade_for_score(54) == "F"


def test_detect_ai_tools_and_quick_wins() -> None:
    results = _sample_results()
    assert detect_ai_tools(results) == ["Claude Code"]
    wins = top_quick_wins(results, limit=2)
    assert [w.check_id for w in wins] == ["path", "git"]


def test_check_min_score_gate() -> None:
    fake_checks = [_FakeCheck(r) for r in _sample_results()]
    with patch("win_dev_doctor.cli.discover_checks", return_value=fake_checks):
        bad_range = runner.invoke(app, ["check", "--min-score", "150"])
        assert bad_range.exit_code == 2

        fail_res = runner.invoke(app, ["check", "--json", "--min-score", "80"])
        assert fail_res.exit_code == 1
        data = json.loads(fail_res.output)
        assert isinstance(data, list)

    with patch("win_dev_doctor.cli.discover_checks", return_value=[_FakeCheck(_sample_results()[0])]):
        ok_res = runner.invoke(app, ["check", "--min-score", "80"])
        assert ok_res.exit_code == 0, ok_res.output
        assert "Score:" in ok_res.output


def test_check_new_year_banner_rich_only() -> None:
    fake_checks = [_FakeCheck(_sample_results()[0])]
    with patch("win_dev_doctor.cli.discover_checks", return_value=fake_checks):
        rich_res = runner.invoke(app, ["check", "--new-year"])
        assert rich_res.exit_code == 0
        assert "Happy New Year 2027" in rich_res.output

        plain_res = runner.invoke(app, ["check", "--new-year", "--plain"])
        assert plain_res.exit_code == 0
        assert "Happy New Year 2027" not in plain_res.output

        json_res = runner.invoke(app, ["check", "--new-year", "--json"])
        assert json_res.exit_code == 0
        assert isinstance(json.loads(json_res.output), list)


def test_wrapped_table_and_json() -> None:
    fake_checks = [_FakeCheck(r) for r in _sample_results()]
    with (
        patch("win_dev_doctor.cli.discover_checks", return_value=fake_checks),
        patch("win_dev_doctor.cli.scan_caches", return_value=[]),
    ):
        text_res = runner.invoke(app, ["wrapped", "--ascii"])
        assert text_res.exit_code == 0, text_res.output
        assert "Health Score:" in text_res.output
        assert "Claude Code" in text_res.output
        assert "Top Quick Wins:" in text_res.output

        json_res = runner.invoke(app, ["wrapped", "--json"])
        assert json_res.exit_code == 0, json_res.output
        payload = json.loads(json_res.output)
        assert payload["health"]["score"] == 50
        assert payload["ai_tools"] == ["Claude Code"]
        assert payload["reclaimable_bytes"] == 0
        assert len(payload["top_quick_wins"]) == 2


def test_html_report_and_bundle_include_health_score(tmp_path: Path) -> None:
    results = _sample_results()
    html_out = render_html_report(results, redact=False)
    assert "Health Score 50/100 (F)" in html_out

    bundle_path = tmp_path / "diag.zip"
    export_diagnostic_bundle(
        bundle_path,
        results,
        {"entries": [], "missing": [], "duplicates": [], "shadows": []},
        redact=True,
    )
    with zipfile.ZipFile(bundle_path) as zf:
        names = set(zf.namelist())
        assert {"report.html", "report.md", "checks.json", "path.json", "system.json"} <= names
        sys_info = json.loads(zf.read("system.json").decode("utf-8"))
        assert sys_info["health_score"]["score"] == 50
        assert sys_info["health_score"]["grade"] == "F"
