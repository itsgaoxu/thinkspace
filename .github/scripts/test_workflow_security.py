"""Stdlib-only structural security checks for GitHub Actions workflows."""

from __future__ import annotations

from pathlib import Path
import re
import unittest

WORKFLOWS_DIR = Path(__file__).resolve().parents[1] / "workflows"
REVIEW_VERDICT_PATH = WORKFLOWS_DIR / "review-verdict.yml"
REVIEW_RELAY_PATH = WORKFLOWS_DIR / "review-event-relay.yml"

PR_REF_REVIEW_EVENTS = {"pull_request_review", "pull_request_review_comment"}
TRUSTED_DEFAULT_BRANCH_EVENTS = {
    "pull_request_target",
    "issue_comment",
    "workflow_run",
}


def _strip_comment(line: str) -> str:
    return re.sub(r"(?:^|\s)#.*$", "", line)


def _extract_on_events(text: str) -> set[str]:
    """Extract event names from the top-level `on:` block of a workflow file."""
    lines = text.splitlines()
    events: set[str] = set()
    in_on = False
    event_indent: int | None = None

    for raw in lines:
        cleaned = _strip_comment(raw).rstrip()
        if not cleaned.strip():
            continue

        if not in_on:
            match = re.match(r"^on:\s*(.*)$", cleaned)
            if match:
                inline = match.group(1).strip()
                if inline.startswith("[") and inline.endswith("]"):
                    for item in inline[1:-1].split(","):
                        name = item.strip().strip("'\"")
                        if name:
                            events.add(name)
                    return events
                if inline:
                    events.add(inline.strip("'\""))
                    return events
                in_on = True
            continue

        # A new top-level key ends the `on:` block.
        if not cleaned.startswith((" ", "\t")):
            break

        indent = len(cleaned) - len(cleaned.lstrip(" "))
        stripped = cleaned.lstrip(" ")

        # Handle list syntax under `on:`: `- event_name`
        if stripped.startswith("- "):
            if event_indent is None or indent == event_indent:
                event_indent = indent
                item = stripped[2:].strip().strip("'\"")
                if item:
                    events.add(item)
            continue

        if event_indent is None:
            event_indent = indent

        if indent == event_indent and ":" in stripped:
            key = stripped.split(":", 1)[0].strip().strip("'\"")
            if key:
                events.add(key)

    return events


def _active_text(text: str) -> str:
    """Return workflow text with YAML comments stripped."""
    return "\n".join(_strip_comment(line) for line in text.splitlines())


class WorkflowSecurityTests(unittest.TestCase):
    def test_no_pr_ref_review_workflow_writes_statuses_or_checks_out_code(self) -> None:
        workflow_files = sorted(
            list(WORKFLOWS_DIR.glob("*.yml")) + list(WORKFLOWS_DIR.glob("*.yaml"))
        )
        self.assertTrue(workflow_files, "Expected at least one workflow file")

        for wf in workflow_files:
            text = wf.read_text(encoding="utf-8")
            events = _extract_on_events(text)
            if not (events & PR_REF_REVIEW_EVENTS):
                continue

            active = _active_text(text)
            with self.subTest(workflow=wf.name):
                self.assertNotRegex(
                    active,
                    r"\bstatuses\s*:\s*write\b",
                    f"{wf.name} combines PR-ref review events with statuses: write",
                )
                self.assertNotRegex(
                    active,
                    r"\bwrite-all\b",
                    f"{wf.name} combines PR-ref review events with write-all",
                )
                self.assertNotIn(
                    "actions/checkout",
                    active,
                    f"{wf.name} must not check out PR code on review events",
                )
                self.assertNotIn(
                    "secrets.",
                    active,
                    f"{wf.name} must not access secrets on review events",
                )
                self.assertRegex(
                    active,
                    r"(?m)^permissions:\s*\{\s*\}\s*$",
                    f"{wf.name} must declare empty permissions: {{}}",
                )

    def test_review_verdict_uses_only_default_branch_triggers(self) -> None:
        text = REVIEW_VERDICT_PATH.read_text(encoding="utf-8")
        events = _extract_on_events(text)
        active = _active_text(text)

        self.assertEqual(events, TRUSTED_DEFAULT_BRANCH_EVENTS)
        self.assertTrue(events.isdisjoint(PR_REF_REVIEW_EVENTS))
        self.assertNotIn("pull_request", events)

        # Must pin workflow_run to the relay workflow path and review events only.
        self.assertIn(
            "github.event.workflow_run.path == '.github/workflows/review-event-relay.yml'",
            active,
        )
        self.assertIn(
            "github.event.workflow_run.event == 'pull_request_review'",
            active,
        )
        self.assertIn(
            "github.event.workflow_run.event == 'pull_request_review_comment'",
            active,
        )

        # Must never trust relay artifacts.
        self.assertNotIn("download-artifact", active)
        self.assertNotIn("downloadArtifact", active)

        # Checkout must target default branch only, without persisted credentials,
        # and must not run on pull_request_target.
        self.assertIn("if: github.event_name != 'pull_request_target'", active)
        self.assertIn("ref: ${{ github.event.repository.default_branch }}", active)
        self.assertIn("persist-credentials: false", active)

        # Allowlist must remain cursor[bot] only.
        self.assertRegex(active, r'(?m)^\s*VERDICT_ALLOWLIST:\s*"cursor\[bot\]"\s*$')

    def test_review_event_relay_matches_verdict_workflow_name(self) -> None:
        relay_text = REVIEW_RELAY_PATH.read_text(encoding="utf-8")
        verdict_text = REVIEW_VERDICT_PATH.read_text(encoding="utf-8")

        relay_events = _extract_on_events(relay_text)
        self.assertEqual(relay_events, PR_REF_REVIEW_EVENTS)
        self.assertRegex(
            _active_text(relay_text), r"(?m)^name:\s*Review Event Relay\s*$"
        )
        self.assertIn("workflows: [Review Event Relay]", _active_text(verdict_text))


if __name__ == "__main__":
    unittest.main()
