# Clipen 產品架構基準

本文件定義 Clipen 已確認的產品與系統邊界。它是後續設計、spike、實作與驗收的
共同依據，不是目前完成度清單。尚未通過實機驗證的能力必須明確標示，不能用原型、
合成結果或模型自述冒充完成。

## 1. 產品定義

Clipen 是由 terminal 啟動、在本機桌面瀏覽器操作的 AI 剪輯工作台。一份 Clipen
安裝可管理多個剪輯專案；Clipen 程式 repo 與使用者的剪輯專案是不同概念。

使用者提供毛片、可選的參考作品與剪輯需求。Clipen 整理素材後，在明確同意下由
AI 依製作 Skill 剪出節目；使用者以審片注記要求修改，最後交付直接成片（MP4）。
DaVinci Resolve 可編輯工程的後端與 API 保留，但工作台入口目前暫時隱藏（見 §7）。

產品介面以桌面為目標。手機版不在開發與驗收範圍；窄視窗只提供基本容錯，不建立
手機專用版面或操作承諾。

### 1.1 使用者入口

第一次從 source checkout 設定：

```sh
./clipen install
```

設定完成後：

```sh
cd "/想存放 Clipen 作品資料的目錄"
clipen codex
```

`codex` 表示本次選用的 AI provider；也可用 `clipen claude` 改用 Claude Code。
Clipen 啟動 Controller 與本機 UI，但不開啟
provider 的互動式 TUI、不注入對話、不建立 MCP 輪詢，也不要求使用者手動架設服務。
AI 只在 UI 明確授權一個分析、規劃或修改步驟後，以單次、有界的 Attempt 執行。
目前目錄是本次工作區；Clipen 只在其中的 `.clipen/` 管理作品資料。切換目錄後再
執行相同指令會開啟另一個工作區，每個工作區使用自己的 Controller instance lock。
每次 `clipen codex` 都先驗證工作區識別檔，以及其中每個作品的目錄名稱、資料庫
身分、版本與完整性。空工作區是合法狀態；無法辨識或損壞的作品會讓啟動 fail
closed，原資料保持不變，也不會開始 Provider 或 Controller。
搬動整個工作區時，使用者先關閉 Clipen，再搬動包含 `.clipen/` 的目錄，並從新位置
重新執行 `clipen codex`。未來若提供單一作品的跨工作區移動，入口應位於 UI，流程
必須先複製至目的工作區的 staging、完整驗證、原子發布，最後才另外詢問是否移除
舊副本；毛片與參考作品維持外部路徑參照，不隨作品資料自動搬動。

Terminal 只顯示產品狀態：

```text
◆  Clipen 已在瀏覽器開啟，接下來請在瀏覽器操作
│
│  網址  http://localhost:4200
│  AI    Codex ● 已連接
│
└  Enter 重新開啟網頁 · Ctrl+C 關閉 Clipen
```

只關閉瀏覽器分頁不停止 Controller；使用者可回到 Terminal 按 Enter 取得新的短期
連線憑證並重新開頁。關閉執行 Clipen 的 terminal 會停止本機服務與 worker，保留
可核對、可續作的持久狀態。

### 1.2 完整產品流程

```mermaid
flowchart TD
    A[啟動 Clipen 並選擇 provider] --> B[建立或繼續剪輯專案]
    B --> C[選擇毛片與參考作品並填寫需求]
    C --> D[本機建立素材清單]
    D --> I[選擇製作 Skill 並同意開始]
    I --> J[AI 決策與受控剪輯執行]
    J --> K[審片並以注記要求修改]
    K -->|繼續修改| J
    K -->|接受| L{交付方式}
    L --> M[直接成片]
    L -.-> N["Resolve 可編輯工程（入口暫時隱藏）"]
```

開啟 UI、儲存草稿、選擇目錄與建立素材清單都不代表已呼叫 AI 或開始剪輯。

## 2. 系統拓樸與責任

```mermaid
flowchart LR
    U[React UI] <-->|REST + SSE| C[Python Controller]
    C <--> D[SQLite + Artifact Store]
    C --> M[Media / ASR Workers]
    C --> P[Provider Adapter]
    P --> A[Codex / Claude Code / Antigravity]
    C --> E[Editing / Export Workers]
    S[Verified System Skills] --> C
```

