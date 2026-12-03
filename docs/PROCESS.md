# Review Process

## Submitting a review verdict

The `review/verdict` commit status comes from [review-verdict.yml](../.github/workflows/review-verdict.yml). Full rules are in [REPO-RULES.md](REPO-RULES.md).

- Submit the verdict as a formal PR review (Comment, Approve, or Request changes) on the current PR head commit.
- The last non-empty line of the review body is exactly `VERDICT: PASS` or `VERDICT: FAIL`.
- Only allowlisted authors count. The allowlist is `cursor[bot]`.
- Plain PR comments (issue comments) are ignored. If the only verdict is a plain comment, `review/verdict` stays `pending` and its description asks for a formal PR review.
- A verdict on an older commit or a dismissed review does not count. After a new push, review the new head commit again.
- An inline review comment counts only when it was created on the head commit (`original_commit_id`).
