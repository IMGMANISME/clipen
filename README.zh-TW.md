<div align="center">

<img src=".github/assets/logo.svg" width="72" alt="Clipen" />

# Clipen

**讓 AI 幫你剪，讓你決定怎麼剪。**

選一個剪輯樣板、交出自己的素材，Clipen 用你已經在用的 Claude Code、Codex 或 Antigravity 剪出影片；<br />
看片時在時間線上留下注記，AI 就照著改。語音辨識與影片處理在你的電腦上執行（Apple 晶片的 Mac 或 64 位元 Windows）；AI 剪輯使用你選擇的 Claude Code、Codex 或 Antigravity 服務。

[English](README.md) · **繁體中文**

[![npm](https://img.shields.io/npm/v/@clipen/clipen-cli?color=e9b44c&label=npm)](https://www.npmjs.com/package/@clipen/clipen-cli) [![License: MIT](https://img.shields.io/badge/license-MIT-e9b44c)](LICENSE) ![macOS Apple silicon](https://img.shields.io/badge/macOS-Apple%20silicon-1f2026) ![Windows x64](https://img.shields.io/badge/Windows-x64-1f2026) ![Claude Code, Codex or Antigravity](https://img.shields.io/badge/AI-Claude%20Code%20%7C%20Codex%20%7C%20Antigravity-1f2026)

<br />

<img src=".github/assets/workbench.zh-TW.jpg" alt="Clipen 工作台：預覽畫面、審片注記與多軌時間線" />

</div>

## 開始使用

```bash
npx @clipen/clipen-cli          # 安裝（Windows 輸入 npx.cmd）
# 安裝完成後開一個新的終端機視窗
cd 要存放作品的資料夾
clipen claude                   # 或 clipen codex / clipen antigravity
```

Windows 請在 PowerShell 輸入 `npx.cmd` 取代 `npx`：PowerShell 的預設設定不允許執行 `npx.ps1`，用 `npx.cmd` 不必改任何設定。之後和 Mac 一樣，開一個新的終端機輸入 `clipen claude`。

終端機是 Mac 的「終端機」（Terminal），或 Windows 的 PowerShell、Windows Terminal。安裝完成後先開一個新的終端機視窗，再啟動工作台，並保持它執行。瀏覽器開啟後確認 AI 已連接，再建立作品、指定毛片資料夾、選一個樣板，按「開始製作」。

## 功能

### 🎬 剪輯樣板

樣板決定故事怎麼說、節奏、字幕與畫面設計；你寫下的需求永遠優先。內建十一種：旅遊實景特效、旅遊 vlog、美食探店、日常 vlog、產品評測、活動紀錄、短影音精華、產品開箱、旅遊精華、產品 demo 與人物與體驗旅遊節目。

<img src=".github/assets/templates.jpg" alt="Clipen 內建的剪輯樣板" />

### 📝 審片注記

邊看邊在時間點留注記：要修改、拿掉、這樣可以、加強爆點、地點補充、聲音。注記可以指向整個鏡頭，也可以指向某個字幕或元件，送出後 AI 會逐筆處理並回覆。

尚未解決的注記會保留到下一輪。接受修改前，請確認 AI 的回覆與實際成果。

### ✏️ 自己動手改

不想等 AI 的小地方，可以直接改，畫面即時跟著變：

- **字幕**：改字、標出要強調的字、換語氣
- **元件**：字卡、地點標示等直接拖曳、拉長、疊到另一軌，或改上面的字
- **改錯了**：<kbd>⌘Z</kbd> 回上一步、<kbd>⇧⌘Z</kbd> 重做（Windows 是 <kbd>Ctrl+Z</kbd> 和 <kbd>Ctrl+Y</kbd>）；透過版本紀錄檢視與還原先前已儲存的成果

內附 13 套中日文字型，AI 做的每個元件都套用同一組外觀；每次 AI 修改後，請確認先前手動調整的細節。

### 🔒 本機處理與 AI 服務

- 語音辨識與影片處理在本機執行。AI 剪輯可能將需求、審片注記、素材相關文字（包含逐字稿片段）與畫面快照交給所選 AI 工具；這些內容可能傳送至該服務，適用其資料政策
- 只有你在畫面上確認後才呼叫 AI，用的是 Claude Code、Codex 或 Antigravity 自己的登入與額度
- 為了提醒新版本，Clipen 會讀取 npm 上的最新版本號，以及 clipen.app 公開的版本說明；不會送出你的作品、素材或帳號資料
- Clipen 記錄所選配樂的來源與授權資訊；發佈前仍應確認該曲目的條款適用於你的用途
- 匯出 MP4，檢查成果，並確認有權發佈所使用的素材與音樂

## 安裝需求

- Apple 晶片（M 系列）的 Mac，或 64 位元（x64）的 Windows；Intel Mac 和 ARM 版 Windows 暫不支援
- [Node.js](https://nodejs.org) 20.12 以上；Mac 上要以原生 `arm64` 執行
- 已登入的 [Claude Code](https://claude.com/claude-code)、[Codex CLI](https://github.com/openai/codex) 或 [Antigravity CLI (`agy`)](https://antigravity.google)；在 Windows 上用 Codex 需要 Windows 11 24H2 以上
- Windows 有 NVIDIA 顯示卡（GTX 16／RTX 20 系列或更新、顯示記憶體 6 GB 以上、驅動程式 580 以上）時，語音辨識會用顯示卡，快很多；沒有的話改用處理器，也能使用

備妥上述必要環境後，在互動式終端機執行下列指令，並依提示確認安裝：

```sh
npx @clipen/clipen-cli          # Mac
npx.cmd @clipen/clipen-cli      # Windows 的 PowerShell
```

- **Clipen 的檔案放在一個資料夾**：Mac 是 `~/Library/Application Support/Clipen`，Windows 是 `%LOCALAPPDATA%\Clipen`，包括執行環境、語音辨識模型，以及電腦上沒有 ffmpeg 時才下載的 ffmpeg。繪製畫面用的 Chromium 放在 Playwright 共用的資料夾（Mac 是 `~/Library/Caches/ms-playwright`，Windows 是 `%LOCALAPPDATA%\ms-playwright`），已經有就不再下載
- **第一次下載量**：安裝前會先顯示估算總量，依網路速度大約 5–15 分鐘
  - Mac：最多約 3.0 GB（語音辨識約 2.77 GB、執行環境約 80 MB、Chromium 約 90 MB，沒有 ffmpeg 時另加約 57 MB），至少要有 4 GB 可用空間
  - Windows 有 NVIDIA 顯示卡：最多約 8.2 GB（語音辨識模型和顯示卡用的 PyTorch 約 7.9 GB，沒有 ffmpeg 時另加約 120 MB），至少要有約 10 GB 可用空間
  - Windows 沒有 NVIDIA 顯示卡：最多約 2.5 GB（處理器用的較小語音辨識模型約 2.2 GB），至少要有 4 GB 可用空間
  - 之後第一次用到去背、或檢查字幕時間時，會再各下載一次所需的模型
- **不動你電腦上的其他程式**：不安裝、不升級、不修改你已經有的任何工具，也不需要 sudo 或系統管理員權限
- **指令路徑設定**：Mac 在 `~/.zshrc`（macOS bash 則為 `~/.bash_profile`）加入管理的 PATH 區塊；Windows 把 `%LOCALAPPDATA%\Clipen\bin` 加進你的使用者 PATH。開一個新的終端機視窗後就能直接輸入 `clipen`
- **一行移除**：`clipen uninstall` 會刪掉 Clipen 資料夾裡的這些東西和 PATH 設定；作品、毛片與匯出檔會保留。共用的 ms-playwright 資料夾別的程式也可能在用，所以不會刪

| 指令 | 做什麼 |
| --- | --- |
| `clipen` | 列出所有指令 |
| `clipen claude`／`clipen codex`／`clipen antigravity` | 在目前資料夾啟動工作台 |
| `clipen claude --detach`（或 `codex`、`antigravity`） | 在背景執行 Clipen，關掉終端機也照跑；會印一行 `CLIPEN_READY` 網址給 AI 讀 |
| `clipen stop` | 關閉正在執行的 Clipen，包括在背景的 |
| `npx @clipen/clipen-cli install --yes` | 不逐項詢問直接安裝，給幫你安裝的 AI 用（Windows 用 `npx.cmd`） |
| `clipen update` | 更新到最新版，作品資料保留 |
| `clipen uninstall` | 移除 Clipen 的程式、模型與指令，保留作品、毛片與匯出檔 |
| `clipen language en`／`zh-TW`／`auto` | 指定 Clipen 的語言（終端機、網頁與 AI 寫的字），`auto` 跟著系統；網頁右上角也能切換 |
| `clipen speech gpu`／`cpu`／`auto` | 只在 Windows：語音辨識用顯示卡或處理器，`auto` 自動判斷，下次啟動時照新設定重新安裝；不加選項會顯示目前的設定 |

作品存在資料夾裡的 `.clipen` 子目錄，毛片留在原本的位置。

## 第一次剪片前

- **素材格式**：影片支援 MP4、MOV、M4V、MKV、WebM、AVI、MTS／M2TS、MXF、BRAW 與 R3D；同一資料夾裡的音訊與圖片也能使用
- **AI 用量**：每次製作與修改都使用你的 Claude Code、Codex 或 Antigravity 額度，用量隨素材長度與修改次數而定；Clipen 本身不另外收費
- **保持終端機開著**：關掉工作台所在的終端機，工作台與進行中的 AI 製作都會停止；已儲存的版本會保留在作品裡。想關掉終端機，就用 `--detach` 在背景啟動

## 常見問題

- **AI 未連接**：先在終端機用該 AI 工具本身完成登入，再重新執行 `clipen claude`／`clipen codex`／`clipen antigravity`
- **4200 連接埠被占用**：Clipen 會自動改用可用的連接埠，開啟終端機顯示的網址即可
- **找不到 `clipen` 指令**：安裝後請開新的終端機視窗，讓 PATH 設定生效
- **PowerShell 說「已停用指令碼執行」**：輸入 `npx.cmd` 而不是 `npx`，不必改 PowerShell 的執行原則
- **Windows 上語音辨識很慢**：沒有 NVIDIA 顯示卡、或顯示卡沒通過檢查時會用處理器；安裝時的確認畫面會寫出原因
- **從原始碼執行**：建立操作介面需要 Node.js 20.19 或 22.12 以上

## 回饋

歡迎留下[問題或建議](https://github.com/IMGMANISME/clipen/issues)，請勿附上私人素材、帳號憑證或本機完整路徑。

## 授權

MIT © [GMAN](https://github.com/IMGMANISME)

內附字型採用 SIL Open Font License，見 [`src/clipen/rendering/fonts`](src/clipen/rendering/fonts)。
