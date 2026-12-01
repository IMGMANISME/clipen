<div align="center">

<img src=".github/assets/logo.svg" width="72" alt="Clipen" />

# Clipen

**讓 AI 幫你剪，讓你決定怎麼剪。**

選一個剪輯樣板、交出自己的素材，Clipen 用你已經在用的 Claude Code 或 Codex 剪出影片；<br />
看片時在時間線上留下注記，AI 就照著改。素材不上傳，全部在你的 Mac 上完成。

[English](README.md) · **繁體中文**

[![npm](https://img.shields.io/npm/v/@clipen/clipen-cli?color=e9b44c&label=npm)](https://www.npmjs.com/package/@clipen/clipen-cli) [![License: MIT](https://img.shields.io/badge/license-MIT-e9b44c)](LICENSE) ![macOS Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-1f2026) ![Claude Code or Codex](https://img.shields.io/badge/AI-Claude%20Code%20%7C%20Codex-1f2026)

<br />

<img src=".github/assets/workbench.zh-TW.jpg" alt="Clipen 工作台：預覽畫面、審片注記與多軌時間線" />

</div>

## 開始使用

```bash
npx @clipen/clipen-cli          # 安裝
cd 要存放作品的資料夾
clipen claude                   # 或 clipen codex
```

瀏覽器會打開工作台：建立作品、指定毛片資料夾、選一個樣板，按「開始製作」。

## 功能

### 🎬 剪輯樣板

樣板決定故事怎麼說、節奏、字幕與畫面設計；你寫下的需求永遠優先。內建九種：旅遊 vlog、美食探店、日常 vlog、產品評測、活動紀錄、短影音精華、產品開箱、旅遊精華與產品 demo。

<img src=".github/assets/templates.jpg" alt="Clipen 內建的九種剪輯樣板" />

也可以加入別人分享或自己做的樣板。樣板只有文字和參考圖，格式和 Agent Skills 相同，可以從 [`examples/skills`](examples/skills) 開始改。

### 📝 審片注記

邊看邊在時間點留注記：要修改、拿掉、這樣可以、加強爆點、地點補充、聲音。注記可以指向整個鏡頭，也可以指向某個字幕或元件，送出後 AI 會逐筆處理並回覆。

只有需要你決定、或 Clipen 確實做不到的事才會留下「未處理」，而且會帶到下一次修改。

### ✏️ 自己動手改

不想等 AI 的小地方，可以直接改，畫面即時跟著變：

- **字幕**：改字、標出要強調的字、換語氣
- **元件**：字卡、地點標示等直接拖曳、拉長、疊到另一軌，或改上面的字
- **改錯了**：<kbd>⌘Z</kbd> 回上一步、<kbd>⇧⌘Z</kbd> 重做；每次製作與修改都留下版本，可以回到任何一版

內附 13 套中日文字型，AI 做的每個元件都套用同一組外觀；你手動改過的地方，AI 下次修改會保留。

### 🔒 留在你的電腦上

- 語音辨識在本機執行，逐字稿與字幕不離開你的 Mac
- 只有你在畫面上確認後才呼叫 AI，用的是 Claude Code 或 Codex 自己的登入與額度
- 配樂從有授權的來源挑選，出處會自動標註
- 下載 MP4，直接發佈

## 安裝需求

- Apple 晶片（M 系列）的 Mac
- [Node.js](https://nodejs.org) 20.12 以上
- 已登入的 [Claude Code](https://claude.com/claude-code) 或 [Codex CLI](https://github.com/openai/codex)

安裝只要一行，過程中不需要另外安裝任何東西：

```sh
npx @clipen/clipen-cli
```

- **全部放在一個資料夾**：`~/Library/Application Support/Clipen`，包括執行環境、語音辨識模型（約 3 GB）、繪製畫面用的瀏覽器，以及 Mac 上沒有時才下載的 ffmpeg
- **不動你電腦上的其他程式**：不安裝、不升級、不修改你已經有的任何工具，也不需要 sudo
- **只改一行設定**：在 `~/.zshrc` 加一行 PATH，讓你能直接輸入 `clipen`
- **一行移除**：`clipen uninstall` 會刪掉上面這些，連同那一行設定；作品、毛片與匯出檔會保留

| 指令 | 做什麼 |
| --- | --- |
| `clipen` | 列出所有指令 |
| `clipen claude`／`clipen codex` | 在目前資料夾啟動工作台 |
| `clipen update` | 更新到最新版，作品資料保留 |
| `clipen uninstall` | 移除 Clipen 的程式、模型與指令，保留作品、毛片與匯出檔 |
| `clipen language en`／`zh-TW`／`auto` | 指定 Clipen 的語言（Terminal、網頁與 AI 寫的字），`auto` 跟著系統；網頁右上角也能切換 |

作品存在資料夾裡的 `.clipen` 子目錄，毛片留在原本的位置。

## 回饋

歡迎留下[問題或建議](https://github.com/IMGMANISME/clipen/issues)，請勿附上私人素材、帳號憑證或本機完整路徑。

## 授權

[MIT](LICENSE) © [GMAN](https://github.com/IMGMANISME)。內附字型採用 SIL Open Font License，見 [`src/clipen/rendering/fonts`](src/clipen/rendering/fonts)。