| 元件 | 負責 | 不負責 |
| --- | --- | --- |
| Launcher | 首次設定、runtime 驗證、provider 選擇、Controller 生命週期 | 啟動 AI 對話、修改 shell、暗中安裝或登入 |
| React UI | 作品操作、資料授權、製作需求、審片注記、進度、預覽與交付選擇 | 直接讀檔、呼叫 provider、執行 shell、修改資料庫 |
| Controller | 權限、版本、命令、排程、狀態、驗證、恢復與交付協調 | 將模型文字直接視為執行成功 |
| Provider Adapter | 核對能力、執行單一 AI Attempt、提交結構化候選結果 | 常駐輪詢、擴大資料範圍、自行批准下一階段 |
| Media Workers | FFprobe、代理檔、取樣、ASR、畫面與聲音分析 | 自行呼叫 AI 或修改原始素材 |
| Editing Workers | 執行受 schema 約束的剪輯描述、預覽與 export | 執行任意模型 shell 或未驗證 script |
| Artifact Store | 保存具 hash、版本與來源的衍生成果 | 把任意路徑當成受管理檔案 |
| 製作 Skill | 製作核心、設計素材庫與指引 Skill 鏈的組合、驗證與凍結（見第 7 節） | 執行 Skill 內的程式、擴大工具權限、覆寫核心邊界 |
| System Skills | 內部流程與剪輯判斷方法 | 作為使用者可編輯內容或 UI 可讀內容 |

AI 負責創作理解與決策；Controller 和受控 worker 負責檔案、影音處理、驗證與交付。

## 3. 桌面 UI 資訊架構

### 3.1 作品首頁

首頁顯示建立新作品、繼續最近作品、其他作品及需要處理的中斷狀態。每張作品卡
只呈現作品名稱、封面、最近更新、目前階段與主要下一步。技術 log、Attempt ID、
provider prompt 與開發資訊不進入首頁。

### 3.2 作品工作台

工作台主流程只有兩步：

1. 素材
2. AI 節目製作（製作、審片、修改與輸出成片；Resolve 匯出入口暫時隱藏）

側欄的「進階工具」放逐字稿與片段補充；它們的結果交給 AI 節目製作參考。
完成階段可回看；未開放階段顯示缺少條件。每頁原則上只有一個主要下一步。

### 3.3 各階段行為

- **素材**：作品名稱、毛片、參考作品、需求、長度、比例、用途與素材摘要。大量
  檔名預設收合，問題與可用素材分開呈現。
- **AI 節目製作**：處理中顯示可理解的工作階段；完成後以播放器、時間點／段落
  定位與審片注記交給 AI 做下一輪 revision。同一版本可輸出成片。Resolve 工程匯出
  目前在工作台隱藏；重新開放時須說明無法保留為可編輯元素的部分。
- **進階工具**：逐字稿與片段補充，顯示真正的處理階段、已完成成果與需處理問題；
  不以 terminal log 充當進度，也不顯示沒有依據的精確 ETA。

### 3.4 全域 UX 規則

- 保存狀態區分保存中、已保存與結果未確認。
- 重新整理、重複點擊或分頁重連不能重複建立工作。
- 錯誤必須說明發生什麼、影響什麼、下一步怎麼做。
- 技術詳細資訊預設收合；正常操作不顯示 MCP、schema、request ID 或開發進度。
- 關分頁時，工作可在 Clipen terminal 存活期間繼續；關 terminal 則停止並保存狀態。
- 鍵盤操作、焦點管理、語意標記、色彩對比與桌面縮放列入驗收。
- 每個畫面最上方只放一個「下一步」與它的按鈕；說明文字只寫做這一步需要知道的事。
- AI 製作中，狀態每秒更新並寫出 AI 多久前有動作（含它思考時寫出的輸出），長時間沒有動作時說明可以怎麼做。

### 3.5 語言

- 介面、Terminal 與 AI 產出支援繁體中文與英文。網頁第一次依瀏覽器語言決定，右上角可切換並記住；Terminal 依序看 `CLIPEN_LANG`、`clipen language` 存的設定、Mac 的偏好語言、`LANG`。
- 中文是原文：介面字串寫成 `t('中文', 'English')`／`tr("中文", "English")`；錯誤訊息保留中文，英文在 `clipen/locale_en.py` 以中文原文對照，測試確保每則都有英文。
- 每個請求帶 `X-Clipen-Locale`，伺服器用它回覆訊息、活動與版本說明。開始製作或送出修改時記下請求的語言，AI 用這個語言寫畫面文字、修改說明與回覆；字幕維持說話的語言，語音辨識預設跟著同一個語言。

## 4. 持久化工作模型

