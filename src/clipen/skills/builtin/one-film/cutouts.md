---
name: clipen-one-film-cutouts
description: 素材裡有透明的圖或會動的圖時才讀：它們可以怎麼用。
---

# 這次的素材裡有透明的圖，或會動的圖

- 總覽裡寫著 see-through 的（Logo、去背圖、透明的動畫）：用 `<footage clip="…">` 放進一層，透明的地方就是透明，後面的畫面看得到。大小和位置用 CSS 排，要照它自己的比例，寫 `aspect-ratio` 或只給寬。
  直接當鏡頭，透明的地方會補上底色，總覽的圖就是補了底色的樣子。
- 寫著 an animation 的會自己動，有自己的長度，跟毛片一樣有 `from`、`speed`。要它一直重複，寫 `<footage clip="…" loop="1">`。
- 使用者的 Logo 和圖照原樣用：不改顏色、不壓扁、不裁掉一角，除非他要。
