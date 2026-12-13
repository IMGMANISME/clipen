# 範例：穿過經過的車窗進到下一鏡

這是一段實際成片裡用過的程式，示範這個手法怎麼接。**字是佔位，換成這支片自己的內容**（素材、語音或使用者給的），不要沿用；位置、關鍵格、時長都是那一鏡量出來的，用在新鏡頭時要照新素材重新量，字型、顏色和動態依這支片的設計決定。可以照著改、只取其中一段，或完全不用。

怎麼接的：
- 下一鏡先用一張靜態畫面（`https://clipen.local/stills/next.jpg`）畫在 canvas 裡，只露出車窗開口以外的部分；`contours` 是每格量到的窗框 [格, x, 上緣, 下緣]，座標是 202×360 的畫布。
- 開口隨格數往外擴張（`roof`、`tail`），最後整個畫面換成下一鏡，這時剪到下一鏡的實拍。
- 跟拍去背只拿窗框那一條細邊疊回來，讓窗框壓在新畫面上，看起來是真的穿過去。

~~~~html
<!doctype html><meta charset="utf-8"><style>
html,body{margin:0;width:100%;height:100%;overflow:hidden}canvas,.front{position:absolute;inset:0;width:100%;height:100%}
</style><canvas></canvas><img class="front" data-clipen-follow="front"><script>
const canvas=document.querySelector("canvas"),ctx=canvas.getContext("2d"),front=document.querySelector(".front");
canvas.width=window.clipen.width;canvas.height=window.clipen.height;ctx.scale(canvas.width/202,canvas.height/360);
const next=new Image();next.src="https://clipen.local/stills/next.jpg";
const contours=[[0,-8,167,229],[1,3,167,228],[2,15,165,225],[3,31,163,221],[4,47,161,218],[5,58,156,216],[6,70,153,212],[8,80,145,209],[10,89,137,204],[12,99,126,198],[14,112,116,193],[15,121,108,191],[16,132,99,188],[17,141,92,185],[18,153,82,182],[19,165,74,177],[20,179,65,173],[21,193,57,169],[22,210,50,165]];
function ease(a,b,t){const x=Math.min(1,Math.max(0,(t-a)/(b-a)));return x*x*(3-2*x)}
function contour(f){let i=contours.findIndex(a=>a[0]>f);if(i<0)return contours[contours.length-1].slice(1);if(!i)return contours[0].slice(1);const a=contours[i-1],b=contours[i],u=(f-a[0])/(b[0]-a[0]);return a.slice(1).map((x,j)=>x+(b[j+1]-x)*u);}
window.clipenFrame=async f=>{
  await next.decode();ctx.clearRect(0,0,202,360);
  if(f>=22){ctx.drawImage(next,0,0,202,360);front.style.opacity=0;return}
  const [x,t,b]=contour(f),roof=ease(2,13,f),tail=ease(3,16,f);
  const upper=x+(205-x)*roof;
  const sillX=x+2.7*tail,under=sillX+11*tail,foot=under+22*tail;
  ctx.save();ctx.beginPath();ctx.moveTo(-12,-12);ctx.lineTo(upper,-8);
  ctx.lineTo(x-4*roof,t-24*roof);ctx.quadraticCurveTo(x-2,t-4,x,t+4);
  ctx.lineTo(sillX,b-4);ctx.quadraticCurveTo(sillX+1,b+3,sillX+3*tail,b+8*tail);
  ctx.lineTo(under,275+(x/202)*24);ctx.lineTo(foot,368);ctx.lineTo(-12,368);ctx.closePath();ctx.clip();
  ctx.drawImage(next,0,0,202,360);ctx.restore();
  const pct=(px,py)=>(px/2.02)+"% "+(py/3.60)+"%";
  front.style.clipPath="polygon("+[pct(x-1.8,t+3),pct(x+2.6,t+3),pct(sillX+2.8,b),pct(sillX-1.7,b)].join(",")+")";
  front.style.opacity=f>=10&&f<=17?".88":"0";
};
</script>
~~~~
