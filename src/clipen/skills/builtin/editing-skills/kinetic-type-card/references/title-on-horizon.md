# 範例：片名站在海平面上，下方有倒影

這是一段實際成片裡用過的程式，示範這個手法怎麼接。**字是佔位，換成這支片自己的內容**（素材、語音或使用者給的），不要沿用；位置、關鍵格、時長都是那一鏡量出來的，用在新鏡頭時要照新素材重新量，字型、顏色和動態依這支片的設計決定。可以照著改、只取其中一段，或完全不用。

怎麼接的：
- `keys` 是每格量到的水平線左右兩端高度 [格, 左, 右]（360 高的座標），字貼著這條線旋轉、升起；線上方是主標、線下方是倒影。
- 倒影是同一段字垂直翻轉、壓扁、加模糊和橫條遮罩，再輕微左右晃動，像水面。
- 畫面裡有任何清楚的水平線（海、湖、河、地平線、桌緣）都可以用這種做法。

~~~~html
<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><style>html,body{margin:0;width:100%;height:100%;overflow:hidden;background:transparent}*{box-sizing:border-box}
:root{--clipen-ink:#fff3de;--clipen-blue:#d0e4de;--clipen-rim:#355a64}
#space{position:absolute;inset:0}
.word{font:900 16.5vw/.98 var(--look-font-sans,"PingFang TC"),sans-serif;letter-spacing:-.045em;white-space:nowrap;width:max-content;text-align:center}
#mast,#water{position:absolute;left:0;right:0;top:0;height:100%;pointer-events:none}
#main,#echo{position:absolute;left:50%;margin:0;transform-origin:50% 100%}
#main .word{color:var(--clipen-ink);background:linear-gradient(var(--clipen-ink) 32%,var(--clipen-blue) 89%);background-clip:text;-webkit-background-clip:text;-webkit-text-fill-color:transparent;filter:drop-shadow(.013em .022em 0 var(--clipen-rim)) drop-shadow(.012em .055em .043em #152f4652)}
#mirror{color:var(--clipen-ink);filter:blur(.21vw);mask-image:repeating-linear-gradient(0deg,#000 0 1.05vh,#0006 1.05vh 1.31vh,transparent 1.31vh 1.64vh,#000 1.64vh 1.9vh)}
#water{mask-image:linear-gradient(transparent var(--line),#000 var(--line),transparent calc(var(--line) + 7vh))}
</style><body>
<div id="space">
  <div id="mast"><div id="main"><div class="word" data-clipen-text="title" data-clipen-label="主標">片名</div></div></div>
  <div id="water"><div id="echo" aria-hidden="true"><div class="word" id="mirror"></div></div></div>
</div><script>
const clamp=(v,a=0,b=1)=>Math.min(b,Math.max(a,v));const smooth=v=>{v=clamp(v);return v*v*(3-2*v)};const ease=v=>1-(1-clamp(v))**3;const lerp=(a,b,t)=>a+(b-a)*t;const track=(k,f)=>{const i=k.findIndex(p=>p[0]>=f);if(i===-1)return k[k.length-1].slice(1);if(!i)return k[0].slice(1);const a=k[i-1],b=k[i],t=(f-a[0])/(b[0]-a[0]);return a.slice(1).map((x,j)=>lerp(x,b[j+1],t))};
const keys=[[0,123,136],[11,127,139],[22,129,140],[34,130,140],[41,128,138],[51,124,137]];
const el=id=>document.getElementById(id);
document.addEventListener('DOMContentLoaded',()=>{el('mirror').textContent=el('main').textContent.trim()});
window.clipenFrame=(f)=>{
 const [left,right]=track(keys,f); const center=(left+right)/2;
 const rise=ease(f/17); const exit=smooth((f-33)/8);
 const angle=Math.atan2((right-left)/360*window.clipen.height,window.clipen.width)*180/Math.PI;
 el('space').style.opacity=1-exit;
 el('mast').style.clipPath='polygon(0 0,100% 0,100% '+right/3.6+'%,0 '+left/3.6+'%)';
 el('water').style.clipPath='polygon(0 '+left/3.6+'%,100% '+right/3.6+'%,100% 100%,0 100%)';
 el('water').style.setProperty('--line',(center-1)/3.6+'vh');
 const gap=lerp(31,-1,rise);
 el('main').style.top=(center+gap)/3.6+'%';
 el('main').style.transform='translate(-50%,-100%) rotate('+angle+'deg)';
 el('echo').style.top=(center-gap+.5)/3.6+'%';
 el('echo').style.transform='translate(-50%,-100%) rotate('+angle+'deg) skewX(-8deg) scaleY(-.72)';
 el('echo').style.marginLeft=Math.sin(f*.33)*.35+'vw';
 el('echo').style.opacity=rise*.26;
};</script></body></html>
~~~~
