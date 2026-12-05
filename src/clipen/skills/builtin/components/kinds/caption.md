# 字幕的樣子

**用途**：字幕是全片出現最多的文字，設計好它，整支片的質感就上來一半。內容、斷句與時間的規則在 references/captions.md。

## 做法
- 建立字幕前先用 set_caption_design 寫一個字幕網頁：放一個 data-clipen-caption 元素，Clipen 會把每句字幕放進去，重點字包成 `<em>`；`<html>` 的 data-delivery 會是 dialogue、punchline 或 quiet，三種語氣設計不同的樣子。
- 字型要長時間閱讀不累：粗細中等以上；描邊、陰影或半透明底擇一做到在任何畫面上都清楚。
- 重點字（`<em>`）用設計系統的強調色或放大一點，不要每句都有重點字。
- 位置：16:9 在畫面下方約 78–85%；9:16 在畫面中下方的安全區，避開平台介面。
- 動態：預設只畫開頭 entry_frames、結尾 exit_frames（各 0–60 格）和中間一張靜止畫面，輸出快；需要全程動時設 throughout: true（較慢）。dialogue 用短而輕的進場（4–6 格），punchline 可以彈一下。
- 一支片可以有好幾套字幕設計：apply_to_existing: false 不改既有字幕，replace_subtitles 每句可用 design_id 指定。換設計會套用到片中所有字幕，換完要輸出預覽看實際效果。

## 常見錯誤
- 預設的白字黑框，沒有配合這支片的風格。
- 字幕和資訊卡、文字動態搶同一個位置。
- 每個字都彈跳，看久了累。
