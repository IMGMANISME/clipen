# 轉場

**用途**：在剪接點上把兩鏡接起來，帶出時間、地點或情緒的變化。set_transition 只有黑場、白場；其他轉場可以用跨過剪接點的滿版畫面效果設計。

## 可以怎麼做
- 可以用在真正的變化處（換場景、換段落、音樂段落轉換）；同段落內的剪接通常用硬切。
- 畫面效果可以從剪接點前幾格開始，在剪接點蓋滿畫面，剪接點後幾格揭開下一鏡（整體約 8–16 格）。
- 方向可以跟運鏡：前一鏡往左搖，轉場就往左擦；可以對準音樂重拍或段落交界。
- 形式：色塊擦過、形狀放大蓋滿、大字填滿畫面再縮走、條紋分割、遮罩圓形放大……
- 一支片的轉場用一兩種形式比較一致；可以把章節名放進轉場裡。

## 常見的問題
- 每個剪接點都加轉場。
- 轉場太長，拖慢節奏。
- 方向和運鏡相反，看起來卡住。
- 正常速度看起來就是硬切：沿實物輪廓的揭開，兩鏡顏色亮度接近或揭得太快時，觀眾只看到換了鏡頭。可以讓揭開的邊上有東西可看（字、光邊、跟著走的物件），或放慢到看得出方向；做不到時，換一種看得出來的形式。

## 範例（可以參考的寫法）

示範寫法與質感，不是模板：字、顏色、位置與動態都依這支片的設計系統和這一鏡改，照抄就會每支片長得一樣。
一整塊斜切色塊帶兩側色邊，在剪接點（中間）蓋滿畫面，0.5 秒內通過；畫面效果放在剪接點前後各 8 格。

```html
<style>
:root { --clipen-lead: #ff4d8d; --clipen-trail: #ffb347; --clipen-fill: #2b0f3f; }
/* One angled slab, wide enough to cover the frame at the cut (the middle), with a colour edge on each side.
   It crosses in .5s, so it is gone before the last frame of a 16-frame transition. */
.slab { position: absolute; top: -20vh; bottom: -20vh; left: -50vw; width: 200vw; display: flex;
  transform: translateX(-260vw) skewX(-18deg); animation: cross .5s cubic-bezier(.7, 0, .3, 1) both; }
.slab i { display: block; height: 100%; }
.trail { width: 10vw; background: var(--clipen-trail); }
.fill { flex: 1; background: var(--clipen-fill) repeating-linear-gradient(90deg, rgba(255, 255, 255, .08) 0 .6vw, transparent .6vw 2.4vw); }
.lead { width: 16vw; background: var(--clipen-lead); }
@keyframes cross { to { transform: translateX(260vw) skewX(-18deg); } }
</style>
<div class="slab"><i class="trail"></i><i class="fill"></i><i class="lead"></i></div>
```
