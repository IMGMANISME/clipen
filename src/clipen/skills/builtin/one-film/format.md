# film.html 怎麼寫

一份文件就是整支片。鏡頭照寫的順序播。座標都是畫面的比例，0 到 1，左上是 0 0。

```html
<film size="1920x1080" fps="30" look="contrast: .08; grain: .1">
<style>/* 全片共用的 CSS：顏色、字型、動畫 */</style>
<script>/* 全片共用的函式，可以不寫 */</script>
<music song="歌名" from="歌的第幾秒" at="0" out="1.5"/>

<shot name="gate" clip="c3" from="1.2" seconds="2.4" speed="0: 1, .8: .5, end: 1.6" camera="zoom: 1.05 -> 1.15; x: .6" look="warmth: .1">
  <mark name="lead" kind="subject" at="2.0" points=".42 .2 .58 .2 .62 .95 .4 .95"/>
  <layer name="title" behind="lead" takes-light=".2" from=".3">
    <h1 class="big">…</h1>
  </layer>
</shot>
<join seconds=".5" x="1" follow=".8"/>
<shot name="next" clip="c7" from="0" seconds="1.8" sound="1"/>

<over name="line" from="3.1" seconds="2">…</over>
<captions><p class="said">{words}</p></captions>
</film>
```

## 會變的數字

標 ~ 的都可以隨時間變：`"1 -> 1.3"` 從頭到尾，或 `"0: 1, .8: 1.4 out, end: 1.1"`（秒: 多少，後面可加 in、out、inout、line、hold、spring）。秒數從那顆鏡頭、那一層開始時算起；`end-.4` 也可以。顏色寫 #rrggbb。

## shot

`clip` 哪一段毛片，`from` 從它的第幾秒，`seconds` 在片中多長。`speed`~ 1 是原速，.5 慢，3 快；放得越快用掉的毛片越多。`sound` 0 到 1 開原音，預設 0；變速的不要開。
沒有 `clip`、給 `colour`，就是一張空的紙，用來做全畫的一格、拼貼、分割畫面。

`camera`（用分號隔開）：`zoom`~ 1 是整個畫面，不會小於 1；`x`~ `y`~ 看哪裡；`turn`~ 度；`steady` 0 到 1 去手震（站著拍的會停住，本來就穩的不會動它；邊走邊拍的只拿掉手抖，走動還在。做不到時看圖那次就會說）；`shake`~；`hold` 一個標記，讓它停在原位、別的在動；`depth`~ 0 到 .3 加 `depth_of` 一個標記，讓它比背景近。
`look`：`exposure`~ 檔數、`contrast`~ -1 到 1、`saturation`~ 1 是原樣、`warmth`~ `tint`~ -1 到 1、`fade`~ 黑不全黑、`split`~ 加 `shadows` `highlights` 兩個顏色、`glow`~ `glow_size` `glow_colour`、`rays`~ `rays_x` `rays_y`、`soft`~ 失焦、`vignette`~ `grain`~ `fringe`~ `sharp`~、`dark`~ 1 是全黑；`only`、`except` 給標記，只調那裡或只調旁邊。`<film look>` 是整支片一起。

## mark：標出毛片裡的東西

`at` 是**毛片**的第幾秒（跟圖上寫的一樣），選它最清楚、沒跟別人疊到的那一秒。`points` 沿著它圈一圈，或 `box="x y 寬 高"`。

- `subject` 一個人或一樣東西，會去背、會跟著走。手上拿的、背的另外圈在 `holding`（幾樣用分號隔開）。
- `passing` 從畫面經過的（車、門）：不用圈，給 `empty-at`，它不在畫面裡的那一秒。
- `surface` 一塊平的面，四個角照順序：左上、右上、右下、左下。找本來是長方形的東西去對，要有紋理。
- `point` 一個點。
- `people` 所有人，只能用來調光。

`from`、`to` 只在需要時給，標得越短越快。

## layer：你畫的一層

裡面就是 HTML，版面是整個畫面（1920×1080 就照 1920×1080 排，`position:absolute`），沒畫的地方透明。每一層自己的時間從 0 開始。

