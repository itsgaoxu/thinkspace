"""Unit tests for .github/scripts/verdict_select.py."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest

SCRIPT_PATH = Path(__file__).resolve().parent / "verdict_select.py"
_SPEC = importlib.util.spec_from_file_location("verdict_select", SCRIPT_PATH)
assert _SPEC is not None and _SPEC.loader is not None
verdict_select = importlib.util.module_from_spec(_SPEC)
sys.modules["verdict_select"] = verdict_select
_SPEC.loader.exec_module(verdict_select)

HEAD_SHA = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
OLD_SHA = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
ALLOWLIST = ["cursor[bot]"]


def _issue_comment(
    comment_id: int,
    login: str,
    body: str,
    created_at: str,
    updated_at: str | None = None,
) -> dict:
    return {
        "id": comment_id,
        "user": {"login": login},
        "body": body,
        "created_at": created_at,
        "updated_at": updated_at or created_at,
    }


def _review(
    review_id: int,
    login: str,
    body: str,
    submitted_at: str,
    commit_id: str | None,
    state: str = "COMMENTED",
) -> dict:
    return {
        "id": review_id,
        "user": {"login": login},
        "body": body,
        "submitted_at": submitted_at,
        "commit_id": commit_id,
        "state": state,
    }


def _review_comment(
    comment_id: int,
    login: str,
    body: str,
    created_at: str,
    commit_id: str | None,
    original_commit_id: str | None,
) -> dict:
    return {
        "id": comment_id,
        "user": {"login": login},
        "body": body,
        "created_at": created_at,
        "commit_id": commit_id,
        "original_commit_id": original_commit_id,
    }


class VerdictSelectTests(unittest.TestCase):
    def test_stale_pass_after_new_push_is_ignored(self) -> None:
        result = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            issue_comments=[
                _issue_comment(
                    1,
                    "cursor[bot]",
                    "Looks good.\nVERDICT: PASS",
                    created_at="2026-12-03T09:59:59Z",
                )
            ],
        )
        self.assertEqual(result["state"], "pending")

    def test_issue_comment_at_exact_push_time_is_not_after_push(self) -> None:
        result = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            issue_comments=[
                _issue_comment(
                    1,
                    "cursor[bot]",
                    "VERDICT: PASS",
                    created_at="2026-12-03T10:00:00Z",
                )
            ],
        )
        self.assertEqual(result["state"], "pending")

    def test_fresh_issue_comment_after_push_sets_success(self) -> None:
        result = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            issue_comments=[
                _issue_comment(
                    1,
                    "cursor[bot]",
                    "Reviewed.\n\nVERDICT: PASS\n",
                    created_at="2026-12-03T10:00:01Z",
                )
            ],
        )
        self.assertEqual(result["state"], "success")

    def test_missing_head_pushed_at_fails_closed_for_issue_comments(self) -> None:
        result = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at=None,
            allowlist=ALLOWLIST,
            issue_comments=[
                _issue_comment(
                    1,
                    "cursor[bot]",
                    "VERDICT: PASS",
                    created_at="2026-12-03T10:05:00Z",
                )
            ],
        )
        self.assertEqual(result["state"], "pending")

    def test_edited_old_comment_ignores_updated_at(self) -> None:
        result = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            issue_comments=[
                _issue_comment(
                    1,
                    "cursor[bot]",
                    "VERDICT: PASS",
                    created_at="2026-12-03T09:00:00Z",
                    updated_at="2026-12-03T10:30:00Z",
                )
            ],
        )
        self.assertEqual(result["state"], "pending")

    def test_reanchored_inline_comment_uses_original_commit_id(self) -> None:
        result = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            review_comments=[
                _review_comment(
                    10,
                    "cursor[bot]",
                    "VERDICT: PASS",
                    created_at="2026-12-03T10:05:00Z",
                    commit_id=HEAD_SHA,
                    original_commit_id=OLD_SHA,
                )
            ],
        )
        self.assertEqual(result["state"], "pending")

    def test_inline_comment_matching_original_commit_id_counts(self) -> None:
        result = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            review_comments=[
                _review_comment(
                    10,
                    "cursor[bot]",
                    "VERDICT: PASS",
                    created_at="2026-12-03T10:05:00Z",
                    commit_id=HEAD_SHA,
                    original_commit_id=HEAD_SHA,
                )
            ],
        )
        self.assertEqual(result["state"], "success")

    def test_null_or_missing_commit_id_never_counts(self) -> None:
        result_review = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            reviews=[
                _review(1, "cursor[bot]", "VERDICT: PASS", "2026-12-03T10:05:00Z", None),
                {
                    "id": 2,
                    "user": {"login": "cursor[bot]"},
                    "body": "VERDICT: PASS",
                    "submitted_at": "2026-12-03T10:06:00Z",
                    "state": "APPROVED",
                },
            ],
        )
        self.assertEqual(result_review["state"], "pending")

        result_inline = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            review_comments=[
                _review_comment(
                    3,
                    "cursor[bot]",
                    "VERDICT: PASS",
                    "2026-12-03T10:05:00Z",
                    commit_id=HEAD_SHA,
                    original_commit_id=None,
                ),
                {
                    "id": 4,
                    "user": {"login": "cursor[bot]"},
                    "body": "VERDICT: PASS",
                    "created_at": "2026-12-03T10:06:00Z",
                    "commit_id": HEAD_SHA,
                },
            ],
        )
        self.assertEqual(result_inline["state"], "pending")

    def test_same_second_tie_within_one_id_space_orders_by_id(self) -> None:
        ts = "2026-12-03T10:05:00Z"
        fail_then_pass = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            issue_comments=[
                _issue_comment(101, "cursor[bot]", "VERDICT: FAIL", ts),
                _issue_comment(102, "cursor[bot]", "VERDICT: PASS", ts),
            ],
        )
        self.assertEqual(fail_then_pass["state"], "success")

        pass_then_fail = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            issue_comments=[
                _issue_comment(201, "cursor[bot]", "VERDICT: PASS", ts),
                _issue_comment(202, "cursor[bot]", "VERDICT: FAIL", ts),
            ],
        )
        self.assertEqual(pass_then_fail["state"], "failure")

    def test_same_second_tie_across_id_spaces_prefers_failure_over_pass(self) -> None:
        ts = "2026-12-03T10:05:00Z"
        result = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            issue_comments=[
                _issue_comment(10, "cursor[bot]", "VERDICT: FAIL", ts),
            ],
            reviews=[
                _review(999999, "cursor[bot]", "VERDICT: PASS", ts, HEAD_SHA),
            ],
        )
        self.assertEqual(result["state"], "failure")

    def test_non_allowlisted_author_is_ignored(self) -> None:
        result = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            issue_comments=[
                _issue_comment(
                    1,
                    "cursor[bot]",
                    "VERDICT: FAIL",
                    "2026-12-03T10:01:00Z",
                ),
                _issue_comment(
                    2,
                    "unlisted-user",
                    "VERDICT: PASS",
                    "2026-12-03T10:02:00Z",
                ),
                _issue_comment(
                    3,
                    "attacker",
                    "VERDICT: PASS",
                    "2026-12-03T10:03:00Z",
                ),
            ],
        )
        self.assertEqual(result["state"], "failure")

    def test_malformed_verdict_sets_failure(self) -> None:
        malformed_lines = [
            "VERDICT: pass",
            "VERDICT: MAYBE",
            " VERDICT: PASS",
            "VERDICT: PASS ",
            "VERDICT: PASS (lgtm)",
            "verdict: pass",
        ]
        for line in malformed_lines:
            with self.subTest(line=line):
                result = verdict_select.select_verdict(
                    head_sha=HEAD_SHA,
                    head_pushed_at="2026-12-03T10:00:00Z",
                    allowlist=ALLOWLIST,
                    issue_comments=[
                        _issue_comment(1, "cursor[bot]", line, "2026-12-03T10:01:00Z")
                    ],
                )
                self.assertEqual(result["state"], "failure")

    def test_missing_verdict_sets_pending(self) -> None:
        result = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            issue_comments=[
                _issue_comment(
                    1,
                    "cursor[bot]",
                    "VERDICT: PASS\nActually still checking one more file.",
                    "2026-12-03T10:01:00Z",
                )
            ],
        )
        self.assertEqual(result["state"], "pending")

    def test_dismissed_review_is_ignored(self) -> None:
        result = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            reviews=[
                _review(
                    5,
                    "cursor[bot]",
                    "VERDICT: PASS",
                    "2026-12-03T10:05:00Z",
                    HEAD_SHA,
                    state="DISMISSED",
                )
            ],
        )
        self.assertEqual(result["state"], "pending")

    def test_pass_then_later_fail_sets_failure(self) -> None:
        result = verdict_select.select_verdict(
            head_sha=HEAD_SHA,
            head_pushed_at="2026-12-03T10:00:00Z",
            allowlist=ALLOWLIST,
            reviews=[
                _review(
                    1,
                    "cursor[bot]",
                    "VERDICT: PASS",
                    "2026-12-03T10:01:00Z",
                    HEAD_SHA,
                )
            ],
            issue_comments=[
                _issue_comment(
                    2,
                    "cursor[bot]",
                    "Found a regression.\nVERDICT: FAIL",
                    "2026-12-03T10:02:00Z",
                )
            ],
        )
        self.assertEqual(result["state"], "failure")

    def test_cli_json_roundtrip(self) -> None:
        payload = {
            "head_sha": HEAD_SHA,
            "head_pushed_at": "2026-12-03T10:00:00Z",
            "allowlist": ALLOWLIST,
            "issue_comments": [
                _issue_comment(1, "cursor[bot]", "VERDICT: PASS", "2026-12-03T10:01:00Z")
            ],
            "reviews": [],
            "review_comments": [],
        }
        proc = subprocess.run(
            [sys.executable, str(SCRIPT_PATH)],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=True,
        )
        output = json.loads(proc.stdout)
        self.assertEqual(output["state"], "success")


if __name__ == "__main__":
    unittest.main()
