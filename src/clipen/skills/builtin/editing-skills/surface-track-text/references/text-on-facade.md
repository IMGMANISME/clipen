# 範例：字用透視貼在建築立面上，跟著鏡頭走

這是一段實際成片裡用過的程式，示範這個手法怎麼接。**字是佔位，換成這支片自己的內容**（素材、語音或使用者給的），不要沿用；位置、關鍵格、時長都是那一鏡量出來的，用在新鏡頭時要照新素材重新量，字型、顏色和動態依這支片的設計決定。可以照著改、只取其中一段，或完全不用。

怎麼接的：
- `#facade` 的 `rotateZ / rotateY / skewX` 對齊立面的角度；`#anchor` 依 `keys`（[格, x vw, y vh]）逐格移動，跟著鏡頭裡那面牆。
- `#shutter` 用重複的線性漸層遮罩做出窗格條紋，字像是從窗格裡顯影出來；進場用 `clip-path` 由左往右揭開。
- 牆面隨鏡頭推近時，整體再乘一點縮放（`scale`）。

~~~~html
<!doctype html><meta charset="utf-8"><style>
:root{--clipen-ink:#f2eee3;--clipen-shadow:#17272d}
*{box-sizing:border-box}body{margin:0;overflow:hidden}
#anchor{position:absolute;left:0;top:0;width:0;height:0;perspective:1150px}
#facade{position:absolute;width:61vw;left:-30.5vw;top:-18vw;height:36vw;transform:rotateZ(-19deg) rotateY(-16deg) skewX(-4deg);transform-origin:center}
#shutter{position:absolute;inset:0;display:grid;place-items:center;
 -webkit-mask-image:repeating-linear-gradient(90deg,#000 0 7.1vw,rgba(0,0,0,.64) 7.1vw 8.8vw,#000 8.8vw 10vw)}
#w{white-space:nowrap;color:var(--clipen-ink);font:900 28vw/.97 var(--look-font-title,"Noto Sans TC"),sans-serif;letter-spacing:-.065em;padding:0 .065em .08em 0;
text-shadow:0 .013em .04em var(--clipen-shadow),.014em .026em .06em #18313aad;filter:blur(.16px)}
</style><div id="anchor"><div id="facade"><div id="shutter"><span id="w" data-clipen-text="start" data-clipen-label="動態文字">標題</span></div></div></div>
<script>
const keys=[[0,51,37],[4,49.5,39],[11,47,44],[19,45.7,50],[28,44.7,57],[40,43.9,62],[48,43.5,63]];
const limit=t=>Math.min(1,Math.max(0,t));
const ease=t=>1-Math.pow(1-limit(t),3);
window.clipenFrame=f=>{
 const hi=keys.findIndex(k=>k[0]>f);
 const [a,b]=hi<0?[keys.at(-2),keys.at(-1)]:[keys[Math.max(0,hi-1)],keys[hi]];
 const t=limit((f-a[0])/(b[0]-a[0])); const x=a[1]+(b[1]-a[1])*t, y=a[2]+(b[2]-a[2])*t;
 document.querySelector('#anchor').style.transform='translate('+x+'vw,'+y+'vh) scale('+(1-.062*ease(f/46))+')';
 const s=document.querySelector('#shutter');const enter=ease(f/13);
 const end=limit((f-38)/9);
 s.style.clipPath='inset(0 '+((1-enter)*100)+'% 0 '+(end*end*100)+'%)';
 s.style.opacity=Math.min(1,f/3)*(1-.48*end);
 s.style.transform='translateY('+((1-enter)*9-end*4)+'vw)';
};
</script>
~~~~
