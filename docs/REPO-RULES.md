# Repository Rules: CI and Review Verdict

This document defines the baseline CI check, the automated `review/verdict` status workflow, and the required status checks for `main`.

## 1. Review Verdict Format

The workflow [review-verdict.yml](../.github/workflows/review-verdict.yml) evaluates PR comments (`issue_comment`), PR reviews (`pull_request_review`), and inline PR review comments (`pull_request_review_comment`) from allowlisted authors using [verdict_select.py](../.github/scripts/verdict_select.py), and sets the `review/verdict` commit status on the PR head SHA.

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

## 3. Preventing Stale Verdicts

- When a PR is `opened`, `reopened`, or updated with new commits (`synchronize`), `review-verdict.yml` runs on `pull_request_target` (with no checkout) and immediately sets `review/verdict` to `pending` on the new PR head SHA.
- On comment and review events (`created`, `edited`, `deleted`, `submitted`, `dismissed`), the workflow checks out only the trusted default branch to run [verdict_select.py](../.github/scripts/verdict_select.py) and uses `GITHUB_TOKEN` with minimal permissions (`contents: read`, `statuses: write`, `pull-requests: read`, `issues: read`).
- Issue comments (`issue_comment`) count only when their `created_at` timestamp is strictly after the GitHub server-side push time (`Commit.pushedDate`) of the current head SHA; `updated_at` is ignored so editing an older comment cannot bless a newer commit.
- Before writing `success`, the workflow re-reads the PR head and skips the status write if `head.sha` has moved.
- PR reviews (`pull_request_review`) count only when `commit_id` equals the current head SHA and the review is not `DISMISSED`.
- Inline review comments (`pull_request_review_comment`) count only when `original_commit_id` equals the current head SHA (never the mutable diff-anchor `commit_id`). Missing or `null` commit IDs never count.
- Deleting an allowlisted comment or dismissing an allowlisted review triggers a recomputation of `review/verdict`.

## 4. Required Status Checks on `main`

Repository branch protection on `main` must require the following status checks to pass before merging:

1. `ci` — baseline CI job from [ci.yml](../.github/workflows/ci.yml)
2. `review/verdict` — review verdict commit status from [review-verdict.yml](../.github/workflows/review-verdict.yml)

**Warning:** Branch protection must require the commit status context `review/verdict`, **not** the GitHub Actions job name `review-verdict`. The `review-verdict` job exits `0` (green) even when it writes a `pending` or `failure` commit status, so requiring the job name instead of `review/verdict` would allow a `FAIL` verdict to merge.

Branch protection rules are managed by the repository owner in GitHub settings; agents must not alter branch protection.
