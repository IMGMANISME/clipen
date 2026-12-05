# 文字動態

**用途**：讓重點詞、口號、情緒跟著說話或音樂動起來，是短影音最主要的動態設計。

## 做法
- 一次一個詞或一小句（2–6 字）；字大、粗、位置靠近畫面重心但避開臉。
- **跟著說話**：重點詞在說出口的那一格出現，用字詞對齊時間（list_transcripts）；不必逐字都做。
- **跟著音樂**：用 inspect_audio 的 onsets／拍點安排出現、放大、換字；高潮段可以每拍換一個詞。
- 動態選一種主手法貫穿全片，再搭一兩種變化：逐字彈出、縮放衝擊（110%→100%）、遮罩滑出、打字、字距展開、上下堆疊替換。
- 逐字動畫：在 DOMContentLoaded 後把 data-clipen-text 元素的文字拆成 span，再錯開 2–3 格進場。
- 與拍點衝擊（split_clip＋punch_in）、閃白同一格出現，效果最強。

## 時長
- 每個詞 0.4–1.2 秒；一整句文字動態不超過 3 秒。
- 退場要快（3–6 格），或直接被下一個詞替換。

## 常見錯誤
- 把整句台詞做成文字動態（那是字幕的工作）。
- 每個詞都同樣大小、同樣動作。
- 文字動態和字幕同時出現在同一個位置。

## 範例

示範寫法與質感，不是模板：字、顏色、位置與動態都依這支片的設計系統和這一鏡改，照抄就會每支片長得一樣。
逐字彈出，重點字後面有一條色塊斜著擦進來；在 Clipen 填入文字之後才拆字，所以改字後動態不變。

```html
<style>
:root { --clipen-ink: #ffffff; --clipen-mark: #ff4d8d; --clipen-shadow: #1d0b2e; }
.say { position: absolute; left: 8vw; right: 8vw; top: 58vh; font: 900 11vw/1.15 "Noto Sans TC", var(--look-font-body, sans-serif);
  color: var(--clipen-ink); text-shadow: 0 .06em 0 var(--clipen-shadow), 0 .1em .3em rgba(0, 0, 0, .45);
  animation: out .2s cubic-bezier(.5, 0, .75, 0) calc(var(--clipen-duration) - .2s) both; }
/* Characters pop in one after another; the key word gets a bar that wipes in behind it. */
.say .c { display: inline-block; opacity: 0; transform: translateY(.35em) scale(.6);
  animation: pop .32s cubic-bezier(.34, 1.56, .64, 1) calc(var(--i) * .07s) both; }
.key { position: relative; display: inline-block; padding: 0 .08em; }
.key::before { content: ""; position: absolute; inset: .12em -.04em .06em; background: var(--clipen-mark); z-index: -1;
  transform: scaleX(0) skewX(-12deg); transform-origin: left; animation: bar .25s cubic-bezier(.2, .8, .2, 1) var(--bar, .3s) both; }
@keyframes pop { to { opacity: 1; transform: none; } }
@keyframes bar { to { transform: scaleX(1) skewX(-12deg); } }
@keyframes out { to { opacity: 0; transform: translateX(-4vw); } }
</style>
<div class="say"><span data-clipen-text="lead" data-clipen-label="前半句">這家燒肉</span><span class="key" data-clipen-text="key" data-clipen-label="重點字">排了兩小時</span></div>
<script>
// Split after Clipen fills in the words, so edited text animates the same way.
document.addEventListener('DOMContentLoaded', () => {
  let i = 0;
  document.querySelectorAll('.say [data-clipen-text]').forEach((el) => {
    if (el.classList.contains('key')) document.documentElement.style.setProperty('--bar', (i * .07) + 's');
    el.innerHTML = [...el.textContent].map((ch) => `<span class="c" style="--i:${i++}">${ch}</span>`).join('');
  });
});
</script>
```