### 4.1 核心資料

| 名稱 | 定義 |
| --- | --- |
| Operation | 使用者要求完成的一件持久工作 |
| Attempt | Operation 的一次真實執行嘗試 |
| Artifact | 不可變、具 hash、版本與 lineage 的成果 |
| Event | append-only 的狀態改變與重要事實 |
| Receipt | 冪等命令第一次接受後的持久回覆 |

Operation 類型至少包含素材清單、素材／參考分析、AI 節目製作（含修改）、成片匯出
與 Resolve 工程匯出。每個 Operation 綁定不可變的需求、素材與 Skill 快照。

### 4.2 Operation 與 Attempt 狀態

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> running
    queued --> cancelled
    running --> succeeded
    running --> failed
    running --> cancel_requested
    running --> interrupted
    cancel_requested --> cancelled
    cancel_requested --> succeeded
    interrupted --> queued: 使用者確認繼續
    failed --> queued: 使用者確認重試
```

- 相同 request ID 只回傳原 receipt，不重複開工。
- 重試同一輸入會建立新 Attempt；輸入改變則建立新 Operation。
- 付費 AI 或具有外部副作用的工作永不自動重試。
- `202 Accepted` 只代表命令已接受，不代表執行完成。
- AI 結果須通過 schema、素材引用、能力與 Artifact 驗證後才可標為成功。
- 取消是持久意圖；取消送出時工作可能已完成，必須核對真實結果。

### 4.3 製作工作與剪輯版本

每次 AI 剪輯都是一個製作工作：建立時凍結使用者需求、授權素材與 Skill，從空白
草稿開始；沒有製作工作就不能執行剪輯工具。AI 的每次修改都建立不可變的剪輯
revision，時間軸修改必須帶上預期 revision 與 mutation ID。完成時 AI 必須附上
可讀的修改說明；修改輪次逐筆回應使用者的審片注記。成片與 Resolve 工程都能追溯
到同一 revision 與 Artifact lineage。

早期的「確認剪輯計畫」流程已退役。作品資料庫升級到第 19 版時會移除它的資料表；
表內若仍有資料，先寫入作品資料夾的 `retired-planning.json` 封存後才移除。舊時間軸
保留的 `plan_id` 等欄位只作為來源記錄，仍可讀取。

## 5. API 與即時狀態

### 5.1 REST

GET 只讀取 project snapshot、materials、analysis、operations 與 artifacts；
不得建立工作、呼叫 AI、修改檔案或重試失敗工作。

Mutation 使用明確 POST command，並包含：

```json
{
  "request_id": "unique-id",
  "expected_revision": 6,
  "consent": {
    "action": "analyze_materials",
    "provider": "codex",
    "data_scope_id": "scope-id"
  }
}
```

所有 mutation 驗證 session、CSRF、資料範圍、預期版本與 request ID。路徑選擇只
改變 UI draft；保存、建立素材清單與內容分析是三個不同命令。

### 5.2 SSE

第一版以 SSE 推送持久事件，不使用 WebSocket。事件至少包含 queued、started、
progress、artifact created、cancel requested、failed、succeeded 與 action required。
瀏覽器用最後 event ID 重連；事件缺口過大時重新取得 project snapshot。SSE 只推送
狀態，不能建立命令。

## 6. 資料授權與 Provider Adapter

### 6.1 三層資料範圍

| 層級 | 內容 | 預設 |
| --- | --- | --- |
| 專案資料 | 名稱、需求、目錄、狀態 | 本機 |
| 衍生成果 | 技術資訊、縮圖、ASR、分析、剪輯 revision | 本機 |
| Provider Payload | 單一 Attempt 明列且獲准的內容 | 依 provider 而定 |

Provider 不自動取得整個毛片目錄。Controller 建立 Input Manifest，只列出該 Attempt
允許讀取的 Artifact、brief revision、目的與 output schema。優先提供逐字稿、取樣、
聲音特徵與結構化摘要；若必須使用原始片段，UI 另行說明並取得授權。

### 6.2 Adapter 契約

所有 provider 實作：

```text
probe()
execute(attempt, cancel_token)
reconcile(attempt)
```

- `probe()` 只核對 executable、登入、非互動模式與能力，不呼叫模型。
- `execute()` 依 attempt 帶的 input manifest 與 output schema 建立獨立、有 timeout、輸出上限、取消與 schema 的程序；不啟動 TUI、
  不載入專案 MCP／其他 plugin、不等待永久工作佇列，完成後退出。
- `reconcile()` 根據持久輸出、程序狀態、hash 與 schema 判斷完成、失敗、中斷或未知；
  不依賴 provider 聊天歷史或模型自述。

Codex 的候選方向是受控非互動 `codex exec`，但正式參數、sandbox、schema、取消、
費用與登入行為必須由 isolated spike 實測後才定案。

可選 provider 列在 `provider_registry`，每個 provider 提供兩個實作，所有流程行為相同：

- 製作 agent：AI 製作與修改共用同一個 Clipen MCP server 與工具白名單。
- Exec adapter：縮圖觀察等單次、schema 約束 Attempt，共用同一套 receipt、輸出驗證
  與 reconcile。

各 provider 只負責啟動自己的 CLI 與解讀輸出：

- Codex：`codex exec`，以 permission profile 限制檔案與網路，`--ignore-user-config`、
  `--ignore-rules` 排除使用者設定。唯一例外是 `config.toml` 的 `model` 與
  `model_reasoning_effort`（含 `profile`）：帳號支援時才以 `-c` 帶入，帳號不能用的模型
  改用預設模型，不會讓製作失敗。
- 右上角顯示 AI、模型與額度。Codex 透過 `codex app-server` 即時查詢，不呼叫模型；
  Claude Code 沒有額度查詢，顯示最近一次製作回報的模型與額度狀態。
- Claude：`claude --print`，關閉所有內建工具（`--tools ""`）、只允許 Clipen MCP 工具、
  以 `--strict-mcp-config` 排除其他 MCP server、不載入使用者設定；單次 Attempt 另以
  `--safe-mode` 排除 CLAUDE.md、skills 與 hooks，並以 `--json-schema` 約束輸出，
  縮圖以 stdin 的影像區塊傳入。唯一例外是 Claude Code `settings.json` 的 `model` 與
  `effortLevel`，以 `--model`、`--effort` 帶入。

AI 製作執行期間，Clipen 在 macOS 以 `caffeinate -i -s -w <pid>` 防止閒置睡眠；接電源時
闔上螢幕也不會睡（只用電池時 macOS 仍會睡眠）。AI 程序結束即自動解除。

中斷後「繼續這份草稿」只由原本的 provider 接續；縮圖觀察的中斷恢復也使用原本
provider 的 adapter 核對，不會花另一個帳號的額度。使用者主動送出審片修改時，則由
目前啟動的 provider 接手同一份草稿（例如 Codex 完成初剪、Claude 精修）：介面先說明
換手與額度，製作紀錄留下 `provider_switched`，新的修改從新的操作預算開始。

「審片修改」不做手動剪輯：使用者邊看目前版本邊記注記（要修改、拿掉、這樣可以、加強、
地點、聲音），每筆記下暫停的時間點、所在鏡頭，並可指定當時畫面上的字幕或元件。注記
以來源 PTS 錨定，重排後仍能找回位置。送出時，注記與整體需求一起交給 AI（文字版依時間
排序，結構化資料附在 `latest_revision_request.references`）；這輪注記隨之結束，只有
地點補充留給之後的修改。工作台本身不直接改片，只能還原版本、更新預覽與匯出影片。
目前版本沒有預覽時（手動修改、回到舊版、AI 中途停下），審片頁會自動更新一次預覽，更新時預覽畫面
蓋上進度；失敗後不再自動重試，留給「更新預覽」按鈕。介面用詞：審片用的小檔叫「預覽」，
動作是「更新預覽」；高畫質成品叫「匯出影片」，存到毛片資料夾裡的「Clipen 匯出」。

要親手逐格剪輯時，匯出到 DaVinci Resolve（`editing/resolve_export.py`）。這個選項目前在工作台的「匯出」選單暫時隱藏（`ProductionWorkbench.tsx` 的 `RESOLVE_EXPORT`），後端與 API 保留。使用者選一個
資料夾，Clipen 在裡面建立新的匯出資料夾：FCPXML 1.10 時間線直接指向原始素材（依檔案
timecode 對齊來源時間，保留前後餘量），推近與重新構圖轉成 Resolve 的縮放與位置；元件做
成透明 PNG 放在上層軌道，字幕輸出成可編輯的 `字幕.srt`；配樂放 Clipen 混好的音軌，各段
原始音樂以停用狀態放在下方供重新混音。有馬賽克或變速的鏡頭先以 ProRes 輸出再放入時間線，
避免原貌外流。調色、轉場、淡入淡出與對白處理無法經 FCPXML 帶入，留在時間線標記與
`說明.txt`。

元件也可以換成能在 Resolve 改字的標題（`editing/resolve_titles.py`）。Resolve 只從自己的
`.drt` 時間線讀 Fusion 標題，不從 FCPXML 讀，所以分兩段：匯出時 `program_creator.editable`
把每個 creator 元件拆成各行文字（字型、像素大小、字距、顏色、陰影與基線位置）和一張不含
文字的底圖，記在元件資料夾的清單；使用者在 Resolve 把時間線存成 `.drt` 後，Clipen 把其中
指向元件 PNG 的片段換成 Text+ Fusion 標題——各行 Text+ 疊在底圖上，文字欄位發佈到剪輯頁
檢查器——另存一份「（可改字）」的 `.drt` 供匯入。傾斜、描邊或只有 Clipen 內建的字型無法
在 Resolve 重現，這些元件維持圖片。

### 6.3 支援範圍與 Provider 驗證狀態

目前驗證過的範圍：

- macOS Apple Silicon
- 桌面 Chrome 與 Safari
- 華語口播／教學短片
- 基礎字幕、字卡、插圖、音訊與可映射效果
- DaVinci Resolve 匯出（後端保留；工作台入口目前暫時隱藏）

各 provider 的驗證狀態：

- Codex：首個完整驗證的 provider，整片製作與修改都以真實 CLI 驗證。
- Antigravity（`agy` CLI）：1.1.6 以真實 CLI 完成整片製作與修改，並驗證額度查詢與模型切換。
- Claude Code：已實作並可使用，尚未記錄與 Codex 同等範圍的端到端驗證。

Intel Mac、Linux、Gemini、Local LLM 與更多剪輯類型保留相同契約，但尚未實作，也不
承諾。手機與 Windows 不在支援範圍。

## 7. Skills

Clipen 有兩類 Skill：AI 製作流程使用的製作 Skill（可由使用者自訂），以及隨 Clipen
簽章發佈、交給製作 agent 的 system Skill（不公開原文）。

### 7.1 製作 Skill

每個製作工作的 Skill 由三層組成，並在建立工作時凍結：

| 層級 | 來源 | 內容 | 可否自訂 |
| --- | --- | --- | --- |
| 製作核心 | `skills/builtin/SKILL.md`、`references/` | 工具流程、取證、版本、交付檢查與不可覆寫的邊界 | 否，每次都先讀 |
| 設計素材庫 | `skills/builtin` 的元件、版型、字體與預覽 | 渲染器實際能畫的設計 | 只能以 id 選用 |
| 指引 Skill 鏈 | 內建題材／模板 Skill，或使用者 Skill（可 `extends` 一套內建 Skill） | 題材、故事、節奏、字幕、元件語彙與驗收 | 是 |

- AI 透過 MCP 的 `read_production_skill` 讀取；預設讀取依序回傳核心與 Skill 鏈。
  Codex、Claude 與未來 provider 讀到完全相同的內容。
- 優先順序：使用者本次需求 > Skill > 核心預設。但核心邊界（只用 Clipen 工具、不捏造
  事實、誠實說明證據、交付前檢查）不因 Skill 改變，衝突時由 AI 回報。
- `clipen.json` 可選用內建畫面風格、字體與預設片長。畫面元件一律由 AI 依需求與 Skill
  自由設計，Skill 不再指定內建元件。
- 工作凍結自己選用的 Skill 內容與雜湊。使用者自訂 Skill 維持凍結，更新或移除都不影響既有工作；
  但送出審片修改時，Clipen 內建的製作核心與內建樣板會換成目前安裝的版本，
  並在 `refinement_requested` 事件的 `core_versions` 記下換版前後的核心版本與 `content_hash`
  （沒有變化時也記目前版本），每一輪修改都能追溯所用的內建規則。
  拆分前凍結的舊工作仍讀取原本的單一 Skill。
- 使用者後續修訂可變更片長目標。Agent 以 `set_target_duration` 引用本輪要求，
  保存新目標與模型操作紀錄；配合歌曲時使用實際量測長度，不改寫既有時間軸或審片證據。
  `validate_sequence` 與 `finish_edit` 共用交付範圍檢查；不足目標的草稿仍可輸出預覽。
- 核心 manifest 的 `film_checks` 宣告新片的量測預設（依畫面比例的片長範圍、開頭／結尾秒數、
  設計畫面最長間隔、無字幕鏡頭上限、黑畫面與結尾亮度門檻）。`film_checks.py` 從時間軸與
  預覽成片量測，`validate_sequence` 回傳依影響排序的前三項 `fix_first`；新片的
  `finish_edit` 需先輸出預覽，並把這些結果交給 AI 看過一次，不再要求逐鏡自我審片。
  計畫中以 `deviations` 申報理由的項目不列入修正。使用者設定的片長優先於預設。
- 內建 11 套剪輯樣板各自指定標題、小標、反應字、資訊的造型與進場方式（`looks`、
  `motion_style`），不只換顏色與字體。從圖庫退場的舊樣板不再提供選用，但渲染器保留
  它們的畫法，已凍結的舊工作照常出片；延伸已退場樣板的使用者 Skill 會顯示為無法使用。

### 7.2 使用者 Skill 庫

- 位置：Clipen 資料目錄的 `skills/`，所有工作區共用。
- 格式相容 Agent Skills：`SKILL.md` frontmatter 必須有 `name`、`description`；
  可附 `references/`、PNG `assets/` 與 `clipen.json`。
- 匯入只讀取 Markdown、文字、JSON 與 PNG，拒絕 symlink、hard link、非 UTF-8 文字與
  超過大小或數量上限的內容；腳本與其他檔案列入略過報告，永遠不執行。
- 匯入流程：從 macOS 原生選擇器取得資料夾（瀏覽器不傳路徑）→ 驗證 → 只複製接受的
  檔案到 staging → 再驗證複本 → 原子發布為以內容雜湊命名的不可變版本。
- Skill 庫內容被直接修改時標示為無效，不提供給新工作；移除只把受管理目錄移到
  `.trash`，不刪除使用者的來源資料夾。
- 內建 Skill 的 id 與 `clipen-` 開頭的 id 保留給 Clipen。

### 7.3 System Skills

固定 core Skill 負責流程；其他 system editing Skills 提供內部剪輯判斷。Controller
在啟動與 Attempt 建立前驗證簽章、release hash、完整 inventory 與實際內容。

瀏覽器只取得獨立編寫的名稱、用途與可調參數，不取得原文。API、event log、
錯誤與 Artifact 不複製 system Skill 原文。system Skill 不可由使用者編輯；需要
自訂剪輯方式時使用 7.1 的製作 Skill。

簽章與 UI 隱藏提供完整性與產品權限邊界，不是 DRM。任何隨公開 repo 或本機 runtime
發行的內容，都不能宣稱對本機管理員真正保密；若未來需要保密，必須改用受管理的
遠端服務或接受本機逆向風險。

## 8. 媒體、剪輯與 Resolve 交付

媒體分析必須實際處理畫面與聲音。ASR 產生帶來源時間、覆蓋範圍、語言與信心資訊
的逐字稿；缺少音軌、沒有人聲與辨識失敗是不同狀態。逐字稿不等於完整影音理解。

剪輯描述保存片段、軌道、文字、插圖、聲音、效果、來源與版本，不能包含任意 shell
或未驗證 Fusion script。來源時間保存 stream time base、原始 PTS、音畫起始偏移與
代理檔映射，時間軸使用整數 frame 與有理數 fps，不反覆用浮點秒數換算。

目前工作台只開放直接成片；Resolve 工程的後端與 API 保留，入口暫時隱藏（見 §7），
以下是它重新開放時須遵守的契約。

同一 accepted revision 支援直接成片與 Resolve 工程。可編輯工程須讓影片、音訊、
中文文字、插圖與已驗證效果保持獨立可編輯；不支援者在開始剪輯前說明，不能靜默
壓平。工程包須能在換路徑或離開本機快取後開啟，且不覆蓋使用者既有 Resolve 工程。

## 9. 中斷、恢復與 Temp System Log

關閉 Clipen terminal 時，Controller 保存狀態、發送停止意圖、等待受控 worker 停止、
記錄未完成或結果未知的 Attempt，然後關閉 UI。不在背景繼續 AI、轉檔或匯出。

重新啟動時：

- 重用已驗證 Artifact。
- 有 checkpoint 的本機分析可在使用者確認後接續。
- 中斷的 AI／付費工作不自動重送。
- 結果未知的外部操作先依 receipt、檔案與 hash 核對。
- 無法判斷時顯示「需要確認」，不能自行宣稱成功或失敗。

Temp System Log 是由 Event 與 Artifact 生成的恢復摘要，可描述上次停止階段、已完成
成果、待處理範圍與可重用資料。SQLite 與有 hash 的 Artifact 才是事實來源。摘要不
保存 provider 憑證、system Skill 原文、私人完整 prompt，也不能把使用者內容提升為
新的 system instruction。

## 10. `clean` 與 `reset`

### 10.1 `clipen clean`

清除可重新產生的 Clipen 資料，包括暫存、staging output、proxy、縮圖、預覽快取、
無引用 Artifact、過期 recovery 與 worker 暫存。保留 Project SQLite、需求、分析、
逐字稿、舊計畫封存、accepted revision、使用者匯出的成片／Resolve 工程、毛片與參考作品。

### 10.2 `clipen reset`

刪除單一剪輯專案的所有 Clipen 管理資料並從作品首頁移除，包括 Project SQLite、
Operation、Attempt、Event、分析、逐字稿、舊計畫封存、剪輯描述、proxy、預覽、快取與
recovery。永不刪除毛片、參考作品、使用者選擇的素材目錄、已匯出成品、Resolve
工程、runtime、shared model 或 provider 登入資料。

```sh
clipen clean --project <project-id>
clipen clean --project <project-id> --dry-run
clipen reset --project <project-id>
```

未指定 project 時使用互動式選擇；非互動 `--yes` 必須同時提供明確 project ID。
第一版不提供無確認的全專案 reset。

### 10.3 不碰毛片的硬性保證

- 清理器只接受 ManagedProjectId、ManagedArtifactId 或 ManagedCacheId，不接受素材路徑。
- 刪除操作只從已驗證的 Clipen 管理根目錄 directory handle 開始。
- 不跟隨 symlink，拒絕 hard link、mount point、`..`、跨 root、非預期 owner／permission。
- 不將資料庫任意路徑傳給 `rm -rf` 或其他通用遞迴刪除。
- 清理前鎖定專案、保存停止意圖並確認 worker 完全停止；無法停止則拒絕。
- Reset 先把受管理專案目錄原子移到 Clipen `.trash/<reset-id>`，再從該 root 清除。
- 測試用 source、reference 與 export sentinel 必須在各種損壞路徑、symlink、中斷、
  競態與重送案例後仍存在，內容 hash 與目錄結構不變。

## 11. 本機 UI 安全

- 只綁定 loopback，優先使用 `http://localhost:4200`；被占用時在有界範圍選擇下一個
  可用 port，不終止或干預占用者。私人 instance registry 讓重複啟動只重開同一個 UI。
