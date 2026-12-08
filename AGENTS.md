## Automated review

Pullfrog reviews every pull request and every new issue in this repo, running
`deepseek-v4.1-flash-fast` through the Coral Bricks gateway. Two workflows:
`.github/workflows/pullfrog-review.yml` for pull requests and
`.github/workflows/pullfrog-issue-review.yml` for issues. Both post as `pullfrog[bot]`.

**Both reviewers are advisory.** Neither is a required check and neither blocks a merge.
Their threads still get resolved, but nobody waits on them and nobody has to act on a
finding.

Add the `no-review` label to a pull request or an issue to skip it. Pullfrog reviews a
pull request once, when it opens or becomes ready for review, so pushing a fix does not
trigger another round.

### Handling review feedback

1. Poll the pull request for new reviewer comments.
2. For each finding, decide whether it is real and in scope. Fix it if so. If it is not,
   say why in a reply (wrong, out of scope, or already handled) and move on.
3. Commit the fix and push.
4. Reply on the thread naming what changed (for example `fixed in <sha>`), or give the
   reason you are declining, then resolve the thread either way.

On issues, Pullfrog posts at most one comment, and only when something would change what
a maintainer does next. Most issues get no comment at all. It never labels, closes or
edits an issue, so there is nothing to resolve there.

## Testing

- Tests are self-contained: build inputs inline and assert on the behavior of the method
  under test. Never hard-code references to specific fixture or catalog entries (for
  example `example-gpu-300w`, or a real record id) as the expectation — when such an
  entry is edited or renamed, the test must not fail for that reason.
- Tests that read real catalog records assert invariants (for example "every vendor label
  maps to the vocabulary") and skip gracefully with `skipTest` when records are renamed;
  they never pin specific record ids.
- Every checker behavior change gets a unit test for the new behavior (for example: a
  null physical-fit dimension must never produce status `valid`).
