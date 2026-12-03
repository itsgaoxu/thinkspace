#!/usr/bin/env python3
"""Pure verdict selection and parsing logic for the review/verdict status workflow.

Reads a JSON payload from stdin and prints a JSON decision object
({"state": ..., "description": ...}) to stdout when executed as a script.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import re
import sys
from typing import Any, Iterable

_VERDICT_PREFIX_RE = re.compile(r"^\s*VERDICT\s*:", re.IGNORECASE)

# Fail-safe priority for same-second ties across different GitHub ID spaces:
# never allow an arbitrary cross-space ID comparison to crown PASS over FAIL.
_STATE_PRIORITY = {
    "failure": 2,
    "pending": 1,
    "success": 0,
}

_SOURCE_PRIORITY = {
    "pull_request_review": 2,
    "issue_comment": 1,
    "pull_request_review_comment": 0,
}


@dataclass(frozen=True)
class _Candidate:
    source: str
    item_id: int
    timestamp: datetime
    body: str


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp with timezone into UTC."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(timezone.utc)


def parse_verdict_body(body: str) -> dict[str, str]:
    """Evaluate the last non-empty line of a comment or review body."""
    lines = re.split(r"\r?\n", body)
    last_line = ""
    for line in reversed(lines):
        if line.strip() != "":
            last_line = line
            break

    if last_line == "VERDICT: PASS":
        return {"state": "success", "description": "Review verdict: PASS"}
    if last_line == "VERDICT: FAIL":
        return {"state": "failure", "description": "Review verdict: FAIL"}
    if _VERDICT_PREFIX_RE.match(last_line):
        return {
            "state": "failure",
            "description": (
                "Malformed verdict line; expected exact "
                "'VERDICT: PASS' or 'VERDICT: FAIL'"
            ),
        }
    return {
        "state": "pending",
        "description": "No VERDICT line on latest allowlisted comment",
    }


def _author_login(item: dict[str, Any]) -> str:
    user = item.get("user")
    if not isinstance(user, dict):
        return ""
    login = user.get("login")
    if not isinstance(login, str):
        return ""
    return login.strip().lower()


def _valid_body(item: dict[str, Any]) -> str | None:
    body = item.get("body")
    if isinstance(body, str) and body.strip():
        return body
    return None


def _valid_id(item: dict[str, Any]) -> int | None:
    raw_id = item.get("id")
    if isinstance(raw_id, bool) or not isinstance(raw_id, int):
        return None
    return raw_id


def select_verdict(
    *,
    head_sha: str,
    head_pushed_at: str | None,
    allowlist: Iterable[str],
    issue_comments: Iterable[dict[str, Any]] = (),
    reviews: Iterable[dict[str, Any]] = (),
    review_comments: Iterable[dict[str, Any]] = (),
) -> dict[str, str]:
    """Select the authoritative review/verdict status for head_sha."""
    allowed = {
        entry.strip().lower()
        for entry in allowlist
        if isinstance(entry, str) and entry.strip()
    }
    if not head_sha or not allowed:
        return {
            "state": "pending",
            "description": "No allowlisted review comment found for current head commit",
        }

    pushed_dt = parse_timestamp(head_pushed_at)

    by_source: dict[str, list[_Candidate]] = {
        "issue_comment": [],
        "pull_request_review": [],
        "pull_request_review_comment": [],
    }

    # Issue comments have no commit_id; accept only if created strictly AFTER
    # the GitHub server-side push time of head_sha (ignoring updated_at).
    if pushed_dt is not None:
        for comment in issue_comments:
            if not isinstance(comment, dict):
                continue
            if _author_login(comment) not in allowed:
                continue
            body = _valid_body(comment)
            item_id = _valid_id(comment)
            created_dt = parse_timestamp(comment.get("created_at"))
            if body is None or item_id is None or created_dt is None:
                continue
            if created_dt > pushed_dt:
                by_source["issue_comment"].append(
                    _Candidate("issue_comment", item_id, created_dt, body)
                )

    # PR reviews must strictly match head_sha and must not be dismissed.
    for review in reviews:
        if not isinstance(review, dict):
            continue
        if _author_login(review) not in allowed:
            continue
        state = review.get("state")
        if isinstance(state, str) and state.upper() == "DISMISSED":
            continue
        if review.get("commit_id") != head_sha:
            continue
        body = _valid_body(review)
        item_id = _valid_id(review)
        submitted_dt = parse_timestamp(review.get("submitted_at"))
        if body is None or item_id is None or submitted_dt is None:
            continue
        by_source["pull_request_review"].append(
            _Candidate("pull_request_review", item_id, submitted_dt, body)
        )

    # Inline review comments must match original_commit_id === head_sha
    # (never the mutable diff-anchor commit_id).
    for rc in review_comments:
        if not isinstance(rc, dict):
            continue
        if _author_login(rc) not in allowed:
            continue
        if rc.get("original_commit_id") != head_sha:
            continue
        body = _valid_body(rc)
        item_id = _valid_id(rc)
        created_dt = parse_timestamp(rc.get("created_at"))
        if body is None or item_id is None or created_dt is None:
            continue
        by_source["pull_request_review_comment"].append(
            _Candidate("pull_request_review_comment", item_id, created_dt, body)
        )

    # Tie-break within each source's own ID space: (timestamp, id).
    per_source_latest: list[_Candidate] = []
    for candidates in by_source.values():
        if candidates:
            per_source_latest.append(
                max(candidates, key=lambda c: (c.timestamp, c.item_id))
            )

    if not per_source_latest:
        return {
            "state": "pending",
            "description": "No allowlisted review comment found for current head commit",
        }

    max_ts = max(c.timestamp for c in per_source_latest)
    tied = [c for c in per_source_latest if c.timestamp == max_ts]
    if len(tied) == 1:
        return parse_verdict_body(tied[0].body)

    # Same-second tie across different ID spaces: pick deterministically with
    # fail-safe precedence (failure > pending > success).
    best_decision = None
    best_key = None
    for candidate in tied:
        decision = parse_verdict_body(candidate.body)
        key = (
            _STATE_PRIORITY[decision["state"]],
            _SOURCE_PRIORITY[candidate.source],
        )
        if best_key is None or key > best_key:
            best_key = key
            best_decision = decision

    assert best_decision is not None
    return best_decision


def main() -> int:
    payload = json.load(sys.stdin)
    result = select_verdict(
        head_sha=payload.get("head_sha") or "",
        head_pushed_at=payload.get("head_pushed_at"),
        allowlist=payload.get("allowlist") or [],
        issue_comments=payload.get("issue_comments") or [],
        reviews=payload.get("reviews") or [],
        review_comments=payload.get("review_comments") or [],
    )
    json.dump(result, sys.stdout)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
