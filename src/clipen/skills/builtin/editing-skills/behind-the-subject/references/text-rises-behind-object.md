# 範例：字從靜止的前景後面升起

這是一段實際成片裡用過的程式，示範這個手法怎麼接。**字是佔位，換成這支片自己的內容**（素材、語音或使用者給的），不要沿用；位置、關鍵格、時長都是那一鏡量出來的，用在新鏡頭時要照新素材重新量，字型、顏色和動態依這支片的設計決定。可以照著改、只取其中一段，或完全不用。

怎麼接的：
- 跟上一個範例同一套遮罩，但前景幾乎不動：字從前景後方往上升，前景一直蓋住字的下緣。
- 升起到定位後再非常慢地上飄（第二段 `smooth`），畫面才不會死掉。
- 前景靜止、鏡頭固定時也可以改用單格去背（`https://clipen.local/stills/…png`），不用跟拍。

~~~~html
<!doctype html><html lang='zh-Hant'><meta charset='utf-8'><style>html,body{margin:0;width:100%;height:100%;overflow:hidden}*{box-sizing:border-box}.frame{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}:root{--clipen-字色:var(--look-ivory);--clipen-陰影:var(--look-paint)}#field{--front:linear-gradient(transparent,transparent);mask-image:linear-gradient(black,black),var(--front);mask-size:100% 100%;mask-repeat:no-repeat;mask-mode:alpha;mask-composite:subtract}#place{position:absolute;left:8%;top:20%;margin:0;white-space:nowrap;color:var(--clipen-字色);font:820 15.8vw/1 var(--look-font-title),"Noto Sans TC",sans-serif;letter-spacing:.035em;text-shadow:0 .018em .037em #172b3f88}#front{opacity:0;pointer-events:none}</style><body><div class="frame" id="field"><p id="place" data-clipen-text="place" data-clipen-label="地名">地名</p></div><img class="frame" id="front" data-clipen-follow="front"><script>const clamp=(x)=>Math.max(0,Math.min(1,x));const smooth=(x)=>{x=clamp(x);return x*x*(3-2*x)};const lerp=(a,b,t)=>a+(b-a)*t;const field=document.querySelector('#field'),place=document.querySelector('#place'),u=document.querySelector('#front');window.clipenFrame=f=>{const p=smooth((f-2)/19);place.style.transform='translate('+(-.5*p)+'vw,'+(13.4*(1-p)-3.6*smooth((f-18)/49))+'vh)';place.style.opacity=smooth(f/7)*(1-smooth((f-59)/11));const src=u.getAttribute('src');field.style.setProperty('--front',f>=1&&f<30&&src?'url("'+src+'")':'linear-gradient(transparent,transparent)');};</script></body></html>
~~~~