- 首次開頁使用短期 bootstrap token，成功後改用 HttpOnly、SameSite session cookie。
- Mutation 驗證 CSRF、Host、Origin 與 Fetch Metadata。
- 使用嚴格 CSP、`no-store`、frame denial 與 MIME 防護。
- 私人完整重開連結只顯示於 Clipen terminal，不進 API、log 或錯誤回報。
- Browser 不取得系統 Skills、provider credential、任意本機檔案 API 或 shell API。

## 12. 安裝、建置與更新

安裝、移除步驟、下載大小與資料夾內容以 README 為準（正式入口是
`npx @clipen/clipen-cli`）。這一節只記錄安裝器的行為與保證。Source checkout 的
`./clipen install` 先顯示 runtime、全域 `clipen` 指令、PATH 設定檔、安裝位置與會／
不會執行的操作，取得一次同意後才安裝。

Source checkout 的對稱移除入口是 `./clipen uninstall`。它只移除 Clipen 管理的 runtime、
本機模型、全域指令與 PATH 區塊，保留各工作區 `.clipen/projects/`、provider Attempt
紀錄、毛片、
參考作品與匯出檔案。若 Controller 尚未停止、管理路徑不安全或同名指令不屬於
Clipen，uninstaller 必須拒絕執行；移除程式不等於刪除作品。

