# Repository Rules: CI and Review Verdict

This document defines the baseline CI check, the automated `review/verdict` status workflow, and the required status checks for `main`.

## 1. Review Verdict Format

The workflow [review-verdict.yml](../.github/workflows/review-verdict.yml) evaluates formal PR reviews and inline PR review comments from allowlisted authors using [verdict_select.py](../.github/scripts/verdict_select.py), and sets the `review/verdict` commit status on the PR head SHA. Review events reach it via the unprivileged relay workflow [review-event-relay.yml](../.github/workflows/review-event-relay.yml).

- The **last non-empty line** of the latest allowlisted comment or review must match one of these exact strings (case-sensitive, no leading or trailing spaces):
  - `VERDICT: PASS` -> sets `review/verdict` to `success`
  - `VERDICT: FAIL` -> sets `review/verdict` to `failure`
- A malformed `VERDICT:` line (for example `VERDICT: pass`, `VERDICT: MAYBE`, or extra text on the line) sets `review/verdict` to `failure`.
- A comment without a `VERDICT:` line on its last non-empty line sets `review/verdict` to `pending`.
- A missing or malformed verdict **never** produces `success`.
- Comment bodies are treated strictly as untrusted data: the workflow never checks out PR code, never executes PR code, and never interpolates comment text into shell commands.

## 2. Verdict Author Allowlist

- Allowed authors are configured in a single place: `env.VERDICT_ALLOWLIST` in [review-verdict.yml](../.github/workflows/review-verdict.yml) (comma-separated GitHub usernames, matched case-insensitively).
- Default allowlist: `cursor[bot]`.
- Comments or reviews from non-allowlisted authors are ignored and never override the current `review/verdict` status.

## 3. Workflow Trust Boundary and Preventing Stale Verdicts

GitHub runs `pull_request_review` and `pull_request_review_comment` workflows from the PR merge ref, so any job with `statuses: write` must not be triggered directly by those events. The status pipeline is split into two workflows:

- **[review-event-relay.yml](../.github/workflows/review-event-relay.yml)** (untrusted PR merge ref)
  - Events: `pull_request_review` (`submitted`, `edited`, `dismissed`), `pull_request_review_comment` (`created`, `edited`, `deleted`).
  - Runs with `permissions: {}`, checks out nothing, and uses no secrets. Its only purpose is to emit a `workflow_run` completion event.
- **[review-verdict.yml](../.github/workflows/review-verdict.yml)** (trusted default branch only)
  - Events: `pull_request_target` (`opened`, `reopened`, `synchronize`), `issue_comment` (`created`, `edited`, `deleted`), `workflow_run` (`workflows: [Review Event Relay]`, `types: [completed]`).
  - Holds minimal permissions (`contents: read`, `statuses: write`, `pull-requests: read`, `issues: read`). Every event here runs the default-branch workflow file.
  - When a PR is `opened`, `reopened`, or updated with new commits (`synchronize`), `pull_request_target` runs with no checkout and immediately sets `review/verdict` to `pending` on the new PR head SHA.
  - On `workflow_run`, the job runs only when `workflow_run.path == '.github/workflows/review-event-relay.yml'` and `workflow_run.event` is `pull_request_review` or `pull_request_review_comment`. It ignores relay artifacts and outputs, uses only trusted payload fields (`head_sha` and, if needed to disambiguate, `pull_requests`), re-fetches PR state, reviews, and comments from the GitHub API, and checks out only the default branch (`persist-credentials: false`) to run [verdict_select.py](../.github/scripts/verdict_select.py).
  - On `issue_comment`, the workflow ignores non-allowlisted authors and checks out only the default branch (`persist-credentials: false`) to run [verdict_select.py](../.github/scripts/verdict_select.py). Issue comments never count as verdicts because they carry no commit SHA; when the only allowlisted verdict is an issue comment, `review/verdict` stays `pending` and its description says to submit the verdict as a formal PR review.

Additional stale-verdict safeguards:

- Before writing `success`, the workflow re-reads the PR head and skips the status write if the PR is no longer open or `head.sha` has moved.
- PR reviews (`pull_request_review`) count only when `commit_id` equals the current head SHA and the review is not `DISMISSED`.
- Inline review comments (`pull_request_review_comment`) count only when `original_commit_id` equals the current head SHA (never the mutable diff-anchor `commit_id`). Missing or `null` commit IDs never count.
- Deleting an allowlisted comment or dismissing an allowlisted review triggers a recomputation of `review/verdict`.

## 4. Required Status Checks on `main`

Repository branch protection on `main` must require the following status checks to pass before merging:

1. `ci` — baseline CI job from [ci.yml](../.github/workflows/ci.yml)
2. `review/verdict` — review verdict commit status from [review-verdict.yml](../.github/workflows/review-verdict.yml)

**Warning:** Branch protection must require the commit status context `review/verdict`, **not** the GitHub Actions job name `review-verdict`. The `review-verdict` job exits `0` (green) even when it writes a `pending` or `failure` commit status, so requiring the job name instead of `review/verdict` would allow a `FAIL` verdict to merge.

Branch protection rules are managed by the repository owner in GitHub settings; agents must not alter branch protection.
