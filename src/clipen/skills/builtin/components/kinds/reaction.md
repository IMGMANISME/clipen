# 反應與強調

**用途**：放大真實的反應、笑點、驚訝或關鍵動作，給畫面一個「打下去」的瞬間。

## 做法
- 只用在素材裡真的有的反應；不捏造人物心聲。
- 一兩個字或一個符號（例如「！？」），大而有力；靠近做出反應的人，但不擋臉。
- 與畫面一起動：同一格搭配 split_clip＋punch_in 的放大、一兩格閃白或色塊、輕微抖動（2–4 格、幅度小）。
- 時長 0.8–1.5 秒：快速彈入（4–6 格，帶回彈）、停住、快速退場。
- 形式隨風格：貼紙感、漫畫爆炸框、手寫塗鴉線、乾淨的大字；同一支片固定一兩種。
- 次數依類型與節奏：綜藝感的短影音可以多，安靜的風格很少用。

## 常見錯誤
- 每句話都加反應字。
- 反應字寫的是觀眾已經看到的事（「好吃」配正在吃的畫面），而不是反差或吐槽。
- 擋住真正的表情。

## 範例

示範寫法與質感，不是模板：字、顏色、位置與動態都依這支片的設計系統和這一鏡改，照抄就會每支片長得一樣。
反應字：放大落下、回彈到位、抖一下，背後的放射線同時噴出。

```html
<style>
:root { --clipen-word: #ffe08a; --clipen-edge: #2b0f3f; --clipen-burst: #ff4d8d; }
.hit { position: absolute; left: 50%; top: 30%; transform: translate(-50%, -50%) rotate(-6deg); text-align: center;
  animation: out .18s ease-in calc(var(--clipen-duration) - .18s) both; }
/* The word lands big, overshoots and settles, shaking for a beat; lines burst out from behind it. */
.word { font: 900 24vw/1 "Noto Sans TC", sans-serif; color: var(--clipen-word); white-space: nowrap;
  -webkit-text-stroke: .05em var(--clipen-edge); paint-order: stroke fill; text-shadow: .05em .06em 0 var(--clipen-edge);
  animation: land .3s cubic-bezier(.34, 1.56, .64, 1) both, shake .24s steps(6) .3s both; }
svg { position: absolute; left: 50%; top: 50%; width: 120vw; height: 120vw; transform: translate(-50%, -50%); z-index: -1; overflow: visible; }
svg line { stroke: var(--clipen-burst); stroke-width: 1.4vw; stroke-linecap: round; stroke-dasharray: 30 200; stroke-dashoffset: 30;
  opacity: 0; animation: burst .35s cubic-bezier(.2, .8, .2, 1) .08s both; }
@keyframes land { from { transform: scale(2.4); opacity: 0; } to { transform: none; opacity: 1; } }
@keyframes shake { 0%, 100% { translate: 0 0; } 20% { translate: -1.2vw .6vw; } 40% { translate: 1vw -.8vw; } 60% { translate: -.6vw .4vw; } 80% { translate: .4vw -.2vw; } }
@keyframes burst { 0% { opacity: 1; stroke-dashoffset: 30; } 100% { opacity: 0; stroke-dashoffset: -170; } }
@keyframes out { to { opacity: 0; transform: translate(-50%, -50%) rotate(-6deg) scale(.85); } }
</style>
<div class="hit"><svg viewBox="-100 -100 200 200"></svg><div class="word" data-clipen-text="word" data-clipen-label="反應字">好燙！</div></div>
<script>
// Twelve rays around the word, drawn once so their count and angle stay in one place.
document.addEventListener('DOMContentLoaded', () => {
  document.querySelector('.hit svg').innerHTML = Array.from({ length: 12 }, (_, i) => {
    const a = i / 12 * Math.PI * 2;
    return `<line x1="${Math.cos(a) * 30}" y1="${Math.sin(a) * 30}" x2="${Math.cos(a) * 100}" y2="${Math.sin(a) * 100}"/>`;
  }).join('');
});
</script>
```
