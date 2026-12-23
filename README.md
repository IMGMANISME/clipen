<div align="center">

<img src=".github/assets/logo.svg" width="72" alt="Clipen" />

# Clipen

**Let AI do the cutting. You decide how it's cut.**

Pick an editing template, hand over your footage, and Clipen edits the film with the Claude Code, Codex or Antigravity you already use.<br />
Leave notes on the timeline as you watch, and the AI follows them. Speech recognition and video processing run on your computer (an Apple silicon Mac or 64-bit Windows); AI editing uses your selected Claude Code, Codex or Antigravity service.

**English** · [繁體中文](README.zh-TW.md)

[![npm](https://img.shields.io/npm/v/@clipen/clipen-cli?color=e9b44c&label=npm)](https://www.npmjs.com/package/@clipen/clipen-cli) [![License: MIT](https://img.shields.io/badge/license-MIT-e9b44c)](LICENSE) ![macOS Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-1f2026) ![Windows x64](https://img.shields.io/badge/Windows-x64-1f2026) ![Claude Code, Codex or Antigravity](https://img.shields.io/badge/AI-Claude%20Code%20%7C%20Codex%20%7C%20Antigravity-1f2026)

<br />

<img src=".github/assets/workbench.jpg" alt="The Clipen workbench: the film, review notes and a multi-track timeline" />

</div>

## Get started

```bash
npx @clipen/clipen-cli          # install (type npx.cmd on Windows)
# Open a new terminal window after installation
cd the-folder-for-your-projects
clipen claude                   # or clipen codex / clipen antigravity
```

On Windows, type `npx.cmd` instead of `npx` in PowerShell: its default settings refuse to run `npx.ps1`, and `npx.cmd` needs no change to them. Then, as on a Mac, open a new terminal and type `clipen claude`.

The terminal is Terminal on a Mac, or PowerShell or Windows Terminal on Windows. After installation, open a new terminal window before running `clipen`, and keep it running. In the browser, confirm your AI provider is connected, then create a project, point it at your footage folder, pick a template and press Start.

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
- **Made a mistake**: <kbd>⌘Z</kbd> undoes and <kbd>⇧⌘Z</kbd> redoes (<kbd>Ctrl+Z</kbd> and <kbd>Ctrl+Y</kbd> on Windows); version history lets you review and restore earlier saved results

Thirteen Chinese and Japanese typefaces are included, and every graphic the AI makes shares one look; review the details you changed by hand after each AI revision.

### 🔒 Local processing and AI services

- Speech recognition and video processing run locally. AI editing can provide your brief, review notes, footage-related text (including transcript excerpts), and image snapshots to the selected AI tool. This content may be sent to its service under that provider’s data policies
- The AI is called only after you confirm on screen, using Claude Code's, Codex's or Antigravity's own sign-in and plan
- To tell you about new versions, Clipen reads the latest version number on npm and the public release notes on clipen.app. Nothing about your projects, footage or account is sent
- Clipen records source and license information for selected music. Check the track’s terms for your intended use before publishing
- Export an MP4, review the result, and confirm you have permission to publish the footage and music

## Requirements

- A Mac with Apple silicon (M series), or 64-bit (x64) Windows. Intel Macs and Windows on ARM aren't supported yet
- [Node.js](https://nodejs.org) 20.12 or later; on a Mac it must run natively as `arm64`
- [Claude Code](https://claude.com/claude-code), the [Codex CLI](https://github.com/openai/codex) or the [Antigravity CLI (`agy`)](https://antigravity.google), signed in. Codex on Windows needs Windows 11 24H2 or later
- On Windows, an NVIDIA graphics card (GTX 16 / RTX 20 series or newer, 6 GB of graphics memory or more, driver 580 or later) runs speech recognition much faster. Without one, the processor does it

Once the prerequisites above are ready, run this in an interactive terminal and follow the confirmation prompts:

```sh
npx @clipen/clipen-cli          # Mac
npx.cmd @clipen/clipen-cli      # Windows PowerShell
```

- **Clipen's files in one folder**: `~/Library/Application Support/Clipen` on a Mac, `%LOCALAPPDATA%\Clipen` on Windows. It holds the runtime, the speech model, and ffmpeg, downloaded only when your computer has none. The Chromium that draws the graphics lives in Playwright's shared folder (`~/Library/Caches/ms-playwright` on a Mac, `%LOCALAPPDATA%\ms-playwright` on Windows) and isn't downloaded again if it's already there
- **First download**: the installer shows its estimate before downloading; it usually takes 5–15 minutes, depending on your connection
  - Mac: about 3.0 GB at most (speech recognition about 2.77 GB, runtime about 80 MB, Chromium about 90 MB, plus about 57 MB for ffmpeg when it's missing). Keep at least 4 GB free
  - Windows with an NVIDIA graphics card: about 8.2 GB at most (the speech model and the PyTorch the card uses, about 7.9 GB, plus about 120 MB for ffmpeg when it's missing). Keep about 10 GB free
  - Windows without one: about 2.5 GB at most (a smaller speech model for the processor, about 2.2 GB). Keep at least 4 GB free
  - The first cutout and the first caption timing check each download the model they need
- **Leaves your other software alone**: it installs, upgrades or changes none of the tools you already have, and never needs sudo or administrator rights
- **Command setup**: on a Mac it adds a managed PATH block to `~/.zshrc` (or `~/.bash_profile` for bash on macOS); on Windows it adds `%LOCALAPPDATA%\Clipen\bin` to your user PATH. Open a new terminal window and type `clipen`
- **One line to remove**: `clipen uninstall` deletes all of the above from Clipen's folder, and the PATH setting; your projects, footage and exports are kept. The shared ms-playwright folder stays, since other programs may use it

| Command | What it does |
| --- | --- |
| `clipen` | Lists every command |
| `clipen claude` / `clipen codex` / `clipen antigravity` | Opens the workbench for the current folder |
| `clipen claude --detach` (or `codex`, `antigravity`) | Runs Clipen in the background, so it keeps going after the terminal closes; prints a `CLIPEN_READY` line with the address for an AI to read |
| `clipen stop` | Closes any running Clipen, including one in the background |
| `npx @clipen/clipen-cli install --yes` | Installs without asking, for an AI setting Clipen up for you (`npx.cmd` on Windows) |
| `clipen update` | Updates to the latest version; your projects are kept |
| `clipen uninstall` | Removes Clipen's program, models and command; keeps projects, footage and exports |
| `clipen language en` / `zh-TW` / `auto` | Sets Clipen's language (terminal, web and what the AI writes); `auto` follows the system. The web page can switch it too, top right |
| `clipen speech gpu` / `cpu` / `auto` | Windows only: runs speech recognition on the graphics card or the processor, or picks for itself with `auto`; the next start sets it up again. With no choice, shows the current setting |

Projects live in a `.clipen` folder inside the folder you open; your footage stays where it is.

## Before your first cut

- **Footage**: video in MP4, MOV, M4V, MKV, WebM, AVI, MTS/M2TS, MXF, BRAW or R3D; audio and still images in the same folder can be used too
- **AI usage**: every production run and revision uses your Claude Code, Codex or Antigravity plan. How much depends on the length of your footage and how many revisions you ask for; Clipen itself charges nothing
- **Keep the terminal open**: closing the workbench's terminal stops the workbench and any AI run in progress. Saved versions stay in the project. To close the terminal, start Clipen with `--detach`

## Troubleshooting

- **AI not connected**: sign in with the AI tool itself in a terminal first, then run `clipen claude` / `clipen codex` / `clipen antigravity` again
- **Port 4200 is in use**: Clipen picks a free port by itself; open the address printed in the terminal
- **The command `clipen` isn't found**: open a new terminal window after installation so the PATH change takes effect
- **PowerShell says running scripts is disabled**: type `npx.cmd` instead of `npx`; there's no need to change PowerShell's execution policy
- **Speech recognition is slow on Windows**: without an NVIDIA card, or when the card doesn't pass its check, the processor does it; the confirm screen at install says why
- **Running from source**: building the web interface needs Node.js 20.19+ or 22.12+

## Feedback

[Issues and ideas](https://github.com/IMGMANISME/clipen/issues) are welcome. Please don't attach private footage, credentials or full local paths.

## License

MIT © [GMAN](https://github.com/IMGMANISME)

The bundled fonts are under the SIL Open Font License; see [`src/clipen/rendering/fonts`](src/clipen/rendering/fonts).
