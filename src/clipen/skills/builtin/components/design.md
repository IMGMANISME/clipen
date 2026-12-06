# 怎麼畫元件

元件是你用 add_custom_component 寫成的網頁，疊在影片上播放；Clipen 沒有內建模板。
它可以是任何形式：字卡、標籤、滿版文字、跨過剪接點的轉場、跟著畫面的特效、遮罩、畫面分割、跳動的數字……
要做哪些元件、長什麼樣子，依選用的樣板、剪輯 Skill 與使用者的要求；本文件只說明怎麼畫、怎麼檢查。

## 頁面與時間

- 頁面就是整個畫面（window.clipen.width × height，16:9 是 1920×1080、9:16 是 1080×1920）。只畫元件本身，其餘透明。尺寸用 vw／vh 或依 window.clipen 計算。
- 時間由 Clipen 控制：CSS 動畫與 Web Animations 會逐格精準播放；用程式畫時定義 `window.clipenFrame = (frame, seconds) => {...}`。requestAnimationFrame、計時器與真實時鐘不會前進。第 0 格是元件出現的第一格，window.clipen 也提供 fps 與 durationFrames。
- 緩動用 CSS 的 cubic-bezier 或 Web Animations 的 easing 設定；同一個頁面可以有多段動畫，用 animation-delay 錯開。
- 一個元件就是一次出現，最多 20 秒，好讓使用者能在時間軸上單獨移動、修改或刪除。元件可以跨過剪接點，但要在影片結束前結束。
- 沒有網路：圖片與圖形內嵌（data: URL、inline SVG），或使用下面的定格畫面。
- 技術檢查：能載入、不出錯、每格 10 秒內畫完、確實畫出東西、2 MB 以內。

## 用到畫面本身

- **定格畫面**：add_custom_component 的 stills 可以取片中任何鏡頭的一格（item_id、offset_frames），頁面用 `https://clipen.local/stills/<key>.jpg` 讀取，放在 `<img>` 或 CSS 的 `url()`。
- **透出影片**：頁面透明的地方會露出正在播的影片，所以可以用遮罩、挖洞或局部覆蓋，讓影片從元件裡透出來。
- **立體擺放**：CSS 3D（perspective 加 rotateX／rotateY）可以讓元件照畫面裡某個平面的角度擺。
- **材質**：SVG 濾鏡（例如 feTurbulence、feDisplacementMap）與 CSS 漸層可以畫出紋理、不規則邊緣與光影。
- **配合剪輯工具**：set_clip_effect 的 video.punch_in（推近）、video.speed_ramp（變速）套用整個片段；要只在某一刻生效，先用 split_clip 切開。

## 字幕的頁面

- set_caption_design 寫一個字幕網頁：放一個 data-clipen-caption 元素，Clipen 會把每句字幕放進去，重點字包成 `<em>`；`<html>` 的 data-delivery 是 dialogue、punchline 或 quiet，可以為三種語氣設計不同樣子。
- 預設只畫開頭 entry_frames、結尾 exit_frames（各 0–60 格）和中間一張靜止畫面；需要全程動時設 throughout: true（輸出較慢）。
- 一支片可以有好幾套字幕設計：apply_to_existing: false 不改既有字幕，replace_subtitles 每句可用 design_id 指定。換設計會套用到用它的所有字幕。

## 字型

- 字型用名稱即可：Clipen 內附字型（中文手寫 Clipen Chenyu、楷書筆意 Clipen Iansui；日文 Yusei Magic、Yomogi、Zen Kurenaido、Hachi Maru Pop、Dela Gothic One、RocknRoll One、Zen Maru Gothic；英文 Bebas Neue、Anton、Caveat、Playfair Display），或先用 get_font 取得任何 Google Fonts 開源字型。確認字型有你要顯示的每個字，繁體中文要選有繁體字的字型。
- Clipen 內附與 get_font 取得的字型在 Mac 和 Windows 都能重現；只在 Mac 才有的系統字型（例如蘋方）換到別台電腦可能會不同。

## 外觀與可編輯的地方

- set_component_look 存一組字型與顏色，頁面用 `var(--look-font-鍵名)` 與 `var(--look-鍵名)` 使用，之後用 look_id 套用；改外觀時，用到它的元件會一起重畫。
- 標出使用者可以改的地方：主要文字放在 `data-clipen-text="鍵名"` 的元素裡（可加 `data-clipen-label`），元素內只放純文字；主要顏色寫成 `:root` 上的 `--clipen-名稱` 變數再用 `var()` 套用。要逐字拆開做動畫時，在 DOMContentLoaded 之後依元素目前的文字拆。每個元件都要標。
- 共用的是字型、顏色與動態的變數，不是外形：每個元件仍是自足的頁面。

## 看結果與修改

- 新增或更新元件時，工具會回傳兩張圖：停在畫面上的樣子，以及從進場到退場的多格對照。
- 擺之前可以用 sample_source、inspect_cut 或 inspect_preview 看這一鏡（見 references/footage.md）。
- 用 update_custom_component 修改，remove_program_component 刪除，list_program_components 看片中已有的元件、外觀與可用字型。
- 碰撞提醒與 design_notes 是輔助，不能代替你看圖的判斷。
- 平台事實：9:16 的上下約 10% 常被平台介面蓋住，底部通常是字幕的位置。

## 舊作品的元件

較早的作品可能有已停用內建模板做的元件（list_program_components 的 designed_freely 為 false）。它們不會出現在影片裡，也不能修改；用 remove_program_component 刪掉，需要時再設計新的。
