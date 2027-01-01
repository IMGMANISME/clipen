<div align="center">

<img src=".github/assets/logo.svg" width="72" alt="Clipen" />

# Clipen

**讓 AI 幫你剪，讓你決定怎麼剪。**

把毛片交給它，說你想要什麼片。<br />
Clipen 就在你的電腦上，用你原本的 Claude Code、Codex 或 Antigravity 剪出來。

**[官網 clipen.app](https://clipen.app)**

[English](README.md) · **繁體中文**

[![npm](https://img.shields.io/npm/v/@clipen/clipen-cli?color=e9b44c&label=npm)](https://www.npmjs.com/package/@clipen/clipen-cli) [![授權：MIT](https://img.shields.io/badge/license-MIT-e9b44c)](LICENSE) ![Apple 晶片的 Mac](https://img.shields.io/badge/Mac-Apple%20silicon-1f2026) ![64 位元 Windows](https://img.shields.io/badge/Windows-x64-1f2026)

<br />

<img src=".github/assets/workbench.zh-TW.jpg" alt="Clipen 的剪輯頁：海邊的影片、旁邊兩筆注記和下面的時間軸" />

</div>

## 可以做什麼

- **一句話就能開始。** 選好毛片，寫下想要的片子，AI 先剪出第一版。照片、音樂、旁白、Logo、GIF 和自己的字型，也都能放進片子。
- **想改哪裡，就記在哪裡。** 在時間軸上留注記，AI 照著改；小地方也能自己動手。
- **毛片留在你的電腦。** Clipen 不會改動原檔，也不上傳影片檔。你選的 AI 會看到截圖、逐字稿和你寫的內容。[隱私權說明](PRIVACY.md#隱私權說明)
- **免費，開放原始碼。** 剪片用的是你自己的 AI 額度。

<a name="安裝需求"></a>

## 安裝

```bash
npx @clipen/clipen-cli
```

裝好後開一個新的終端機視窗，輸入 `clipen claude`、`clipen codex` 或 `clipen antigravity`。

需要 M 系列的 Mac 或 64 位元 Windows、[Node.js](https://nodejs.org) 20.12 以上，還有上面任一個已經登入的 AI 工具。Windows 請把 `npx` 打成 `npx.cmd`。第一次大約下載 3 GB，有 NVIDIA 顯示卡的 Windows 約 8 GB。

不想用了，輸入 `clipen uninstall` 就能移除，作品、毛片和匯出的影片都會留著。

**教學和常見問題都在[官網](https://clipen.app)。**

## 回饋

遇到問題或有想法，歡迎[開 issue](https://github.com/IMGMANISME/clipen/issues)。想改程式，請看 [CONTRIBUTING.md](CONTRIBUTING.md)。

## 授權

[MIT](LICENSE) © [GMAN](https://github.com/IMGMANISME)。內附字型：[SIL Open Font License](src/clipen/rendering/fonts)。

Clipen 是獨立作品，與 Claude Code、Codex、Antigravity 的開發商沒有關係。
