# Usage data, name by name

For whoever works on Clipen: every name a record can hold, and what it is. What people are shown is the short of it: `PRIVACY.md`, under Usage data, and the same words in the app (`apps/web/src/usageTold.ts`). Tests hold these, the program and the receiving end together.

Clipen collects data about how it is used, to find where films take long or stop, which tools turn an AI away, and which features nobody uses. A page says so before anything starts, and nothing is noted or sent before you press its button. The switch is on that page, and later in the settings under **Usage data**. Turning it off takes effect at once, also while a film is being made, and throws away what was waiting. Clipen works the same without it.

It is only collected in Taiwan, the United States, Japan, South Korea, Singapore and Australia, and starts turned on there. Anywhere else, and wherever Clipen cannot tell, it is neither collected nor asked for, and nothing is written down. Clipen reads your computer's region and time zone to know: both have to be in one of these places. It does not send or keep them. It looks again every ten minutes and before every sending. Go elsewhere and it stops: what was not sent is thrown away, and what you chose holds again once you are back.

| Who | |
| --- | --- |
| Collected by | The maker of Clipen, only to improve Clipen. It is not sold or used for ads |
| Kept at | Cloudflare in the EU, for a year at most: a record goes after 330 days, so that its backup is gone within the year too |
| Carried by | Vercel, where clipen.app is. Like every website, Vercel and Cloudflare see your internet address while it is sent; it is not in the records and is not kept with them |
| To turn it off | Settings, Usage data |
| To have it deleted | Settings, Usage data, **Delete** beside what was sent. It covers every code your Clipen ever had, also without a connection or with sharing off: the request is then sent later. The records go at once, and their backup after about 7 days |
| Questions | An [issue](https://github.com/IMGMANISME/clipen/issues), or write to [wayne20020620@gmail.com](mailto:wayne20020620@gmail.com) |

Every record and all it may hold. Where something was not measured, it is left out. Seconds are kept to a tenth.

| Collected | What it holds |
| --- | --- |
| **Your computer** | `clipen` its version, `app` the app or npm, `system` Mac or Windows, `system_version` its main version, `chip`, `memory_gb` in steps |
| **The AI** | `ai` which one, `ai_state` whether it was ready, `model`, `effort` how hard it is asked to think, `tokens_in` and `tokens_out` how much it read and wrote |
| **The film** | `round` a new film, a change or going on, `nth` which round, `clips` how many, `footage_minutes` and `footage_side` how long and how large, in steps, `asked_seconds` the length you asked for, `film_seconds` and `shots` what came out |
| **How it went** | `ended` how, `stopped_at` at which step, `handed_over` whether the AI handed it over, `measured` whether the footage was measured, `longest_silence` seconds without a sign of the AI, `missing` how many things the AI said it did not do |
| **Seconds** | `seconds` in all, `seconds_measure` measuring footage, `to_ai` until the AI began, `to_rough_cut` until there was a rough cut, `to_delivery` until the AI handed over, `to_watchable` until it could be watched, `seconds_ai` the AI by itself, `seconds_tools` the AI waiting for tools, `seconds_render` rendering |
| **The tools** | `tools` how often each was called, its seconds, and how often it was refused, got through later or broke, `refused_for` why, by Clipen's own code, `mistakes` which tool, which tag and which code, `use` how many calls went right, mistakes made again, whether the AI looked after changing, warnings and how many were left, `changes` how often it changed the film, `changed_again` things changed more than once, `thrown_away` things made and taken out again |
| **What is in the film** | `kit` how many of each kind of element, `joins` how many of each way to join shots, `seconds_bare` and `longest_bare` seconds with only footage to be seen |
| **Features** | Whether each was seen and used that day, yes or no: `note`, `edit_text`, `move_item`, `undo`, `history`, `template`, `own_skill`, `style_export`, `find_music`, `own_music`, `resume`, `auto_resume`, `export_4k`, `light_mode`, `clean_space`, `report` |
| **Your own changes** | How many of each kind, never what: `place`, `words`, `type`, `sound`, `caption`, `caption_language`, `shots_again`, `restore` |
| **Exports** | `ended`, `error_code`, `side` 720, 1080 or 4K, `seconds`, `film_seconds` |
| **Errors** | `error` what kind, `error_code` Clipen's own code, `places` at which lines of Clipen's code, `stage` during which step, `times` how often that day |
| **Marks** | `install` a random code made on your computer, tied to nothing about you and in no problem report, `film` and `run` codes that keep the rounds of a film together and say nothing without a key that stays on your computer, `id`, `seq` and `dropped` to notice what got lost or came twice, `kind` which record, `day` the date without the time, `schema` its format |

**Never collected:** footage, pictures, sound, transcripts, captions, titles, names of songs, what you ask for, your notes and answers, names of files, folders, projects or people, your email or accounts, your internet address, where you are, your time zone, what an error said, what the AI answered, or the time of day. The program can only send numbers, yes or no, dates, random codes, and words that are in its own lists: [`usage_shapes.py`](../src/clipen/usage_shapes.py).

Clipen keeps the newest records on the computer letter by letter as they were sent, and can make a new code. Neither is shown in the settings.

# 使用資料，逐項

給開發 Clipen 的人看：一筆紀錄能寫的每個名字，和它的意思。使用者看到的是短版：`PRIVACY.md` 的「使用資料」，App 裡是同樣的字（`apps/web/src/usageTold.ts`）。測試會比對這份、短版、程式和收件端。

Clipen 會收集使用資料，用來找出剪片在哪裡慢、停在哪裡，哪個工具常退回 AI，哪些功能沒人用。開始之前會有一頁說清楚；你按下那頁的按鈕之前，什麼都不會記，也不會送。開關就在那一頁，之後在設定的「使用資料」也能改。關掉立刻生效，剪到一半也一樣，還沒送的會丟掉。不分享，Clipen 照常能用。

只在台灣、美國、日本、韓國、新加坡、澳洲收，在這些地方預設是開的。其他地方，以及看不出在哪裡的電腦，不收也不問，也不寫下任何東西。Clipen 會看電腦設定的地區和時區，兩個都在這些地方才算；不會送出，也不會留下。每十分鐘和每次送之前都再看一次。到了別的地方就停：還沒送的會丟掉，回來再照你原本的選擇。

| | |
| --- | --- |
| 誰收 | Clipen 的開發者，只用來改進 Clipen，不賣，也不拿來做廣告 |
| 放在哪裡 | Cloudflare（歐盟），最多一年：紀錄滿 330 天就刪，連備份也在一年內清掉 |
| 經過誰 | Vercel，clipen.app 放在那裡。跟所有網站一樣，傳送時 Vercel 和 Cloudflare 會看到你的網路位址；它不在紀錄裡，也不會跟紀錄存在一起 |
| 怎麼關 | 設定裡的「使用資料」 |
| 怎麼刪 | 設定裡的「使用資料」，按「送過的資料」旁邊的「刪除」。這台電腦用過的每一個代號都會刪。沒有網路或關掉分享時也能按，之後會自動送出要求。紀錄馬上刪，備份大約 7 天後清掉 |
| 有問題 | 開 [issue](https://github.com/IMGMANISME/clipen/issues)，或寫信到 [wayne20020620@gmail.com](mailto:wayne20020620@gmail.com) |

下面是全部的紀錄，和每一筆能寫的東西。沒量到的就不寫。秒數記到小數一位。

| 收集什麼 | 裡面有什麼 |
| --- | --- |
| **電腦** | `clipen` 版本、`app` App 還是 npm、`system` Mac 還是 Windows、`system_version` 主版本、`chip` 晶片、`memory_gb` 記憶體，只分級距 |
| **AI** | `ai` 哪一個、`ai_state` 能不能用、`model` 模型、`effort` 強度、`tokens_in` 和 `tokens_out` 讀入和寫出多少 |
| **片子** | `round` 新片、修改或接著做、`nth` 第幾輪、`clips` 毛片幾段、`footage_minutes` 和 `footage_side` 毛片多長、多大，只分級距、`asked_seconds` 你想要幾秒、`film_seconds` 和 `shots` 成片幾秒、幾顆鏡頭 |
| **剪得怎樣** | `ended` 怎麼結束、`stopped_at` 停在哪一段、`handed_over` AI 有沒有交片、`measured` 毛片有沒有量完、`longest_silence` AI 最久幾秒沒動靜、`missing` AI 說有幾件沒做到 |
| **花幾秒** | `seconds` 總共、`seconds_measure` 量毛片、`to_ai` 到 AI 動手、`to_rough_cut` 到看得到粗剪、`to_delivery` 到 AI 交片、`to_watchable` 到可以看、`seconds_ai` AI 自己、`seconds_tools` AI 等工具、`seconds_render` 算圖 |
| **工具** | `tools` 每個工具用幾次、幾秒、退回幾次、後來做成幾次、壞掉幾次、`refused_for` 為什麼退回，只有 Clipen 自己的代號、`mistakes` 哪個工具、哪種標籤、哪個代號、`use` 用對幾次、同樣的錯有沒有再犯、改完有沒有再看、提醒了幾件和留下幾件、`changes` AI 改了幾次、`changed_again` 改超過一次的有幾處、`thrown_away` 做了又拿掉幾處 |
| **片裡有什麼** | `kit` 每種元件幾個、`joins` 每種接法幾次、`seconds_bare` 和 `longest_bare` 只看得到毛片的秒數 |
| **功能** | 每個功能那天有沒有看到、有沒有用過，只有是或否：`note` 注記、`edit_text` 改字、`move_item` 移元件、`undo` 復原、`history` 看舊版本、`template` 樣板、`own_skill` 自己的 Skill、`style_export` 匯出風格、`find_music` 找歌、`own_music` 自己放歌、`resume` 接著做、`auto_resume` 額度回來自動續、`export_4k` 匯出 4K、`light_mode` 淺色、`clean_space` 清出空間、`report` 回報問題 |
| **自己動手改** | 每一類改幾次，不記改了什麼：`place` 位置、`words` 字、`type` 字的樣子、`sound` 聲音、`caption` 字幕、`caption_language` 字幕的語言、`shots_again` 重做鏡頭、`restore` 退回舊版本 |
| **匯出** | `ended` 有沒有成功、`error_code` 代號、`side` 720、1080 或 4K、`seconds` 花幾秒、`film_seconds` 片子幾秒 |
| **程式出錯** | `error` 哪一種、`error_code` Clipen 自己的代號、`places` 在 Clipen 程式的哪幾行、`stage` 當時在做哪一段、`times` 那天幾次 |
| **記號** | `install` 在你電腦上產生的隨機代號，跟你沒有關係，回報問題的檔案裡也沒有、`film` 和 `run` 把同一支片的幾輪串起來的代號，要有留在你電腦上的鑰匙才看得出是哪支片、`id`、`seq` 和 `dropped` 看有沒有漏掉或重複、`kind` 哪一種紀錄、`day` 日期，沒有幾點、`schema` 格式 |

**永遠不收：** 毛片、畫面、聲音、逐字稿、字幕、片名、歌名、你打的要求、注記和回答、檔名、資料夾、作品名、人名、信箱、帳號、網路位址、你在哪裡、時區、錯誤訊息的內容、AI 的回覆、幾點幾分。程式只送得出數字、是或否、日期、隨機代號，和程式清單裡本來就有的字：[`usage_shapes.py`](../src/clipen/usage_shapes.py)。

最近送出的紀錄會留在電腦上，跟實際送的一字不差；代號也能換新的。這兩樣都沒有放在設定裡。
