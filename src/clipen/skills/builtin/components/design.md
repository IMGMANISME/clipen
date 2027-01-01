# 網頁做的字幕和字圖

網頁現在只用在兩個地方：**字幕**（set_caption_design，見最後的「字幕的頁面」），和**以前的片裡用網頁做的字圖**，用 update_custom_component 改它。
網頁看不到底下在播的毛片，所以新的片名、地名、重點字、地圖和資訊卡都用畫筆，見 components/letters.md。舊片上的那一個要整個重新設計時，也用畫筆畫新的，再把舊的拿掉。

**網頁裡的毛片是停住的圖。** 跨過剪接點用定格來接，人會停在半空、兩顆疊成半透明、去背的邊會露出來；工具會退回。
要動到影片本身（一顆鏡頭變成下一顆、讓拍到的東西動起來、把畫面拆開重組）用 write_painting，見 components/paint.md。推拉搖移用 move_shot，快慢用 set_shot_speed，整顆調色用 set_color_grade。

## 頁面與時間

- 頁面就是整個畫面（window.clipen.width × height，16:9 是 1920×1080、9:16 是 1080×1920），沒畫的地方透明。
- 時間由 Clipen 控制：CSS 動畫與 Web Animations 逐格播放；自己畫時定義 `window.clipenFrame = (frame, seconds) => {...}`（可以是 async）。requestAnimationFrame、計時器和真實時鐘不會前進。第 0 格是出現的第一格，另有 fps 與 durationFrames。
- 一個畫面效果是一次出現，最多 20 秒，可以跨過剪接點，要在片尾前結束。
- 沒有網路：圖用 inline SVG、data: URL 或下面的定格。每格 10 秒內畫完，2 MB 以內。
- `transform-style: preserve-3d` 的元素不要設 opacity 或 filter，會被壓平；淡出設在外層。
- 大的 SVG 遮罩用 `maskUnits="userSpaceOnUse"`；挖洞用 `mask-composite: exclude`。
- 逐格位置差太大會像跳過去：給多一點格數、加緩動，或沿移動方向加模糊。

## 跟底下的影片怎麼混（blend）

- `normal` 蓋在上面。
- `paint` 換成你的顏色，留住底下的紋理、顆粒和影子的邊。整塊都在暗處時，自己選暗一點的顏色。
- `multiply` 只會變暗：墨水、影子、壓暗一角。`screen` 只會變亮：光、霧、反光。
- `overlay`、`soft_light` 染色，保留明暗。
- `blur` 你畫的地方影片變糊，越不透明越糊：讓焦點移動，或讓背景退開。

整頁一個純色或漸層，加上 blend，就能讓一顆鏡頭的光、顏色或清晰度隨時間改變。
頁面裡的 `mix-blend-mode`、`backdrop-filter` 只對頁面自己的內容有用，碰不到影片。

## 貼在畫面上（holds）

鏡頭會動，字就要跟著那個地方動。你在一格裡標出那個地方，Clipen 在電腦上逐格算出它去了哪裡。

holds 每一項：`key`、`item_id`、`offset_frames`（標記的那一格，選清楚、沒被擋住的）、`on` 和 `points`（畫面比例 0–1）。

| on | 標什麼 | 用在 |
|---|---|---|
| surface | 平面上圍一圈的點 | 牆、地、桌面、招牌、窗 |
| line | 看得見的邊上兩點 | 地平線、屋頂線、欄杆 |
| point | 一個有細節的點 | 塔尖、把手 |
| thing | 框住它的兩個角 | 整個一起動的東西：車、杯子、人 |
| scene | 不用點 | 只是要跟著整個場景走 |

surface 可以再加：
- `face`：一張平的紙放在那個面上，看起來的四個角（從紙的左上角開始順時針）。
- `behind: true`：站在或經過那個面前面的東西會擋住你畫的。

頁面裡用三個屬性：
- `data-clipen-on="key"`：這一層照標記那一格的整個畫面來畫，之後跟著那個地方走。
- `data-clipen-face="key"`：這個元素當成正面看的平紙來排版（自己訂寬高），Clipen 把它放進四個角，透視自動對。
- `data-clipen-behind="key"`：包在最外層，前面的東西會擋住裡面的內容。key 可以是 behind 的 hold，也可以是跟拍的去背（follow_frames）。

```html
<!-- holds: [{"key":"spot","item_id":"#3","offset_frames":12,"on":"surface","points":[…],"face":[…],"behind":true}]，blend: "paint" -->
<div data-clipen-behind="spot">
  <div data-clipen-face="spot" style="width:1500px;height:420px">
    <div data-clipen-text="words" data-clipen-label="文字">…</div>
  </div>
</div>
```

- 面標得準，透視就準：找本來是長方形的東西（磚縫、窗框、桌邊、地磚）對四個角。紙的寬高比照那塊地方真實的比例，字才不會被壓扁。
- 標有紋理的地方。全白的牆、天空、水面沒有東西可以跟，改標旁邊跟它一起動的邊或物件。
- 先定好這顆的速度、移動和構圖再標；之後改過，validate_sequence 會說 component_hold_moved，再給一次 holds 就好。
- 回傳的格線圖會畫出它在每個時間點去了哪裡，格線有黏在那個面上才算對。跟丟時會說是哪一格，照著換一格標或縮短。
- 自己寫程式時讀 window.clipen.hold[key]（first、count、matrices）。

## 拿畫面本身當材料（stills）

