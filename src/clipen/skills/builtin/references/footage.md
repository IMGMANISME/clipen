# 怎麼讀素材與成片

你看到的都是取樣與量測，不是連續觀看或聆聽。說清楚已經取得與還缺少的證據。

## 素材

- list_source_media 列出素材；register_source_range 登記要用的來源區間，之後以 candidate_id 取用；一次最多登記 60 段，看完素材就把這支片要用的和備用的一起登記；某一段有問題時會單獨列出，其他的照樣存好。
- 巡覽的圖太小、看不清楚的地方，用 sample_source 看近一點：它回傳指定時間的畫面，一次可以同時取最多八個候選、共 32 格。每格附有量好的 scene：colors 是這格的主要顏色，calm_areas 是九宮格裡細節最少的三塊，各有位置（area）、細節多寡（detail：clear、some texture、busy）、亮暗（tone）與平均色。用量測讀顏色與空白處，比憑縮圖猜準確。
- watch_footage 把一段毛片連著排成一排（大約每四分之一秒一格，一次最多六段、每段最長 12 秒），並量出鏡頭怎麼動、什麼時候有東西在動，還有原音多大聲、哪一秒突然有聲音。聲音只量得到大小，是什麼聲音沒有人聽過，不要寫成聽過。可以給候選，也可以給片中的鏡頭；秒數從那段的開頭算，負的和超過結尾的是同一條的前面和後面。
- sample_source 量的是原始素材。直式片或重新取景的鏡頭在成片裡只露出其中一部分，要知道實際畫面，看有 render_id 的 inspect_cut 或 inspect_preview。

## 成片

- render_preview 輸出目前版本；inspect_preview 取成片指定時間的畫面，同樣附 scene。預覽過期（stale）時先重新輸出。
- inspect_cut 檢查鏡頭：
  - 有 render_id 時看成片。每個鏡頭的第一張圖是剪點前後各兩格組成的對照圖，中間的黃線是剪點；接著是鏡頭中段、結尾與疊在上面的文字。
  - 沒有 render_id 時看原始素材的開頭、中段與結尾，以及前一鏡的結尾。
- inspect_sequence 讀整條時間軸；get_edit_history 讀修改紀錄。
- inspect_pacing 把每顆鏡頭排成一張圖，也會把同一來源相接的片段合併計算：片段數與效果數不代表內容有變化。

## 聲音

- inspect_audio 量出曲子的 BPM、拍點（beats_seconds）、兩拍中間實際聽得到的半拍（offbeats_seconds）與音量變化。量到的 BPM 常只有曲子感覺速度的一半，這時半拍也是剪點；inspect_mix 量成片的峰值、餘裕與空白。
- inspect_audio 的 sections 是曲子裡音量穩定的段落（曲子的秒數，below_loud_db 0 是最大聲的段落）：安靜的前奏、慢慢推上去的地方、大聲的副歌各在哪裡。片子用歌的哪一段、片子的高點放在歌的哪裡，可以照這個安排；這首歌給人的感覺，依使用者的需求和歌本身判斷，量測只看得出大小聲。
- 量測不是聆聽。依量測做的判斷，交付時說明是依量測，請使用者確認聽感。

## 口語

- survey_source_media 與 search_source_dialogue 會列出背景轉好的口語草稿，可以直接用來選鏡，不用再辨識。
- 做字幕需要字詞時間時，剪接定了之後呼叫一次 recognise_speech：它把保留原音的鏡頭整句辨識並對齊，回傳 lines；某句標了 cut_off，代表鏡頭把那幾個字剪掉了，讓鏡頭留到句尾再上字幕。還有 stretches_left 時再呼叫一次接著做。
- 辨識過的範圍會沿用，不要為了同一句話換範圍重跑；transcribe_source_range 只留給 recognise_speech 讀不到的單一範圍。
- list_transcripts 列出已取得的句子；某段剪在句子中間時會標 partial_utterance，並給出完整句子的 complete_source_span，可以用 replace_clip_source 擴成完整句子。
- search_source_dialogue 找不到只代表已取證的部分沒有命中，不代表素材沒有說話。

## 字幕的時間證據

- ASR 句段、依字數比例估的時間、forced alignment 是不同等級的證據；沒有可靠字詞時間的字幕只能當待修草稿，不宣稱已對齊。
- 辨識有錯字且有依據時，用 revise_source_speech 提出更正並重新對齊；保留原始 ASR 與更正標記，更正成功不代表已核對真實發言。
- 缺本機語音環境時，用 prepare_local_speech 準備轉寫與對齊。
- 交付檢查會逐句比對保留的原音與字幕；刪掉字幕不能讓待修的對齊消失。
