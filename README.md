<div align="center">

<img src=".github/assets/logo.svg" width="72" alt="Clipen" />

# Clipen

**AI edits. You direct.**

Hand over your footage and say what film you want.<br />
Clipen cuts it on your computer, with the Claude Code, Codex or Antigravity you already use.

**[clipen.app](https://clipen.app)**

**English** · [繁體中文](README-zh-TW.md)

[![npm](https://img.shields.io/npm/v/@clipen/clipen-cli?color=e9b44c&label=npm)](https://www.npmjs.com/package/@clipen/clipen-cli) [![License: MIT](https://img.shields.io/badge/license-MIT-e9b44c)](LICENSE) ![Mac with Apple silicon](https://img.shields.io/badge/Mac-Apple%20silicon-1f2026) ![64-bit Windows](https://img.shields.io/badge/Windows-x64-1f2026)

<br />

<img src=".github/assets/workbench.jpg" alt="The Clipen editing page: a film by the sea, two notes beside it and the timeline below" />

</div>

## What it does

- **Start with a sentence.** Choose your footage, say what you want, and the AI makes the first cut. Photos, music, voice-over, logos, GIFs and your own typefaces can go in too.
- **Point at what you'd change.** Leave a note on the timeline and the AI works from it. You can also fix small things yourself.
- **Keep your footage.** Clipen never changes or uploads your video files. The AI you choose sees still pictures, transcripts and what you write. [Privacy policy](PRIVACY.md)
- **Free and open source.** Editing uses your own AI plan.

<a name="requirements"></a>

## Install

```bash
npx @clipen/clipen-cli
```

Then open a new terminal window and run `clipen claude`, `clipen codex` or `clipen antigravity`.

You need an M-series Mac or 64-bit Windows, [Node.js](https://nodejs.org) 20.12 or later, and one of those AI tools, signed in. On Windows, type `npx.cmd` instead of `npx`. The first download is about 3 GB, or 8 GB on Windows with an NVIDIA graphics card.

`clipen uninstall` removes Clipen and keeps your projects, footage and exports.

**Guides and answers are on [clipen.app](https://clipen.app).**

## Feedback

Problems and ideas are welcome in [Issues](https://github.com/IMGMANISME/clipen/issues). To work on the code, see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) © [GMAN](https://github.com/IMGMANISME). Bundled fonts: [SIL Open Font License](src/clipen/rendering/fonts).

Clipen is independent and not affiliated with the makers of Claude Code, Codex or Antigravity.
