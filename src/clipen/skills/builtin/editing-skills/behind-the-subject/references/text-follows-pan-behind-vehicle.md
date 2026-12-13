# 範例：鏡頭平移時字跟著背景走，再被車擋住

這是一段實際成片裡用過的程式，示範這個手法怎麼接。**字是佔位，換成這支片自己的內容**（素材、語音或使用者給的），不要沿用；位置、關鍵格、時長都是那一鏡量出來的，用在新鏡頭時要照新素材重新量，字型、顏色和動態依這支片的設計決定。可以照著改、只取其中一段，或完全不用。

怎麼接的：
- 用 canvas 畫字：`keys` 是 [格, x 位移, y 位移]，從畫面裡字貼住的那個點逐段量出來，中間線性內插。
- 車經過時（`f>=28`）用 `destination-out` 把跟拍去背從字上挖掉。
- 畫布座標固定用 720×1280 再縮放到實際尺寸，量到的數字才不會因輸出尺寸改變。

~~~~html
<!doctype html><meta charset="utf-8">
<style>
:root{--clipen-字色:var(--look-silver,#f2ede0);--clipen-字下緣:#c9d6d3;--clipen-暗部:var(--look-shadow,#1a252a)}
html,body{margin:0;width:100%;height:100%;overflow:hidden}
#title,#train{position:absolute;left:-10000px;top:0}
canvas{display:block;width:100vw;height:100vh}
</style>
<span id="title" data-clipen-text="name" data-clipen-label="名稱">名稱</span>
<img id="train" data-clipen-follow="train">
<canvas id="picture"></canvas>
<script>
const scene=document.querySelector("#picture"), title=document.querySelector("#title");
const train=document.querySelector("#train"), ctx=scene.getContext("2d");
scene.width=window.clipen.width; scene.height=window.clipen.height;
const root=getComputedStyle(document.documentElement);
const color=(v,b)=>root.getPropertyValue(v).trim()||b;
const family=root.getPropertyValue("--look-font-sans").trim()||'"PingFang TC"';
const clamp=(v)=>Math.max(0,Math.min(1,v));
const smooth=(t)=>{t=clamp(t);return t*t*(3-2*t)};
const keys=[[0,0,0],[11,-4,-2],[24,-10,-4],[38,-20,-8],[49,-29,-11],[62,-43,-15],[76,-56,-19]];
function follow(f){
  for(let i=1;i<keys.length;i++){
    if(f<=keys[i][0]){
      const a=keys[i-1],b=keys[i],t=(f-a[0])/(b[0]-a[0]);
      return [a[1]+(b[1]-a[1])*t,a[2]+(b[2]-a[2])*t];
    }
  }
  return keys[keys.length-1].slice(1);
}
window.clipenFrame=async function(f){
  await document.fonts.ready;
  ctx.setTransform(scene.width/720,0,0,scene.height/1280,0,0);
  ctx.clearRect(0,0,720,1280);
  if(f>=78)return;
  const inMotion=smooth(f/9), opacity=inMotion*(1-smooth((f-74)/4));
  const [dx,dy]=follow(f), y=799+dy+(1-inMotion)*9;
  ctx.save();
  ctx.translate(459+dx,y);
  ctx.transform(1,-.025,0,1,0,0);
  ctx.font='800 137px '+family+', "Heiti TC", sans-serif';
  ctx.letterSpacing="1px";
  ctx.textAlign="center";
  ctx.textBaseline="alphabetic";
  const ink=ctx.createLinearGradient(0,-111,0,7);
  ink.addColorStop(0,color("--clipen-字色","#f2ede0"));
  ink.addColorStop(.52,color("--clipen-字色","#f2ede0"));
  ink.addColorStop(1,color("--clipen-字下緣","#c9d6d3"));
  ctx.fillStyle=ink;
  ctx.globalAlpha=.96*opacity;
  ctx.shadowColor=color("--clipen-暗部","#1a252a")+"52";
  ctx.shadowBlur=4;ctx.shadowOffsetY=1.5;
  ctx.fillText(title.textContent.trim(),0,0,430);
  ctx.restore();
  const maskSrc=train.getAttribute("src");
  if(f>=28&&maskSrc&&getComputedStyle(train).display!=="none"){
    try{await train.decode()}catch{}
    if(train.naturalWidth){
      ctx.globalCompositeOperation="destination-out";
      ctx.drawImage(train,0,0,720,1280);
      ctx.globalCompositeOperation="source-over";
    }
  }
};
</script>
~~~~
