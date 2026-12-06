# 資訊卡與標籤

**用途**：補上觀眾看不出、又需要知道的資訊：地點、名稱、身分、價格、規格、時間、步驟。

## 地點卡與名牌
- 新地點與第一次出現的人物，可以用地點卡與名牌交代：觀眾沒去過、不認識他們。
- 地點卡可以是這支片概念裡的一樣東西（地點卡、招牌、路牌、站名牌、地圖釘），大字地名加一行小字。
- 可以在這一站的第一個鏡頭出現，很快到位，停到看得完，不打斷節奏。
- 名稱要有依據；不確定時用看得出的較大範圍，不猜店名。

## 可以怎麼做
- 先問：觀眾不知道這個會看不懂嗎？
- 在資訊被提到或第一次看到時出現，停留到看得完（約一秒四到五個字）。
- 主資訊大而粗，次資訊小一號、顏色淡一階。
- 可以靠近它說明的對象：人名在人旁邊、價格在物品旁邊，必要時加一條引線。
- 形式隨風格：底色塊、細線框、只有文字加陰影、手寫便條……
- 數字可以從 0 跳到目標值。

## 常見的問題
- 描述畫面已經看得到的事（「晚餐時間」「夜景」）。
- 每個鏡頭都貼一張。
- 擋住它要說明的那個東西。
- 沒有來源的名稱、價格、評分。

## 範例（可以參考的寫法）

示範寫法與質感，不是模板：字、顏色、位置與動態都依這支片的設計系統和這一鏡改，照抄就會每支片長得一樣。
指向主體的標註：依 inspect_cut 看到的位置設定 --x、--y，圓圈和引線自己畫出來，名稱從遮罩升起，標籤保持在安全區內。

```html
<style>
/* --x and --y put the ring on the subject, read from inspect_cut (0-1 across and down the frame). */
:root { --x: .5; --y: .62; --clipen-line: #ffffff; --clipen-tag: #ff4d8d; --clipen-ink: #ffffff; }
svg, .tag { position: absolute; animation: out .2s ease-in calc(var(--clipen-duration) - .2s) both; }
svg { inset: 0; width: 100%; height: 100%; }
.ring, .lead { fill: none; stroke: var(--clipen-line); stroke-linecap: round; filter: drop-shadow(0 0 .4vw rgba(0, 0, 0, .5)); }
.ring { stroke-width: .9vw; animation: draw .45s cubic-bezier(.2, .8, .2, 1) both; }
.lead { stroke-width: .7vw; animation: draw .3s cubic-bezier(.2, .8, .2, 1) .35s both; }
.tag { white-space: nowrap; transform: translateY(-100%); }
.mask { display: block; overflow: hidden; }
.tag b { display: block; padding: .2em .5em; background: var(--clipen-tag); color: var(--clipen-ink);
  font: 900 7vw/1.15 "Noto Sans TC", sans-serif; transform: translateY(105%); animation: rise .3s cubic-bezier(.2, .8, .2, 1) .55s both; }
.tag small { display: block; margin-top: .35em; color: #fff; font: 700 4.2vw/1.2 "Noto Sans TC", sans-serif;
  text-shadow: 0 .2vw .8vw rgba(0, 0, 0, .8); opacity: 0; animation: fade .3s ease-out .7s both; }
@keyframes draw { from { stroke-dashoffset: var(--len); } to { stroke-dashoffset: 0; } }
@keyframes rise { to { transform: none; } }
@keyframes fade { to { opacity: 1; } }
@keyframes out { to { opacity: 0; } }
</style>
<svg><circle class="ring"/><polyline class="lead"/></svg>
<div class="tag"><span class="mask"><b data-clipen-text="name" data-clipen-label="名稱">鬼おろし牛タン</b></span><small data-clipen-text="note" data-clipen-label="補充">本日限定 ¥1,580</small></div>
<script>
// Place the ring on the subject, then a leader up to the tag; each stroke draws itself over its own length.
document.addEventListener('DOMContentLoaded', () => {
  const css = getComputedStyle(document.documentElement), w = window.clipen.width, h = window.clipen.height;
  const x = css.getPropertyValue('--x') * w, y = css.getPropertyValue('--y') * h, r = w * .14;
  const ring = document.querySelector('.ring'), lead = document.querySelector('.lead'), tag = document.querySelector('.tag');
  ring.setAttribute('cx', x); ring.setAttribute('cy', y); ring.setAttribute('r', r);
  const top = y - r - h * .08, side = x < w / 2 ? 1 : -1;
  lead.setAttribute('points', `${x},${y - r} ${x + side * w * .06},${top}`);
  // The tag hangs off the leader's end, kept inside the 6% side margins.
  const end = x + side * w * .06, width = tag.offsetWidth;
  tag.style.top = top + 'px';
  tag.style.left = Math.min(Math.max(side > 0 ? end - w * .02 : end - width + w * .02, w * .06), w * .94 - width) + 'px';
  [ring, lead].forEach((el) => { const len = el.getTotalLength(); el.style.strokeDasharray = len; el.style.setProperty('--len', len); el.style.strokeDashoffset = len; });
});
</script>
```
