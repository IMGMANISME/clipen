# 特效

**用途**：改變實拍畫面本身，不靠字：讓一個物件跳出來、讓場景多一層天氣或氣氛、讓一瞬間停住或分開，給這一刻一個看得見的變化。
（四類畫面效果怎麼分，見核心的 components/design.md；有字的是文字，跨剪點的是轉場。）

## 可以怎麼做
- **去背讓物件跳出**：取出這一鏡的主角物件（食物、電車、地標、人），在原位放大、描白邊、加影子，停一下再回去；也可以把它留到下一鏡。
- **定格**：在動作最好的那一格停住，畫面略微推近或變色，再接回播放；適合反應、拍點、章節的開始。
- **畫面分割與複製**：同一格切成兩三塊錯開、同一個物件複製成一排，跟著拍點出現。
- **天氣與氣氛**：雪、雨絲、花瓣、閃粉、光斑，依場景本來就有的東西挑，持續整段而不是一閃。
- **跟著物件走**：用 follow_frames 讓光環、軌跡或速度線貼著移動中的物件。
- 安靜的風格可以選慢的做法（慢慢飄的雪、緩緩推近的定格），但變化要大到正常速度看得出來。

## 常見的問題
- 只用光、反光、倒光撐起一個特效：手機上幾乎看不到，只能當點綴。
- 變化太小或太短：一小塊亮度變化、不到半秒的閃動，觀眾通常看不到。
- 去背邊緣殘缺或帶背景，跳出來反而穿幫。
- 跟這一刻無關的粒子或光斑，只是裝飾。

## 範例（可以參考的寫法）

示範寫法與質感，不是模板：物件、顏色、位置與動態都依這支片的設計系統和這一鏡改，照抄就會每支片長得一樣。
去背跳出：取出的物件在原位放大、描白邊、投影子，底下畫面同時變暗，停一下再回到原位。
add_custom_component 的 stills 取這一格並加 cutout（key 為 hero），頁面同時讀滿版定格與去背圖。

```html
<style>
:root { --clipen-edge: #fff8ec; --clipen-shadow: rgba(0, 0, 0, .45); }
.frame, .hero { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
/* The still covers the playing film exactly, then dims so the lifted object stands out. */
.frame { animation: dim 1.6s cubic-bezier(.2, .8, .2, 1) both; }
/* The cut-out object stays where it was in the shot and grows from its own centre, outlined and casting a shadow. */
.hero { transform-origin: var(--hero-x, 50%) var(--hero-y, 55%);
  filter: drop-shadow(0 0 .6vw var(--clipen-edge)) drop-shadow(0 0 .6vw var(--clipen-edge)) drop-shadow(2vw 3vw 2.4vw var(--clipen-shadow));
  animation: lift 1.6s cubic-bezier(.34, 1.4, .64, 1) both; }
@keyframes dim { 0% { filter: none; } 25%, 75% { filter: brightness(.55) saturate(.7); } 100% { filter: none; } }
@keyframes lift { 0% { transform: none; } 25%, 75% { transform: scale(1.18) translateY(-2%); } 100% { transform: none; } }
</style>
<img class="frame" src="https://clipen.local/stills/hero.jpg" alt="">
<img class="hero" src="https://clipen.local/stills/hero.png" alt="">
```
