# 範例：移動的車擋住字

這是一段實際成片裡用過的程式，示範這個手法怎麼接。**字是佔位，換成這支片自己的內容**（素材、語音或使用者給的），不要沿用；位置、關鍵格、時長都是那一鏡量出來的，用在新鏡頭時要照新素材重新量，字型、顏色和動態依這支片的設計決定。可以照著改、只取其中一段，或完全不用。

怎麼接的：
- 前景：跟拍去背（`data-clipen-follow`）取出經過的車；`<img>` 本身設成看不見，只拿來當遮罩。
- 字所在的整層用 CSS `mask-image` 加 `mask-composite: subtract`，把車的去背從字上扣掉，字就像在車後面。
- 只在車真的經過字的那幾格（`f>=21&&f<69`）掛上遮罩，其他時間給透明漸層，避免去背頭尾不完整時字被誤扣。
- 字先升起停好讓人讀到，車經過遮住，走過後再淡出。

~~~~html
<!doctype html><html lang='zh-Hant'><meta charset='utf-8'><style>html,body{margin:0;width:100%;height:100%;overflow:hidden}*{box-sizing:border-box}.frame{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}:root{--clipen-字色:var(--look-ivory);--clipen-陰影:var(--look-coast)}#mask{--vehicle:linear-gradient(transparent,transparent);mask-image:linear-gradient(black,black),var(--vehicle);mask-size:100% 100%;mask-repeat:no-repeat;mask-mode:alpha;mask-composite:subtract}#place{position:absolute;left:10%;top:43.5%;margin:0;white-space:nowrap;font:900 24vw/1 var(--look-font-title),"Noto Sans TC",sans-serif;letter-spacing:.012em;color:var(--clipen-字色);text-shadow:0 .003em .01em var(--clipen-陰影),0 .023em .043em #183c4e76;will-change:transform}#fg{opacity:0;pointer-events:none}</style><body><div id="mask" class="frame"><p id="place" data-clipen-text="place" data-clipen-label="地名">地名</p></div><img class="frame" id="fg" data-clipen-follow="vehicle"><script>const clamp=(x)=>Math.max(0,Math.min(1,x));const smooth=(x)=>{x=clamp(x);return x*x*(3-2*x)};const lerp=(a,b,t)=>a+(b-a)*t;const mask=document.querySelector('#mask'), place=document.querySelector('#place'), fg=document.querySelector('#fg');
window.clipenFrame=(f)=>{let p=smooth(f/13);place.style.transform='translateY('+((1-p)*4)+'vh)';place.style.opacity=p*(1-smooth((f-60)/10));const src=fg.getAttribute('src');mask.style.setProperty('--vehicle',f>=21&&f<69&&src?'url("'+src+'")':'linear-gradient(transparent,transparent)');};</script></body></html>
~~~~