Launcher 不使用 `sudo`、不修改系統 Python、不設定 MCP，也不把 runtime 或模型
寫入 repo。Source bootstrap 只在使用者確認後，以有標記、可重複執行的區塊更新
目前 zsh 或 bash 的 profile，將 Clipen 私有 `bin` 目錄加入 PATH；不覆寫 symlink、
不完整標記或非 Clipen 管理的同名指令。Runtime 安裝在 staging 後原子切換，失敗
不留下半套可執行環境。

Mac 上找不到 ffmpeg／ffprobe 時，bootstrap 下載固定版本的 Apple 晶片靜態建置
（`own_ffmpeg.py`，martin-riedl.de 9.1），比對大小與 SHA-256 後解壓到
`~/Library/Application Support/Clipen/ffmpeg/<版本>/`。它只加在 Clipen 自己行程的
PATH 最前面，不寫進 shell profile；使用者自己裝的 ffmpeg 不受影響，
`clipen uninstall` 會一併移除。

一般使用者不執行 `pip install`、`npm install` 或前端 build。React／TypeScript 原始碼
由 Vite 建置；`apps/web/dist` 不進 git，npm 打包時由 `prepack` 建置並隨套件交付，
從原始碼執行時由 bootstrap 在 dist 缺少或過期時建置。CI 執行 web 的 `npm ci`、lint、
test 與 build，確認原始碼可以建置，但不比對已發行的 dist。核心 ASR runtime 與固定語音模型在第一次設定
時一併下載；其他可選本機模型才延後下載。任何大型下載都要事前顯示大小、授權、
位置與刪除方式。