- `from` 從鏡頭的第幾秒出現，`seconds` 多長；不寫就是整顆。
- `on="面"` 平貼在那個面上。版面變成那塊面：預設照它看起來的比例，或用 `box="寬x高"` 自己訂。
- `follow="標記"` 跟著它走。這時版面是**那段毛片自己的畫面**（標的那一秒），看圖讀到的位置直接用，不用管 camera 怎麼動。`follow="footage"` 一樣排在毛片上、只跟著你的 camera；`follow="scene"` 還跟著手持鏡頭裡的那個地方。
- `behind="標記"` 主角或經過的東西擋在前面。
- `takes-light`~ 0 到 1 透出底下的紋理和影子。`gives-light`~ 照亮周圍，`glow`~ 發光，`shadow`~ 影子。
- `<over>` 蓋在好幾顆上面，`from` 是片中的秒數；不能 on、follow、behind。
- 一個元件一層，名字看得懂：人可以在畫面上直接拖它。本來就要一起動的才放同一層。不要的就整層刪掉，連標籤一起，不留空的。
- `move="40 -20"` 整層往右、往下挪幾個像素；`type="font: Noto Serif TC; size: 1.2; colour: #ffd34d; weight: 700"` 蓋過整層字的樣式，size 是倍數；`scale="1.3 960 540"` 整層放大幾倍、哪一點不動；`colours="#ff4d4d: #2b8a3e"` 設計裡的顏色換成另一個；`designed="2"` 原本設計多長，有它就是人自己排過時間，進場退場照原本的快慢，中間拉長或縮短。人用手調的寫在這裡，留著它。

動的方法，都照片子的時間走，會自動加上快速移動時的模糊，不用自己畫：
- CSS 動畫、Web Animations、SVG 動畫照平常寫。
- `<script>` 寫在那一層裡，有 `layer`（這一層的元素）、`W`、`H`、`seconds`，和 `frame((t, p) => { … })`：每一格叫一次，t 秒、p 0 到 1。只從 t 算，不要累加，因為每一格可能單獨畫。`Math.random()` 每次都一樣。
- 沒有網路，沒有外部檔案。`id` 全片不要重複。
- `<footage clip="c4" from="1" speed="1" style="width:100%;height:100%"></footage>` 在這一層裡播另一段毛片，用 CSS 裁成任何形狀。
- `<footage></footage>` 不寫 clip，就是這顆鏡頭此刻的畫面（還沒調色）。配 `follow="footage"`，位置跟毛片一樣。script 裡用 `picture()` 拿到它（有好幾個就 `picture(1)`），可以 `drawImage` 到 canvas、讀每一點的顏色再畫回去：撕開、錯位、變成點或線、只留一塊動，任何現成工具沒有的效果都在這裡寫。只要它當材料時加 `style="display:none"`。

字型：FONTS。中文用標了「中」的，或會自動取得的中文字型；別的缺字。

## join：順著動作接到下一顆

寫在兩顆中間；不寫就是直接切。`seconds` 全長，一半在前一顆、一半在後一顆，兩顆的毛片前後都要多留這一半。
- 一起動：`x` `y` 1 是一整個畫面寬、高，`zoom` 3 往裡、.4 往外，`turn` 度。`snap` 0 平均、1 集中在剪點。`follow` 0 到 1 後一顆跟著動多少。`flash` 0 到 1。
- `open` 後一顆怎麼露出來：`cut` 在最快的那一刻；`fade`（加 `colour` 就經過那個顏色）；`sweep` 一條邊掃過（`angle` `soft`）；`light` 從亮的地方開始；`inside` 從 `of` 裡面；`behind` 從 `of` 四周，它留在前面；`passed` 被 `of` 掃過的地方；`pieces` 分成塊；`peel` 掀開；`become` `of` 變成下一顆的 `to`。`of`、`to` 是標記或畫的東西的名字。
- `pieces="across: 8; down: 5; uneven: .6; apart: 1; turn: 40; order: middle; each: .5"`，另有 x、y、fall、tip_x、tip_y、size、vary。`bend="wave: .3; waves: 2"`，另有 twist、bulge、round、back。

## music 和 captions

`<music>`：`song`、`from` 歌的第幾秒開始放、`at` 片中第幾秒、`to`、`gain` 分貝、`in` `out` 淡入淡出秒數、`under-speech` 有人說話時剩多少（.35）。可以有好幾個。沒有歌就不寫。
`<captions>`：寫一句字幕的樣子，`{words}` 是那句話；開了 `sound` 的鏡頭裡說的話會照時間一句一句放進去。聽錯而你有根據時，在裡面加 `<fix clip="c2" at="3.4">對的字</fix>`；留空就不放那句。
