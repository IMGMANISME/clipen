# Contributing to Clipen

Thanks for helping make Clipen better. This guide covers working on Clipen itself: the Python workbench, the web app in `apps/web`, and the npm installer.

## Ways to contribute

- **Report a bug** with the [bug report template](https://github.com/IMGMANISME/clipen/issues/new?template=bug_report.yml). Include steps that reproduce it.
- **Suggest a feature** with the [feature request template](https://github.com/IMGMANISME/clipen/issues/new?template=feature_request.yml). Describe the editing problem before the solution.
- **Report a security issue** privately, as described in [SECURITY.md](SECURITY.md).
- **Send a pull request** as described below.

## What to open a PR for

Open a PR directly for:

- Bug fixes, crashes, and regressions.
- Small, focused polish: typos, docs, missing translations, a clearly wrong style.
- Tests for behavior that already exists.

Open an issue first and wait for agreement before working on:

- New features or changes to how an existing workflow behaves.
- New dependencies.
- Refactors, renames, or moves that don't fix a bug.

Keep each PR to one problem, with the code, tests, and docs that fix needs.

## Privacy

Clipen works on people's own footage. In issues, PRs, screenshots, and test fixtures, use synthetic or de-identified material. Never include private videos, transcripts, faces of people who didn't agree to it, tokens, workbench URLs, or full local paths.

## Setup

You need an Apple silicon Mac, Python 3.10+, Node.js 20.19+ or 22.12+ (required by the web build tools), and FFmpeg (`brew install ffmpeg`).

```bash
git clone https://github.com/IMGMANISME/clipen.git
cd clipen
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -r requirements/runtime.txt -r requirements/dev.txt
python -m pip install --no-deps -e .
(cd apps/web && npm ci)
```

## Checks

These are the same checks CI runs on every pull request:

```bash
PYTHONPATH=tests/python python -m unittest discover -s tests/python
(cd apps/web && npm run lint && npm test && npm run build)
npm test
```

## Pull requests

- Branch from `main`.
- Use a conventional commit title, such as `fix: align the footage inventory card` or `feat: select the AI model in Clipen`.
- Say what you ran or clicked through and what you saw. For UI changes, attach before and after screenshots or a short clip to the PR instead of committing them.
- Mention anything you could not check.

## Code of conduct

Everyone taking part is expected to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

---

# 參與貢獻

感謝你願意幫忙改善 Clipen。

- **回報問題**請用[問題回報範本](https://github.com/IMGMANISME/clipen/issues/new?template=bug_report.yml)；**功能建議**請用[功能建議範本](https://github.com/IMGMANISME/clipen/issues/new?template=feature_request.yml)；**安全性問題**請依 [SECURITY.md](SECURITY.md) 私下回報。
- 修正錯誤、錯字、翻譯與補測試可以直接發 PR；新功能、改變既有流程、新增依賴或重構，請先開 issue 討論。
- 每個 PR 只處理一件事。請說明你實際測了什麼、看到什麼；介面改動請在 PR 附上前後截圖或短片。
- 請使用合成或去識別素材，不要附上私人影片、逐字稿、未同意入鏡者的臉、Token、工作台網址或完整本機路徑。
- 環境建置與檢查指令同上方英文段落。
