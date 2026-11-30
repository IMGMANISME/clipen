# 字幕

## 字幕的樣子由你設計

沒有內建字幕樣式。建立字幕前，先用 set_caption_design 寫一個字幕網頁：
- 放一個 data-clipen-caption 元素，Clipen 會把每句字幕放進去，重點字包成 `<em>`；
  `<html>` 的 data-delivery 會是 dialogue、punchline 或 quiet，三種語氣自己設計差別。
- 字型自由選（任何字型名稱，或用 get_font 取得開源字型）；長時間閱讀要清楚、不累眼。
- 動態：預設只畫開頭 entry_frames、結尾 exit_frames（各 0–60 格）和中間一張靜止畫面，輸出快；需要字幕全程動時設 throughout: true（輸出較慢）。
- 一支片可以有好幾套字幕設計：apply_to_existing: false 不改既有字幕，replace_subtitles 每句可用 design_id 指定設計。
- 設計配合這支片的風格與使用者需求；換設計會套用到片中所有字幕，換完要輸出預覽看實際效果。

## 內容與時間

保留原話，使用繁體中文呈現。普通對話不逐字彈跳；真正的重點才強調，情緒來自素材。
字幕要跟得上實際語音：ASR 句段、字數比例估時、forced alignment 是不同證據。
不把長 ASR 視窗平均切給每個字；沒有可靠字詞時間的分頁／摘錄只能當待修草稿。
不可只保留一小句已對齊字幕，刪掉其他字幕後宣稱全片完成。
字幕完整性會逐句檢查保留的原音；摘錄字幕也不能讓仍在播放的其他口語變成沒有字幕。
快剪段落切在半句話時，依 references/editing.md 的「快剪段落的原音」處理：擴成完整句子，或明確靜音交給配樂。
不可藉刪掉所有對話逃避同步修復。先補對齊或保留待修區間，草稿可以預覽，但別宣稱字幕完成。
transcribe_source_range 按需取得來源口語，預設嘗試本機字詞對齊。若缺環境，用 prepare_local_speech
準備 transcription／alignment，再讀工作結果；align_source_speech 可重用既有轉寫文字補對齊。
若上下文或使用者回饋支持辨識錯字，用 revise_source_speech 提出更正與依據並重新對齊；
保留原始 ASR 和模型更正標記，不因更正成功就聲稱已核對真實發言。
底部留給口語字幕；資訊標註移到側邊或上方。不要用標籤覆蓋表情、餐點細節或同時顯示的字幕。