```text
~/Library/Application Support/Clipen/
├── runtimes/
├── models/
├── cache/
├── logs/
├── workspace-instances/<workspace-id>/   # Controller 鎖，以及工作區路徑與最後開啟時間
└── install-receipt.json
```

每個使用者選擇的工作目錄只保存該工作區的作品：

```text
<workspace>/
└── .clipen/
    ├── workspace.json
    └── projects/<project-id>/
```

`clipen doctor` 永遠唯讀。Update 不在作品處理中自動執行；資料 migration 前建立
可驗證備份，新版啟動失敗可回復上一個 runtime。移除程式與刪除作品資料是不同操作。

### 12.1 本機模型清單與換模型

程式只認「系列」，不認版本。每種工作（語音辨識、字幕對時、去背）在
`local_models/catalog.py` 的 `JOBS` 裡，把一個系列接到一支 worker；固定的版本、檔案、
大小與 SHA-256 全部放在 `local_models/catalog.json`。語言、取樣率、畫面大小這類會隨
版本改變的設定由 worker 讀模型自己的檔案，讀不懂就回報不支援，不猜。

- **同系列出下一代**：執行 `scripts/pin_model.py <接在哪一筆之後> <Hugging Face repo> --id … --name …`，
  它把版本與每個檔案的雜湊寫成清單的一筆，不必改程式。新一代需要較新的套件時，
  另外加一份 requirements 或 `--package`，舊的那份不能改。
