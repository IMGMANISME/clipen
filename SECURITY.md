# Security Policy

## Supported versions

Clipen is released on npm as `@clipen/clipen-cli`. Security fixes go into the latest release only.

| Version | Supported |
| --- | --- |
| Latest 1.0.x | :white_check_mark: |
| Older releases | :x: Run `clipen update` |

## Reporting a vulnerability

Please do not open a public issue for security problems.

- Preferred: [report it privately on GitHub](https://github.com/IMGMANISME/clipen/security/advisories/new).
- Or email wayne20020620@gmail.com with the subject `[Clipen security]`.

Include the Clipen version (`clipen --help` prints it), your macOS version, the steps to reproduce, and what an attacker could do. Use synthetic footage and text; never send private videos, transcripts, tokens, or full AI conversations.

You can expect an acknowledgement within 7 days and an update at least every 14 days until the report is resolved. If the report is accepted, the fix ships in a new npm release and the advisory credits you unless you ask not to be named. If it is declined, you will get the reason.

## Scope

Clipen runs a workbench server on your Mac and hands editing work to Claude Code or Codex. Reports about these areas are especially welcome:

- The local workbench server: session handling, CSRF protection, and anything that lets another website or local user reach it.
- File access: reading or writing outside the chosen footage folder and the Clipen data directory.
- Content passed to the AI: anything that sends more of your footage, transcripts, or files to the AI tool than the editing task needs.
- Installation and updates through `npx @clipen/clipen-cli` and `clipen update`.

Out of scope: vulnerabilities in Claude Code, Codex, Node.js, FFmpeg, or macOS themselves (please report those upstream), and attacks that require someone who already controls your user account.

---

# 安全政策

只有最新版會收到安全性修正，舊版請執行 `clipen update`。

發現漏洞請不要開公開 issue。請透過 [GitHub 私下回報](https://github.com/IMGMANISME/clipen/security/advisories/new)，或寄信到 wayne20020620@gmail.com（主旨註明 `[Clipen security]`）。請附上 Clipen 版本、macOS 版本、重現步驟與可能造成的影響，並使用合成素材，不要附上私人影片、逐字稿、Token 或完整 AI 對話。

我會在 7 天內回覆收到，之後至少每 14 天更新一次進度。確認後會在新版 npm 發布修正，並在公告中致謝（不想具名可以告訴我）；若判斷不屬於漏洞，也會說明原因。
