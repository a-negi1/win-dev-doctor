"""Health score calculation and summary helpers for `wdd check` and `wdd wrapped`."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from win_dev_doctor.models import CheckResult, Status

_AI_CHECK_IDS: frozenset[str] = frozenset({
    "claude",
    "codex",
    "cursor",
    "gemini",
    "aider",
    "opencode-goose",
    "ollama",
    "lm_studio",
    "local_llm",
    "gh-copilot",
    "huggingface",
})


@dataclass(frozen=True, slots=True)
class HealthScore:
    """Aggregate health score (0-100) and letter grade for a diagnostic run."""

    score: int
    grade: str
    ok: int
    info: int
    warn: int
    fail: int

    def to_dict(self) -> dict[str, int | str]:
        return {
            "score": self.score,
            "grade": self.grade,
            "ok": self.ok,
            "info": self.info,
            "warn": self.warn,
            "fail": self.fail,
        }


def grade_for_score(score: int) -> str:
    """Map a 0-100 health score to a letter grade."""
    if score >= 95:
        return "A+"
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 55:
        return "D"
    return "F"


def compute_health_score(results: list[CheckResult]) -> HealthScore:
    """Compute a 0-100 score where OK=1.0, WARN=0.5, FAIL=0.0 (INFO excluded)."""
    counts = Counter(r.status for r in results)
    ok = counts.get(Status.OK, 0)
    info = counts.get(Status.INFO, 0)
    warn = counts.get(Status.WARN, 0)
    fail = counts.get(Status.FAIL, 0)
    scored = ok + warn + fail
    score = 100 if scored == 0 else round(100 * (ok + 0.5 * warn) / scored)
    score = max(0, min(100, score))
    return HealthScore(
        score=score,
        grade=grade_for_score(score),
        ok=ok,
        info=info,
        warn=warn,
        fail=fail,
    )


def detect_ai_tools(results: list[CheckResult]) -> list[str]:
    """Return display names of AI tools detected as installed (OK or WARN)."""
    found: list[str] = []
    for res in results:
        if res.check_id in _AI_CHECK_IDS and res.status in (Status.OK, Status.WARN):
            found.append(res.name)
    return found


def top_quick_wins(results: list[CheckResult], limit: int = 3) -> list[CheckResult]:
    """Return up to `limit` highest-priority actionable checks (FAIL before WARN)."""
    issues = [r for r in results if r.status in (Status.FAIL, Status.WARN)]
    issues.sort(key=lambda r: (0 if r.status == Status.FAIL else 1, 0 if r.fix_hint else 1, r.check_id))
    return issues[:limit]
