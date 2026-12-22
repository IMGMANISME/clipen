# 交付前的檢查

- 渲染確切的版本，看實際結果，針對具體問題修改。局部的剪輯工具會保留沒受影響的後製；它們回報失效的依賴要檢查。
- 需要的內容與技術檢查都完成、看過最終確切的渲染之後才 finish_edit。validate_sequence 回報待修的項目與涵蓋範圍。
- 量測不是聆聽，靜止畫面也不是連續觀看。
- review_cut 記錄的是 AI 的判斷，不是使用者接受。留額度給渲染、檢查與 finish_edit。

## 第一版：照量測修三件事

新影片的最後一回合不逐鏡重看整支片：每位設計師已經檢查過自己的效果。
render_preview 輸出一次、inspect_mix 之後，validate_sequence 的 film_checks 會照核心 Skill 的標準量這支片，fix_first 依影響大小排好要先修的幾件。
依序修 fix_first，最多三件，只看那幾段（inspect_preview 的 offsets_seconds 或 inspect_cut），修不了的寫進 not_done。
invisible 是清理，不算在三件裡，每一個都要處理，也不用問使用者：

- **duration（太長或太短）**：整段刪掉最弱的段落（remove_item），不要每段平均修短。
- **muted_speech（有人講話卻被靜音）**：那段鏡頭的原音有完整的人話，卻設成 mute。講的內容和畫面相符就用 set_source_audio 打開原音、補字幕，配樂在那段壓低；是背景歌、聽不清楚，或使用者要只放配樂，就維持靜音：用 read_story_plan 讀出計畫，原樣加上 deviations 的 muted_speech 和理由，再用 record_story_plan 存回。整支片仍有人話被靜音時，Clipen 會在成品旁告訴使用者。
- **uncaptioned_speech（有人講話卻沒字幕）**：那段的原音有話但沒有對應字幕。先用 list_transcripts（需要時加 include_drafts）看那段有沒有字幕草稿；沒有就用 register_source_range 標出那段素材、transcribe_source_range 轉寫（本機語音還沒準備好時先 prepare_local_speech），用 read_evidence_job 等結果，再用 replace_subtitles 補上。片子還沒有字幕設計時，先用 set_caption_design 做一個。原音是歌詞或聽不清楚的背景人聲時，把那段原音改成 mute 或剪短，不要編台詞。
- **caption_repeat（同一句字幕重複出現）**：每句字幕要對應它自己那段話。訊息列出的地方，改成各自那段話的字幕；翻譯的字幕用 replace_subtitles 的 translation，一句一列。
- **caption_swapped（字幕顯示的不是給它的字）**：字幕設計把 Clipen 放進去的字藏起來或換掉了。用 set_caption_design 改成直接顯示 data-clipen-caption 的字；要翻譯就用 replace_subtitles 的 translation 重建字幕。
- **opening（開頭沒有設計）**：在前 3 秒放片名或地點，配這支片最強的畫面之一。
- **ending（沒有收尾畫面，或結尾暗下去）**：在最後 3 秒放片尾字、回扣片頭或定格；結尾很暗時，換一個亮一點的收尾鏡頭，或拿掉淡出。
- **gap（太久沒有設計過的視覺時刻）**：在那一段加一個適合它的畫面效果，或推近、變速、內建轉場；照 components/guide.md 挑做法。
  訊息點名「幾乎看不見」的畫面效果時，先修它：讓它真的看得見（字放大、加對比、停久一點，光或反光換成有形狀的東西），做不到就刪掉換一個；不要在旁邊再疊一個同樣淡的。
- **invisible（看不見的畫面效果）**：修一次到正常速度看得見（放大、加對比、停久一點，光或反光換成有形狀的東西）；再量還是看不見，就用 remove_program_component 刪掉，不要留著、也不要寫成 needs_you。
- **black（黑畫面）**：找出是空隙、轉場還是素材造成的，補上或刪掉。
- **long_shot（鏡頭停太久）**：剪短，或在停留的地方加推近、文字或特效。
- **loudness（整支片太小聲）**：輸出時 Clipen 已經自動拉高過，還是不夠代表原音或配樂本身太小聲；用 inspect_mix 看哪一軌太小，把那一軌的 gain_db 拉高。

read_effect_plan 裡沒做出來的效果也算一件。改過片子就再輸出一次、inspect_mix、validate_sequence，然後 finish_edit。
計畫的 deviations 寫過理由的項目不會列進 fix_first。

## 修改：只看改到的地方

使用者看過的版本裡沒改到的鏡頭和文字，已經算看過；validate_sequence 只會列出改過的部分要看。
- 動手前，用使用者看過的那支預覽，每個要改的地方用一次 inspect_preview（offsets_seconds 最多 8 格）看清楚，不要先重新輸出。
- 做畫面效果時，用 add_custom_component／update_custom_component 回傳的畫面（疊在實拍上的一格和從出現到結束的連續格）判斷、修正，不用為了看效果輸出整支片。
- 全部改好後才輸出整支片一次，每處用一次 inspect_preview 看改過的那幾段，加上 inspect_mix 和 validate_sequence，然後 finish_edit。
- 一次修改最多輸出整支片兩次：第二次只留給在輸出裡看到的真正問題（穿幫、擋到主體、還是看不見）。次數用完後片子就停在最後輸出的版本，Clipen 不再接受修改：交片，把沒做好的寫進 not_done。不要為了微調再輸出，尤其不要把剛做得看得見的效果再調淡。
