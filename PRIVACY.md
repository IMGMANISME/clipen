# Privacy policy

This covers the Clipen desktop app for Mac and Windows, and the Clipen command from npm.

**In short:** Clipen has no account and no ads, and never sends your footage or projects to its makers. It does collect data about how it is used, such as how long each step takes; you are told before it starts and can turn it off. Your footage stays on your computer, and speech recognition and video processing run there. To edit, Clipen gives still pictures and text from your footage to the AI you chose. It also downloads what it needs, and looks for new versions.

## What the AI you chose receives

You pick Claude Code (Anthropic), Codex (OpenAI) or Antigravity (Google) and sign in with your own account. Clipen asks that program whether you are signed in, which models you have and how much of your plan is left. It hands it your work only once you press the button that starts a film, a change or a continuation, or when you turned on continuing by itself after a usage limit. While it works it can read:

- what you wrote: your brief, your requests, your notes on the timeline and your answers
- still pictures taken from your footage and from the film being made
- transcripts of what is said in your footage, with times
- the file names of your footage, music and pictures, their lengths, and measurements such as loudness and tempo
- the film's own data: its cuts, captions, graphics, and the names of songs in it
- how many minutes apart two takes were filmed, to find other shots of the same thing
- if you hand over a finished film to learn from: stills and measurements of it. Clipen deletes its copy of that film once it is measured

Before a film is done, Clipen starts the same AI again, a few times at most, to watch the finished film as stills and say whether it can be followed.

Clipen does not give it your video or audio files, or the place and the clock time your camera stored in them. A still picture can of course show a place.

That program sends what it reads to its maker's service, and may add details of its own, such as your system and its version. While it edits, Clipen turns off its web and file tools, or limits it to its own working folder. For Antigravity the limit is a setting of its own: Clipen has it read nothing outside that folder. On a Mac the system adds a second lock, which keeps it from your home folder and other disks, except for your footage, Clipen's own folders and its sign-in; if that lock cannot be used, Clipen notes it in its log. Windows has no second lock, so there it rests on Antigravity keeping to its setting. It may search the web for one thing only: songs, in a run of its own that sees no pictures, file names or project, only what the next table says. What happens to the data there is up to your plan and the maker's policy:

