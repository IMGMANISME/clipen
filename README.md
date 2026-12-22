<div align="center">

<img src=".github/assets/logo.svg" width="72" alt="Clipen" />

# Clipen

**Let AI do the cutting. You decide how it's cut.**

Pick an editing template, hand over your footage, and Clipen edits the film with the Claude Code, Codex or Antigravity you already use.<br />
Leave notes on the timeline as you watch, and the AI follows them. Speech recognition and video processing run on your Mac; AI editing uses your selected Claude Code, Codex or Antigravity service.

**English** · [繁體中文](README.zh-TW.md)

[![npm](https://img.shields.io/npm/v/@clipen/clipen-cli?color=e9b44c&label=npm)](https://www.npmjs.com/package/@clipen/clipen-cli) [![License: MIT](https://img.shields.io/badge/license-MIT-e9b44c)](LICENSE) ![macOS Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-1f2026) ![Claude Code, Codex or Antigravity](https://img.shields.io/badge/AI-Claude%20Code%20%7C%20Codex%20%7C%20Antigravity-1f2026)

<br />

<img src=".github/assets/workbench.jpg" alt="The Clipen workbench: the film, review notes and a multi-track timeline" />

</div>

## Get started

```bash
npx @clipen/clipen-cli          # install
# Open a new Terminal after installation
cd the-folder-for-your-projects
clipen claude                   # or clipen codex / clipen antigravity
```

On Windows, type `npx.cmd` instead of `npx` in PowerShell: its default settings refuse to run `npx.ps1`, and `npx.cmd` needs no change to them. Then, as on a Mac, open a new terminal and type `clipen claude`.

After installation, open a new Terminal before running `clipen`. Keep the workbench’s Terminal running. In the browser, confirm your AI provider is connected, then create a project, point it at your footage folder, pick a template and press Start.

## Features

### 🎬 Editing templates

A template sets how the story is told, the pace, and the look of captions and graphics; what you write always comes first. Eleven are built in: travel effects reel, travel vlog, food review, daily vlog, product review, event recap, short-form highlights, unboxing, travel highlights, product demo and people-led travel program.

<img src=".github/assets/templates.jpg" alt="Editing templates built into Clipen" />

### 📝 Review notes

Leave a note at any moment as you watch: Change, Remove, Keep, Play up, Place or Sound. A note can point at a whole shot or at one caption or graphic; send them and the AI works through each one and reports back.

Unresolved notes remain visible for the next round. Review the AI’s replies and results before accepting a revision.

### ✏️ Fix it yourself

For small things you don't want to wait for the AI on, change them directly and watch the film update as you go:

- **Captions**: change the words, mark the word to stress, change the delivery
- **Graphics**: drag, stretch or move title cards and place labels to another track, or retype their text
- **Made a mistake**: <kbd>⌘Z</kbd> undoes and <kbd>⇧⌘Z</kbd> redoes; version history lets you review and restore earlier saved results

Thirteen Chinese and Japanese typefaces are included, and every graphic the AI makes shares one look; review the details you changed by hand after each AI revision.

### 🔒 Local processing and AI services

- Speech recognition and video processing run locally. AI editing can provide your brief, review notes, footage-related text (including transcript excerpts), and image snapshots to the selected AI tool. This content may be sent to its service under that provider’s data policies
- The AI is called only after you confirm on screen, using Claude Code's, Codex's or Antigravity's own sign-in and plan
- To tell you about new versions, Clipen reads the latest version number on npm and the public release notes on clipen.app. Nothing about your projects, footage or account is sent
- Clipen records source and license information for selected music. Check the track’s terms for your intended use before publishing
- Export an MP4, review the result, and confirm you have permission to publish the footage and music

## Requirements

- A Mac with Apple silicon (M series)
- [Node.js](https://nodejs.org) 20.12 or later, running natively as `arm64`
- [Claude Code](https://claude.com/claude-code), the [Codex CLI](https://github.com/openai/codex) or the [Antigravity CLI (`agy`)](https://antigravity.google), signed in

Once the prerequisites above are ready, run this in an interactive Terminal and follow the confirmation prompts:

```sh
npx @clipen/clipen-cli
```

- **Everything in one folder**: `~/Library/Application Support/Clipen` holds the runtime, the speech model, the browser that draws the graphics, and ffmpeg, downloaded only when your Mac has none
- **First download**: about 2.85 GB (speech recognition about 2.77 GB, runtime about 80 MB), plus about 150 MB for Chromium when Chrome isn't installed and about 57 MB for ffmpeg when it's missing, so about 3.1 GB at most. Keep at least 4 GB free. The installer shows its estimate before downloading; it usually takes 5–15 minutes, depending on your connection
- **Leaves your other software alone**: it installs, upgrades or changes none of the tools you already have, and never needs sudo
- **Shell command setup**: it adds a managed PATH block to `~/.zshrc` (or `~/.bash_profile` for bash on macOS) so you can type `clipen`
- **One line to remove**: `clipen uninstall` deletes all of the above, the managed PATH block included; your projects, footage and exports are kept

| Command | What it does |
| --- | --- |
| `clipen` | Lists every command |
| `clipen claude` / `clipen codex` / `clipen antigravity` | Opens the workbench for the current folder |
| `clipen claude --detach` (or `codex`, `antigravity`) | Runs Clipen in the background, so it keeps going after the Terminal closes; prints a `CLIPEN_READY` line with the address for an AI to read |
| `clipen stop` | Closes any running Clipen, including one in the background |
| `npx @clipen/clipen-cli install --yes` | Installs without asking, for an AI setting Clipen up for you |
| `clipen update` | Updates to the latest version; your projects are kept |
| `clipen uninstall` | Removes Clipen's program, models and command; keeps projects, footage and exports |
| `clipen language en` / `zh-TW` / `auto` | Sets Clipen's language (Terminal, web and what the AI writes); `auto` follows the system. The web page can switch it too, top right |

Projects live in a `.clipen` folder inside the folder you open; your footage stays where it is.

## Before your first cut

- **Footage**: video in MP4, MOV, M4V, MKV, WebM, AVI, MTS/M2TS, MXF, BRAW or R3D; audio and still images in the same folder can be used too
- **AI usage**: every production run and revision uses your Claude Code, Codex or Antigravity plan. How much depends on the length of your footage and how many revisions you ask for; Clipen itself charges nothing
- **Keep the Terminal open**: closing the workbench's Terminal stops the workbench and any AI run in progress. Saved versions stay in the project

## Troubleshooting

- **AI not connected**: sign in with the AI tool itself in Terminal first, then run `clipen claude` / `clipen codex` / `clipen antigravity` again
- **Port 4200 is in use**: Clipen picks a free port by itself; open the address printed in Terminal
- **The command `clipen` isn't found**: open a new Terminal after installation so the PATH change takes effect
- **Running from source**: building the web interface needs Node.js 20.19+ or 22.12+

## Feedback

[Issues and ideas](https://github.com/IMGMANISME/clipen/issues) are welcome. Please don't attach private footage, credentials or full local paths.

## License

MIT © [GMAN](https://github.com/IMGMANISME)

The bundled fonts are under the SIL Open Font License; see [`src/clipen/rendering/fonts`](src/clipen/rendering/fonts).
