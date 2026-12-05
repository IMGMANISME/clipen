# 片頭與章節

**用途**：片頭建立這支片的識別與主題；章節告訴觀眾「現在換到哪裡、要做什麼」。

## 片頭
- 疊在開場最好的鏡頭上，不另開一段黑底片頭；前 5 秒內出現並退場。
- 一個主標加最多一行副標。主標是整支片最大的字，佔住畫面：16:9 主標寬度約畫面寬的 40–60%，9:16 約畫面寬的 70–90%，不是角落的小標。
- 形式要有份量：逐字或逐詞錯開進場、遮罩揭開、字從畫面空間裡長出來、跟著第一個重拍一起落下。
- 依構圖擺放：放在主體旁的空白處，不擋臉；主體在中間時，字可以分在兩側或壓在上方。
- 時長 2–4 秒（含進退場）；退場可以在剪點上被下一鏡帶走。

## 章節
- 只在故事真正轉向時用（換場景、換任務、換主題），短片通常 0–3 個。
- 比片頭小、比資訊卡大；同一支片的章節長得一樣，只換文字。
- 可以和轉場合併：章節名在滿版轉場中出現，揭開下一鏡時退場。
- 編號、時間、地點這類小字和主名稱要有明顯的大小差。

## 常見錯誤
- 片頭做成置中的三層卡片（英文小字／中文大標／副標）。
- 每個地點都做一個章節。
- 章節停太久，蓋過下一段的開頭內容。

## 範例

示範寫法與質感，不是模板：字、顏色、位置與動態都依這支片的設計系統和這一鏡改，照抄就會每支片長得一樣。
海報式主標：漸層填色、深色描邊與投影，每行從自己的遮罩裡升起，接著畫出一條線、淡入副標，最後在結束前退場。

```html
<style>
:root { --clipen-top: #ffe08a; --clipen-bottom: #ff4d8d; --clipen-edge: #2b0f3f; --clipen-accent: #6ff3ff; }
.title { position: absolute; left: 7vw; top: 12vh; font-family: "Anton", var(--look-font-title, sans-serif);
  text-transform: uppercase; line-height: .86;
  animation: out .25s cubic-bezier(.5, 0, .75, 0) calc(var(--clipen-duration) - .25s) both; }
/* Each line is a mask: the word rises out of its own box. */
.line { display: block; overflow: hidden; padding: 0 .06em .08em 0; }
.line span { display: block; font-size: 22vw; letter-spacing: -.01em;
  background: linear-gradient(180deg, var(--clipen-top) 20%, var(--clipen-bottom) 80%);
  -webkit-background-clip: text; background-clip: text; color: transparent;
  filter: drop-shadow(.035em .045em 0 var(--clipen-edge)) drop-shadow(0 .03em .12em rgba(0, 0, 0, .45));
  transform: translateY(120%) skewY(6deg); animation: rise .55s cubic-bezier(.2, .8, .2, 1) both; }
.line:nth-child(2) span { animation-delay: .1s; }
.rule { height: 1.1vw; width: 46vw; margin-top: 2.2vh; background: var(--clipen-accent);
  transform: scaleX(0); transform-origin: left; animation: draw .4s cubic-bezier(.2, .8, .2, 1) .3s both; }
.sub { margin-top: 1.6vh; font: 6.5vw "Clipen Chenyu", cursive; color: #fff; text-transform: none;
  text-shadow: 0 .1em .4em rgba(0, 0, 0, .6); opacity: 0; animation: fade .35s ease-out .45s both; }
@keyframes rise { to { transform: none; } }
@keyframes draw { to { transform: none; } }
@keyframes fade { from { opacity: 0; transform: translateY(1.2vh); } to { opacity: 1; transform: none; } }
@keyframes out { to { opacity: 0; transform: translateY(-3vh); } }
</style>
<div class="title">
  <div class="line"><span data-clipen-text="line1" data-clipen-label="主標第一行">Tokyo</span></div>
  <div class="line"><span data-clipen-text="line2" data-clipen-label="主標第二行">Getaway</span></div>
  <div class="rule"></div>
  <div class="sub" data-clipen-text="sub" data-clipen-label="副標">GMAN &amp; Cindy</div>
</div>
```
