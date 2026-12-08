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

## 跟畫面縫在一起

元件跟畫面的關係可以拆成下面幾個面向，每一項都是可以控制的東西；用不用、用哪幾項，依 Skill 與使用者的要求。
規劃元件時，材料不只有文字與自己畫的圖形，還有畫面本身：片中的任何一格，以及那一格裡的任何一個物件（人、建築、招牌、食物、交通工具）。

- **材料**：元件的材料可以是畫面本身。add_custom_component 的 stills 取片中某個鏡頭的一格（item_id、offset_frames），頁面用 `https://clipen.local/stills/<key>.jpg` 讀取，放在 `<img>` 或 CSS 的 `url()`。這一格就是片中看到的樣子（已套用裁切、推近、變速、調色與馬賽克），滿版放在同一刻時跟底下的影片重合；之後讓它移動、翻轉、縮放、裁切或破開，看起來就是畫面本身在動。畫面裡的形狀與顏色也可以借來用（圓形的物件變成圓形遮幅、場景的主色變成元件的顏色）。
- **取出物件**：stills 加上 cutout 的 box（畫面比例的 x0, y0, x1, y1），Clipen 會把框裡的任何物件去背，成為跟畫面一樣大的透明圖 `https://clipen.local/stills/<key>.png`，物件留在原本的位置。**去背不只用來取人**——食物（漢堡、拉麵碗、飲料杯）、交通工具（電車、汽車、船）、建築地標（高塔、球體、招牌）、商品小物都一樣可以取，而且硬體物件的輪廓往往更俐落；一支片有多處去背時，盡量混搭物件與人物，不要每次都只去背人。第一次用前要先用 prepare_local_cutout 準備本機模型。
  - 取出的物件跟其他圖層一樣可以安排，例如：在原位放大或彈出（食物、產品、地標、人物）、在剪接點把前一鏡的物件留到下一鏡、放進另一個畫面裡、讓文字或圖形藏在建築／車輛／食物／人後面（物件疊在最上層）。
  - 只取一格時，之後的影片會繼續動，物件不會跟著（固定機位的靜止地標、招牌或桌上食物用單格去背即可，速度快且完全不閃）。主體或鏡頭在動時，cutout 加上 follow_frames，Clipen 會從那一格起逐格跟著物件取出（每格約一秒），不用自己寫逐格程式：
    - `<img data-clipen-follow="key">`：每一格顯示物件在那一格的樣子。滿版放在文字後面（頁面裡較後面的元素），文字就在物件後面。
    - `data-clipen-pin="key"`：任何元素每一格移到物件上，位置由 `data-clipen-anchor`（center、top、bottom、left、right，或 top-left 這類組合）決定，已平滑不抖；元素的左上角對到那一點，要置中用 transform。同時提供 `--follow-x/y/w/h`（像素），可以讓大小跟著物件。
    - 物件不在的格兩者都會隱藏。其他用法可以讀 window.clipen.follow[key]（first、count、bboxes）。物件離開畫面或被擋住時，工具回報 lost_frames。
  - 物件在哪一格最完整、最清楚，就取那一格；只拍到一部分的物件，取出來常看不出是什麼。
  - **框住整個物件（人物含伸出的手臂與背包、食物含碗或包裝紙、車子含車頂與輪胎）**。工具回報模型的分數、物件實際的範圍（bbox）與分成幾塊，並附上帶 0.2 座標網格的去背檢查圖：
    - 多帶了背景雜塊（門、陰影、路面、牆邊）時，**不要把 box 縮窄把物件切斷**；從去背檢查圖的座標網格讀出雜塊的 `[x, y]` 填進 `cutout.exclude`（最多 8 點）重取。
    - 少了某個部位（例如手臂、背包，或複合形狀如漢堡麵包＋包裝紙、車身＋車頂只取到一半）時，從網格讀出缺少部位的 `[x, y]` 填進 `cutout.include`（最多 8 點）重取。
    - 真的修不乾淨再換一格，不要留殘缺或帶大片背景的貼紙。
- **位置與角度**：元件可以放在畫面裡的某個平面上（牆、招牌、路面、窗、桌面），用 CSS 3D（perspective 加 rotateX／rotateY）照那個平面的透視擺；平面的位置與傾斜可以從 inspect_cut 或 sample_source 的畫面量。
- **運動**：鏡頭或主體在動時，元件可以照同方向、同速度移動；依 inspect_cut 不同時間點的位置寫關鍵格，或用跟著物件取出時回報的每格位置（bboxes）。
- **層次**：頁面透明的地方會露出正在播的影片，遮罩、挖洞或局部覆蓋可以讓影片從元件裡透出來。要讓元件看起來在某個東西後面，可以把那個東西取出來（見「取出物件」）疊在元件上面；它在那段時間會移動時，用 follow_frames 逐格取出，或沿著畫面裡不會動的邊界（窗框、建築邊緣、地平線）遮。
- **光與質感**：亮度、色溫、陰影方向、顆粒與模糊接近那一鏡時，元件比較不像浮在畫面上。SVG 濾鏡（例如 feTurbulence、feDisplacementMap）、CSS 漸層與 filter 可以畫出紋理、不規則邊緣與光影。
- **時間**：元件可以對齊剪接點、動作發生的那一格或音樂的拍點；跨過剪接點的元件可以接起前後兩鏡。
- **配合剪輯工具**：set_clip_effect 的 video.punch_in（推近）、video.speed_ramp（變速）套用整個片段；要只在某一刻生效，先用 split_clip 切開。

### 換手看不出來

用定格接上影片，或從定格回到影片時：
- offset_frames 取元件開始蓋住影片的那一格，定格滿版放（`object-fit: cover`、不留邊），從那一格之後才開始變化。
- 要回到影片時，定格最後要回到跟那一格影片相同的位置與大小。
- 新增或更新後，看回傳的多格對照裡換手前後那幾格有沒有跳動或色差。

### 動作的連續

- 動畫是逐格畫的：每格移動的距離越大，看起來越像跳過去。大範圍的移動可以給較多格數，或加上緩動、沿移動方向的動態模糊。
- 多格對照看得到每一格的位置，可以用來檢查移動是不是連續。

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
