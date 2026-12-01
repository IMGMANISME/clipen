<div align="center">

<img src=".github/assets/logo.svg" width="72" alt="Clipen" />

# Clipen

**Let AI do the cutting. You decide how it's cut.**

Pick an editing template, hand over your footage, and Clipen edits the film with the Claude Code or Codex you already use.<br />
Leave notes on the timeline as you watch, and the AI follows them. Nothing is uploaded; it all happens on your Mac.

**English** · [繁體中文](README.zh-TW.md)

[![npm](https://img.shields.io/npm/v/@clipen/clipen-cli?color=e9b44c&label=npm)](https://www.npmjs.com/package/@clipen/clipen-cli) [![License: MIT](https://img.shields.io/badge/license-MIT-e9b44c)](LICENSE) ![macOS Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-1f2026) ![Claude Code or Codex](https://img.shields.io/badge/AI-Claude%20Code%20%7C%20Codex-1f2026)

<br />

<img src=".github/assets/workbench.jpg" alt="The Clipen workbench: the film, review notes and a multi-track timeline" />

</div>

## Get started

```bash
npx @clipen/clipen-cli          # install
cd the-folder-for-your-projects
clipen claude                   # or clipen codex
```

The workbench opens in your browser: create a project, point it at your footage folder, pick a template and press Start.

## Features

### 🎬 Editing templates

A template sets how the story is told, the pace, and the look of captions and graphics; what you write always comes first. Nine are built in: travel vlog, food review, daily vlog, product review, event recap, short-form highlights, unboxing, travel highlights and product demo.

<img src=".github/assets/templates.jpg" alt="The nine editing templates built into Clipen" />

You can add templates others share or make your own. A template is just text and reference images, in the same format as Agent Skills; start from [`examples/skills`](examples/skills).

### 📝 Review notes

Leave a note at any moment as you watch: Change, Remove, Keep, Play up, Place or Sound. A note can point at a whole shot or at one caption or graphic; send them and the AI works through each one and reports back.

Only what needs your decision, or what Clipen truly cannot do, is left open, and it carries over to the next round.

### ✏️ Fix it yourself

For small things you don't want to wait for the AI on, change them directly and watch the film update as you go:

- **Captions**: change the words, mark the word to stress, change the delivery
- **Graphics**: drag, stretch or move title cards and place labels to another track, or retype their text
- **Made a mistake**: <kbd>⌘Z</kbd> undoes and <kbd>⇧⌘Z</kbd> redoes; every round of edits is kept as a version you can go back to

Thirteen Chinese and Japanese typefaces are included, and every graphic the AI makes shares one look; what you change by hand is kept the next time the AI edits.

### 🔒 Stays on your computer

- Speech recognition runs locally; transcripts and captions never leave your Mac
- The AI is called only after you confirm on screen, using Claude Code's or Codex's own sign-in and plan
- Music comes from licensed sources and is credited automatically
- Download the MP4 and post it

## Requirements

- A Mac with Apple silicon (M series)
- [Node.js](https://nodejs.org) 20.12 or later
- [Claude Code](https://claude.com/claude-code) or the [Codex CLI](https://github.com/openai/codex), signed in

It installs in one line, with nothing else to set up:

```sh
npx @clipen/clipen-cli
```

- **Everything in one folder**: `~/Library/Application Support/Clipen` holds the runtime, the speech model (about 3 GB), the browser that draws the graphics, and ffmpeg, downloaded only when your Mac has none
- **Leaves your other software alone**: it installs, upgrades or changes none of the tools you already have, and never needs sudo
- **One line of setup**: it adds a PATH line to `~/.zshrc` so you can type `clipen`
- **One line to remove**: `clipen uninstall` deletes all of the above, that line included; your projects, footage and exports are kept

| Command | What it does |
| --- | --- |
| `clipen` | Lists every command |
| `clipen claude` / `clipen codex` | Opens the workbench for the current folder |
| `clipen update` | Updates to the latest version; your projects are kept |
| `clipen uninstall` | Removes Clipen's program, models and command; keeps projects, footage and exports |
| `clipen language en` / `zh-TW` / `auto` | Sets Clipen's language (Terminal, web and what the AI writes); `auto` follows the system. The web page can switch it too, top right |

Projects live in a `.clipen` folder inside the folder you open; your footage stays where it is.

## Feedback

[Issues and ideas](https://github.com/IMGMANISME/clipen/issues) are welcome. Please don't attach private footage, credentials or full local paths.

## License

[MIT](LICENSE) © [GMAN](https://github.com/IMGMANISME). The bundled fonts are under the SIL Open Font License; see [`src/clipen/rendering/fonts`](src/clipen/rendering/fonts).
