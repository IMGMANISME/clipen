# 範例：沿著實物的邊緣揭開下一鏡

這是一段實際成片裡用過的程式，示範這個手法怎麼接。**字是佔位，換成這支片自己的內容**（素材、語音或使用者給的），不要沿用；位置、關鍵格、時長都是那一鏡量出來的，用在新鏡頭時要照新素材重新量，字型、顏色和動態依這支片的設計決定。可以照著改、只取其中一段，或完全不用。

怎麼接的：
- `pole` 是每格量到的那根桿子在畫面上、中、下三處的 x 座標；揭開的邊界就沿著這條會動的邊走，下一鏡像藏在桿子後面。
- 座標用素材原始寬度量，再換成百分比（`edge`）；換素材時重量這三個點即可。
- 只用了 12 格（0.4 秒），要短才俐落；邊界一定要貼著實物，不能是一條直線。

~~~~html
<!doctype html><meta charset="utf-8"><style>html,body{margin:0;overflow:hidden}#next{position:fixed;inset:0;width:100%;height:100%;clip-path:polygon(0 0,0 0,0 100%,0 100%)}</style>
<img id="next" src="https://clipen.local/stills/next.jpg" alt="">
<script>
const next=document.querySelector('#next');
const edge_x=[
  [231,228,211],[245,241,224],[260,256,249],[276,271,266],
  [293,287,281],[312,306,299],[331,324,316],[352,344,335],
  [374,364,354],[398,388,377],[425,412,399],[445,434,423]
];
function edge(x){return ((x-227.5+4.6)/202.5*100).toFixed(3)+'%'}
window.clipenFrame=f=>{
  const [top,mid,bottom]=edge_x[f];
  next.style.clipPath='polygon(0 0,'+edge(top)+' 0,'+edge(mid)+' 50%,'+edge(bottom)+' 100%,0 100%)';
};
</script>
~~~~