- [Anthropic](https://www.anthropic.com/legal/privacy)
- [OpenAI](https://openai.com/policies/privacy-policy/)
- [Google](https://policies.google.com/privacy)

Clipen never asks for your password. You sign in between that program and your browser, and Clipen does not keep what is shown there.

## Usage data

For Clipen's maker, to improve Clipen. Turn off or delete any time.

| | |
| --- | --- |
| Collected | Edit times, errors, features used, etc. |
| Also | Kinds of computer and AI, how much AI was used, film length, counts of what is in it, and a random code |
| Never | Footage, captions, what you type |
| Kept | Cloudflare in the EU, for a year at most |
| Goes through | Vercel. Vercel and Cloudflare see your internet address while it is sent; it is not kept |
| Delete | Press Delete in Settings. Records go at once, their backup after about 7 days |
| Where | Only in Taiwan, the United States, Japan, South Korea, Singapore and Australia. Elsewhere it is neither collected nor asked for |
| Questions | An [issue](https://github.com/IMGMANISME/clipen/issues), or write to [wayne20020620@gmail.com](mailto:wayne20020620@gmail.com) |

## What Clipen fetches

Like every download, each of these lets the other side see your internet address. Clipen sends no information about you, your projects or your footage with them.

| When | From | What |
| --- | --- | --- |
| The app opens, and every 6 hours while it is open | GitHub (`api.github.com`) | The list of Clipen's releases, to see whether there is a newer app |
| The workbench opens, and at most every 6 hours after; the `clipen` command starts | npm (`registry.npmjs.org`) and `clipen.app` | The newest version number, and what each version changed, with its pictures |
| A newer app is out | GitHub | A signed app downloads the new version by itself and asks before it installs it. An unsigned one opens the download in your browser when you press the button |
| The first setup, after an update, and when you repair files | PyPI, PyTorch (`download.pytorch.org`, Windows with an NVIDIA card), Hugging Face, Playwright's download servers (run by Microsoft), GitHub (ffmpeg for Windows), `ffmpeg.martin-riedl.de` (ffmpeg for Mac) | The Python packages, speech model, browser for drawing graphics, and video tools Clipen runs on your computer. The npm command also gets Python itself from GitHub |
| The first cutout and the first caption timing | Hugging Face, PyPI | The model each one needs |
| The AI asks for a typeface Clipen does not carry | Google Fonts' files on GitHub (`raw.githubusercontent.com`) | That typeface, asked for by its name |
| You ask for songs, or let the AI choose one | The AI you chose searches the web through its own maker's service. Clipen then opens incompetech, ccMixter, Wikimedia Commons, the Internet Archive, and the pages the AI found | The AI gets what you wrote about how the music should feel, the film's length, and songs found or heard before. Clipen fetches those pages and songs |
| You press the button to install or update an AI | `claude.ai`, `chatgpt.com` or `antigravity.google` | That maker's own installer |

Clipen has no setting yet that turns off the look for new versions. It works without a connection to those addresses, so you can block them.

## What stays on your computer

- **Projects** are kept in the folder you chose: every version, transcripts, pictures the AI looked at, and previews.
- **Your templates** are kept in Clipen's own folder, each with a few small pictures from its film. The AI is not shown them. A template you export has the one picture and the title you see then, or no picture.
- **Logs** are kept in Clipen's own folder. They can hold file and folder names. Nothing sends them: usage data is counted apart from them, without those names.
- **Report a Problem** makes a text file in your Downloads folder with names of people, folders and files taken out as far as Clipen can find them, and opens GitHub's page for reports. The file is not sent automatically; you add it there yourself. That page is public.

## Removing it

How to remove Clipen, and what is left, is in the README: [the npm command](README.md#requirements). Your projects, footage and exported films always stay until you delete them. What an AI's service has already received is removed with that service, not in Clipen.

## Changes and questions

This page changes with the code; its [history](https://github.com/IMGMANISME/clipen/commits/main/PRIVACY.md) shows every version. Ask in an [issue](https://github.com/IMGMANISME/clipen/issues), or [privately](https://github.com/IMGMANISME/clipen/security/advisories/new) for something that should not be public.

---

# 隱私權說明

適用於 Mac 和 Windows 的 Clipen app，以及從 npm 安裝的 Clipen。

**簡單說：** Clipen 不用註冊帳號，沒有廣告，也不會把毛片或作品送給開發者。它會收集使用資料，例如每一步花多久；開始之前會先告訴你，你可以關掉。毛片留在你的電腦，語音辨識和影片處理也在你的電腦上做。剪片時，Clipen 會把毛片的截圖和文字交給你選的 AI。它也會下載需要的東西，並查有沒有新版。

## 你選的 AI 會收到什麼

你選 Claude Code（Anthropic）、Codex（OpenAI）或 Antigravity（Google），用自己的帳號登入。Clipen 會問它你有沒有登入、有哪些模型、額度還剩多少。你按下開始製作、修改或繼續之後，或你開了「額度恢復後自動繼續」，Clipen 才會把作品交給它。它工作時讀得到：

- 你寫的內容：需求、修改要求、時間軸上的注記和你的回答
- 從毛片和做到一半的影片截下來的靜態畫面
- 毛片裡說話的逐字稿和時間
- 毛片、配樂和圖片的檔名、長度，以及音量、節奏這類測量結果
- 影片本身的資料：剪接點、字幕、畫面效果和歌名
- 兩段毛片相隔幾分鐘拍的，用來找同一件事的其他鏡頭
- 你放一支成片讓它學剪法時：那支片的截圖和測量結果。量完之後，Clipen 會刪掉自己那份成片

交片之前，Clipen 會再請同一個 AI 看成片的截圖，說看不看得懂；沒看懂會退回去改，再看一次，次數有上限。

Clipen 不會把影片檔、聲音檔，或相機寫在檔案裡的地點和幾點幾分交給它。不過畫面本身可能看得出在哪裡。

那個 AI 程式會把讀到的內容傳到它公司的服務，也可能加上你的系統和它的版本這類資料。剪片時，Clipen 會關掉它的上網和檔案工具，或把它限制在自己的工作資料夾裡。Antigravity 靠的是它自己的設定：Clipen 會設成不准讀那個資料夾以外的檔案。在 Mac 上，系統會再加一道鎖，擋住你的個人資料夾和其他硬碟，只留毛片、Clipen 自己的資料夾和它的登入資料；這道鎖用不了的時候，Clipen 會記在紀錄檔裡。Windows 沒有第二道鎖，只能靠 Antigravity 遵守它自己的設定。它只有找歌時可以上網，那是另外開的一次，看不到畫面、檔名和作品，只拿到下面表格寫的東西。資料到了那邊怎麼處理，要看你的方案和各家的政策：[Anthropic](https://www.anthropic.com/legal/privacy)、[OpenAI](https://openai.com/policies/privacy-policy/)、[Google](https://policies.google.com/privacy)。

Clipen 不會問你的密碼。登入是在那個 AI 程式和你的瀏覽器之間進行，Clipen 不會留下登入時顯示的內容。

## 使用資料

Clipen 的開發者只用來改進 Clipen，隨時能關、能刪。

| | |
| --- | --- |
| 會收 | 剪片時間、錯誤、用過的功能這類資料 |
| 還有 | 電腦和 AI 的種類、AI 用量、片長、片裡各種東西的數量，和一個隨機代號 |
| 不收 | 影片、字幕、你打的字 |
| 放在 | Cloudflare（歐盟），最多一年 |
| 經過 | Vercel。傳送時 Vercel 和 Cloudflare 看得到網路位址，不會留下 |
| 刪除 | 設定裡按「刪除」，紀錄馬上刪，備份約 7 天後清掉 |
| 哪裡收 | 只在台灣、美國、日本、韓國、新加坡、澳洲；其他地方不收，也不問 |
| 想問 | 開 [issue](https://github.com/IMGMANISME/clipen/issues)，或寫信到 [wayne20020620@gmail.com](mailto:wayne20020620@gmail.com) |

## Clipen 會連到哪裡

和所有下載一樣，對方看得到你的網路位址。Clipen 不會附上你、作品或毛片的資料。

| 什麼時候 | 連到哪裡 | 拿什麼 |
| --- | --- | --- |
| 打開 app 時，開著的時候每 6 小時一次 | GitHub（`api.github.com`） | Clipen 的版本清單，看有沒有新版 app |
| 打開工作台時，之後最多每 6 小時一次；執行 `clipen` 指令時 | npm（`registry.npmjs.org`）和 `clipen.app` | 最新版本號、每一版改了什麼和圖片 |
| 有新版 app 時 | GitHub | 有簽章的 app 會自己下載，安裝前會問你；沒有簽章的，要你按下按鈕才用瀏覽器下載 |
| 第一次準備、更新之後、修復檔案時 | PyPI、PyTorch（`download.pytorch.org`，有 NVIDIA 顯示卡的 Windows）、Hugging Face、Playwright 的下載伺服器（微軟的）、GitHub（Windows 的 ffmpeg）、`ffmpeg.martin-riedl.de`（Mac 的 ffmpeg） | 在你電腦上執行的 Python 套件、語音模型、畫圖用的瀏覽器和影片工具。從 npm 安裝的還會從 GitHub 拿 Python |
| 第一次去背、第一次對字幕時間 | Hugging Face、PyPI | 各自需要的模型 |
| AI 要用 Clipen 沒有內附的字型時 | Google Fonts 放在 GitHub 的檔案（`raw.githubusercontent.com`） | 用字型名稱去拿那套字型 |
| 你要找歌，或讓 AI 自己挑時 | 你選的 AI 用它公司的服務上網找。Clipen 再打開 incompetech、ccMixter、Wikimedia Commons、Internet Archive，以及 AI 找到的網頁 | AI 會拿到你寫的配樂感覺、片長，以及找過和聽過的歌單。Clipen 下載那些網頁和歌 |
| 你按下安裝或更新 AI 時 | `claude.ai`、`chatgpt.com` 或 `antigravity.google` | 那家公司自己的安裝程式 |

目前還沒有關掉「檢查新版」的設定。連不到這些網址時 Clipen 還是能用，所以你可以自己擋掉。

## 留在你電腦上的東西

- **作品：** 放在你選的資料夾，包含每個版本、逐字稿、AI 看過的截圖和預覽。
- **你的樣板：** 放在 Clipen 自己的資料夾，每個留幾張那支片的小圖，剪片時不會給 AI 看。匯出的檔案裡只有你當時看到的那張圖和標題，也可以不放圖。
- **紀錄檔：** 放在 Clipen 自己的資料夾，裡面可能有檔名和資料夾名稱，不會自動送出去。使用資料是另外算的，沒有這些名稱。
- **回報問題：** 會在「下載項目」做一個文字檔，盡量遮掉裡面的人名、資料夾和檔名，再打開 GitHub 的回報頁。這份檔案不會自動傳送，要你自己放上去。那一頁是公開的。

## 移除

移除的方法和會留下什麼，寫在說明文件：[npm 安裝的 Clipen](README-zh-TW.md#安裝需求)。作品、毛片和匯出的影片會一直留著，直到你自己刪掉。AI 服務已經收到的資料，要到那個服務去刪。

## 修改和提問

這一頁會跟著程式更新，[修改紀錄](https://github.com/IMGMANISME/clipen/commits/main/PRIVACY.md)看得到每個版本。有問題可以開 [issue](https://github.com/IMGMANISME/clipen/issues)，不方便公開的請[私下回報](https://github.com/IMGMANISME/clipen/security/advisories/new)。
