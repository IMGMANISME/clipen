<!--
Read CONTRIBUTING.md before opening a PR: https://github.com/IMGMANISME/clipen/blob/main/CONTRIBUTING.md
Use a conventional commit title, e.g. "fix: align the footage inventory card".
Do not attach private footage, transcripts, tokens, workbench URLs, or full local paths.
-->

## Problem

<!-- What's wrong or missing, in a sentence or two. For bugs, include steps to reproduce. -->

## Change

<!-- How this PR fixes it. -->

## Scope

<!-- Link the issue this fixes. New features, new dependencies, and refactors need an issue that was agreed on first. -->

## Verification

<!-- What you ran or clicked through, and what you saw. UI changes: before/after screenshots or a short clip, uploaded here, not committed. Mention anything you couldn't check. -->

- [ ] Python tests pass: `PYTHONPATH=tests/python python -m unittest discover -s tests/python`
- [ ] Web checks pass: `cd apps/web && npm run lint && npm test && npm run build`
- [ ] Installer tests pass: `npm test`
