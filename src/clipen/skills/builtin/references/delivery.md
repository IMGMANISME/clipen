# 交付前的檢查

- 渲染確切的版本，看實際結果，針對具體問題修改。局部的剪輯工具會保留沒受影響的後製；它們回報失效的依賴要檢查。
- 需要的內容與技術檢查都完成、看過最終確切的渲染之後才 finish_edit。validate_sequence 回報待修的項目與涵蓋範圍。
- 量測不是聆聽，靜止畫面也不是連續觀看。
- review_cut 記錄的是 AI 的判斷，不是使用者接受。留額度給渲染、檢查與 finish_edit。

## 第一版：照量測修三件事

新影片的最後一回合不逐鏡重看整支片：每位設計師已經檢查過自己的效果。
render_preview 輸出一次、inspect_mix 之後，validate_sequence 的 film_checks 會照核心 Skill 的標準量這支片，fix_first 依影響大小排好要先修的幾件。
依序修 fix_first，最多三件，只看那幾段（inspect_preview 的 offsets_seconds 或 inspect_cut），修不了的寫進 not_done：

- **duration（太長或太短）**：整段刪掉最弱的段落（remove_item），不要每段平均修短。
- **opening（開頭沒有設計）**：在前 3 秒放片名或地點，配這支片最強的畫面之一。
- **ending（沒有收尾畫面，或結尾暗下去）**：在最後 3 秒放片尾字、回扣片頭或定格；結尾很暗時，換一個亮一點的收尾鏡頭，或拿掉淡出。
- **gap（太久沒有設計過的視覺時刻）**：在那一段加一個適合它的畫面效果，或推近、變速、內建轉場；照 components/guide.md 挑做法。
  訊息點名「幾乎看不見」的畫面效果時，先修它：讓它真的看得見（字放大、加對比、停久一點，光或反光換成有形狀的東西），做不到就刪掉換一個；不要在旁邊再疊一個同樣淡的。
- **invisible（看不見的畫面效果）**：修到正常速度看得見（放大、加對比、停久一點，光或反光換成有形狀的東西）；做不到就用 remove_program_component 刪掉。
- **black（黑畫面）**：找出是空隙、轉場還是素材造成的，補上或刪掉。
- **long_shot（鏡頭停太久）**：剪短，或在停留的地方加推近、文字或特效。

read_effect_plan 裡沒做出來的效果也算一件。改過片子就再輸出一次、inspect_mix、validate_sequence，然後 finish_edit。
計畫的 deviations 寫過理由的項目不會列進 fix_first。