- `stills` 取片中某顆鏡頭的一格（item_id、offset_frames），用 `https://clipen.local/stills/<key>.jpg` 讀，跟片中看到的一模一樣。
- 從影片換成定格（或換回去）要看不出來：定格取效果開始的那一格，滿版不留邊，從那一格之後才開始變；換回去時停在同一格的同一個位置與大小。
- 加 `cutout` 的 box，框裡的東西會去背成 `<key>.png`，留在原來的位置。人、食物、車、建築都可以。第一次用前先 prepare_local_cutout。
  - 框住整個東西（含伸出去的手、碗、車輪），選它最完整的那一格。
  - 帶到背景雜塊：在檢查圖上讀出座標放進 exclude；少了一塊：放進 include（各最多 8 點）。修不乾淨就換一格，不要留殘缺的邊。
- 東西或鏡頭在動時加 `follow_frames`，逐格去背（每格約一秒，選真的需要的長度）：
  - `<img data-clipen-follow="key">` 每格顯示它當時的樣子；放在字後面的元素裡，字就在它後面。
  - `data-clipen-pin="key"` 讓元素跟著它走，`data-clipen-anchor` 選對準哪裡（center、top、bottom-left…），另有 `--follow-x/y/w/h`。
  - 自己寫程式時讀 window.clipen.follow[key]：第 frame 格對應第 `n = frame - first` 張（0 ≤ n < count），跟丟的格 bboxes[n] 是 null。bbox 是看得見的外框，被擋住或出畫面時會變，要貼住一個固定的地方用 holds。
  - 只能在同一顆鏡頭裡，鏡頭固定、東西不動時一格就夠。
- 遮罩的邊用那個東西真的輪廓，不要用直線或圓去湊；不要切過正在動作的手和臉。

## 字型

- 內附：中文手寫 Clipen Chenyu、楷書 Clipen Iansui；日文 Yusei Magic、Yomogi、Zen Kurenaido、Hachi Maru Pop、Dela Gothic One、RocknRoll One、Zen Maru Gothic；英文 Bebas Neue、Anton、Caveat、Playfair Display。其他 Google Fonts 開源字型用 get_font 取得。
- 日文字型缺很多繁體常用字（你、說、嗎、吧）。缺一個字，整句就會換成別的字型；繁體標題選字齊的，先確認。
- 粗細不夠時加一圈同色、約 0.03em 的 `-webkit-text-stroke`；太粗筆畫會糊在一起。
- 要讀的字邊緣保持清楚，不套 blur。
- 會變的數字加 `font-variant-numeric: tabular-nums`。

## 可以改的地方

- 每一段看得到的字都放在 `data-clipen-text="鍵名"` 的元素裡，加 `data-clipen-label` 寫使用者看得懂的名字，元素內只放純文字。要逐字拆開時，DOMContentLoaded 之後依目前的文字拆。
- 主要顏色寫成 `:root` 的 `--clipen-名稱`，再加 `--clipen-label-名稱: "牆上的字色"`。
- 同一種用途的字用 set_component_look 共用字型與顏色，頁面用 `var(--look-font-鍵名)`、`var(--look-鍵名)`。同一種用途，版型、大小、位置和進出場也一樣：第一個做好、跟其他種類擺在一起看過以後，用 repeat_custom_component 把它用到別的地方，只給字（words，用 data-clipen-text 的鍵名）、鏡頭和時間；貼著畫面的再給那一顆的 holds。所以第一個就要標好鍵名，字數多一點少一點時版面也要站得住。改設計時 update_custom_component 加 everywhere，用過的地方一起改，各自的字留著。
- category 填它是哪一種，給使用者看的名稱也照這個分（轉場、文字、圖像、特效）：跨過剪接點的字或圖是 transition，主角是字的是 text，畫出來的圖是 picture，改變實拍本身的是 effect。

## 字幕的頁面

set_caption_design 寫一個字幕網頁，放一個 `data-clipen-caption` 元素，Clipen 把每句放進去，重點字包成 `<em>`；`<html>` 的 data-delivery 是 dialogue、punchline 或 quiet。
- 直接顯示放進去的字，不藏、不換、不放自己的對照表。
- 要在最亮、最亂的畫面上都讀得到。字幕負責被讀懂，樣子跟這支片的其他字是同一家。
- 預設只畫進場、退場（entry_frames、exit_frames）和中間一張；要全程動才設 throughout（輸出較慢）。
- 一支片可以有幾套：apply_to_existing: false 不動既有字幕，replace_subtitles 每句用 design_id 指定。
- 9:16 的上下約 10% 常被平台介面蓋住。

## 看結果

- 新增或更新會回傳兩張圖：停住的樣子，和從頭到尾的多格對照。照這幾題看，不對就改：
  - 中間每一格都站得住嗎？沿著真實東西走的邊，有沒有一直貼在它的輪廓上？
  - 該待在某個東西或某個地方的，鏡頭動的時候有沒有滑開？
  - 有沒有殘影、重複的東西、黑邊或空白、去背破掉的邊、突然跳成整個畫面？
  - 字有沒有擋到臉和手？該在人或東西後面的，真的在後面嗎？
  - 它是這個畫面裡的東西（角度、光、顆粒、前面有什麼），還是像貼紙貼在上面？
  - 用正常速度播，字讀得完嗎？字的邊緣清楚嗎？
- 動作對拍時，讓動作最高點那一格落在拍上，不是動作開始那一格。
- 用 update_custom_component 修，remove_program_component 刪。
- list_program_components 的 designed_freely 為 false 的是舊版模板做的，不會出現在影片裡，刪掉就好。