- **舊的那幾筆要留著**：已經下載的電腦靠它繼續用，也靠它換回去。
- **不自動換**：清單有更新的模型時，電腦照常用原本的，只提示一次可以換。使用者按下
  「換新」或輸入 `clipen models upgrade` 才下載，過程中 Clipen 是關著的。
- **換之前先比**：新模型下載到旁邊、核對雜湊，再和現用的跑同一組樣本
  （`local_models/samples`，兩段短錄音與一張畫出來的圖）。沒有差不多好，或跑不起來，就刪掉新的、
  留在原本的，並且不再自己提示這一筆。
- **換回去**：舊模型留 14 天，期間換回不用下載；之後在啟動時清掉，仍可重新下載換回。
  磁碟上最多同時有兩個，不會越積越多。
- **舊作品不重算**：逐字稿、字幕對時與去背都記著是哪個模型做的，換模型後照樣沿用。
- **加一種新的工作**（例如聽音樂）：在 `JOBS` 加一項、清單加一筆，再寫它的 worker 與
  安裝步驟；`cutout_setup.py`、`cutout_worker.py` 是最短的範例。加完要在 `upgrade.py`
  的 `job_name`、`_install`、`_compare` 接上它自己的安裝與比對。

雲端 AI 的模型清單由各家 CLI 回報，不寫在程式裡。

## 13. 發布 Repo 邊界

可以發布：使用者導向 README、LICENSE、launcher、產品程式與測試、React source／dist、
API schema、migration、release manifest、公開驗證金鑰、產品架構、必要 system Skill
bundle、內建製作 Skill、`examples/skills` 範例 Skill、CI 與發行設定。

不得發布：個人開發 Skills、AGENTS／CLAUDE 指令、session probe、原生啟動實驗、PR／
branch 暫存、開發進度流水帳、本機 DB、素材、逐字稿、預覽、執行 log、benchmark
暫存、私人 signing key、provider credential、個人機器路徑、`.codex/config.toml` 與
`.mcp.json`。

Repo 首頁只說明產品、目前真實能力、安裝與回報方式，不放測試數量、內部原型、
實驗指令或 PR 進度。
