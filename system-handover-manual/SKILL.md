---
name: system-handover-manual
description: 為一個系統（IIS 網站、WinSW 背景服務、工作排程器的排程打包程式）產生「接手手冊」：單一檔案、可離線開啟的互動式 HTML，內含系統做什麼、架構與流程圖（可點擊）、日常巡檢、疑難排除（依症狀逐項排除、處理、找誰）、緊急操作（重啟、回滾、補跑）、接手檢核與聯絡升級路徑，讓其他同事在系統異常時能接手處理。事實（版本、服務、設定項目、端點、log 位置、排程參數）由腳本從專案抽出，不靠猜；業務與人員資訊由 Agent 訪談使用者補齊，補不齊的標「待補」，定稿檢查會擋下。只要使用者提到「接手手冊」「交接文件」「維運手冊」「系統使用手冊」「讓同事能接手」「異常處理手冊」「troubleshooting 手冊」「系統流程架構圖」「handover」，或要在部署前為專案產出手冊，就使用這個 skill。
---

# 接手手冊（system-handover-manual）

為**一個專案**產生**一份**互動式 HTML 手冊，目的只有一個：**系統異常時，不是原開發者的同事也能看懂系統在做什麼、判斷哪裡壞了、做安全的緊急處理，並知道該找誰。**

## 手冊給誰看

維運層級的接手人：看得懂系統、找得到故障點、會重啟與回滾、知道找誰。**不要求會改程式**；想深入的人另有「程式地圖」章節（模組與路由對應到檔案位置）。

## 產出什麼

單一 `.html`，內嵌 CSS／JS／SVG，不連外網，雙擊就能開（也能直接寄出或放進共用資料夾）。

| 章 | 內容 |
|---|---|
| 01 總覽 | 系統用途、使用者、停擺影響、上下游、三步快速判斷 |
| 02 架構與流程圖 | 可點擊的元件圖（點元件看狀態怎樣算正常、去哪看、相關的故障條目），並可用「症狀」反查會碰到哪些元件 |
| 03 關鍵流程 | 請求、登入、背景服務一輪、排程一輪、更新與回滾；步驟可對應到圖上的元件 |
| 04 目錄與設定 | 資料夾用途、`.env` 設定項目（機密不顯示值）、環境變數、網站端點 |
| 05 日常巡檢 | 每項附指令與「預期看到什麼」 |
| 06 疑難排除 | 依症狀搜尋 → 先確認 → 逐項排除可能原因（符合／不符合）→ 處理 → 不要做什麼 → 找誰 |
| 07 緊急操作 | 重啟、停用、回滾、補跑；每項標風險與驗證方式；含「收集故障資料包」 |
| 08 接手檢核與聯絡 | 接手人逐項勾選（存在瀏覽器）、聯絡與升級路徑 |
| 09 程式地圖與變更履歷 | 給想深入的人 |

## 工作流程

要**照順序**做。事實靠腳本抽、人的資訊靠訪談、定稿靠檢查，三者不要混。

### 1. 先問清楚兩件事

- **專案資料夾**在哪。
- **手冊要存到哪個資料夾**（輸出路徑是參數）。**不要**放進專案的 `deployment.json` 的 `include`、也不要隨版本包——手冊不是系統的一部分，存放位置由使用者決定。使用者沒指定時，預設輸出到「專案資料夾旁邊的 `handover-manuals/<系統名>/`」並告知。
- 工作用的中間檔（`facts.json`、`content.json`）建議放在輸出資料夾，之後改版要用。

### 2. 抽事實（機器做，唯讀，不執行專案程式）

```bash
python <skill 路徑>/scripts/extract_facts.py <專案資料夾> -o <輸出資料夾>/facts.json
```

會讀 `deployment.json`、`.env.example`、`requirements.lock`、`CHANGELOG.md`、原始碼（用 `ast`，不 import），以及排程打包專案的 `deploy/register_task.ps1` 與 `config.py`。輸出每一筆事實都帶 `source`（檔案:行號）；機密項目只留名稱、預設值留空；連線字串裡的密碼會遮蔽。結尾列出的「缺口」是機器抽不到、要人補的地方。

偵測到的系統型態（模組）會決定手冊內容：`web`、`auth`、`services`、`database`、`people`、`agent`、`heartbeat`、`job`。偵測錯了，到 `content.json` 的 `modules` 開關（見 `references/content-schema.md`）。

### 3. 建立 `content.json` 初稿

```bash
python <skill 路徑>/scripts/build_manual.py --facts <輸出資料夾>/facts.json --init-content <輸出資料夾>/content.json
```

初稿裡每個「待補」就是一個要人回答的問題。已存在的檔案不會被覆寫。

### 4. 訪談使用者，把答案填進 `content.json`

**這一步 Agent 不可以自己編。** 讀 `references/interview.md`，照裡面的題目分批問使用者（總覽、週期與期望、外部系統、聯絡人、專案特有的故障、業務流程）。規則：

- 一次問一個主題、幾題就好；先給「程式裡已經看到的線索」讓使用者確認或修正，不要叫人從零寫。
- 「不知道」「還沒決定」是合法答案：**留著「待補」**，不要用「N/A」「依實際情況」之類的話搪塞，也不要自己猜一個姓名、電話、窗口。
- 聯絡人要**真人姓名＋怎麼聯絡**。不適用的角色（例如系統沒有資料庫就沒有 DBA）直接移除，不要留著。
- **不要向使用者索取密碼、API Key、連線字串。** 手冊只需要知道「有哪些設定項目」與「是誰負責」，不需要值。
- 使用者回報過的故障案例（症狀、原因、怎麼處理）是最有價值的內容，請他一個一個講，整理成 `troubleshooting.add`（格式見 `references/content-schema.md`）。
- 需要在伺服器上才查得到的事實（例如排程的執行帳號），給使用者一條**唯讀**的指令，請有權限的人執行後貼回結果（遮掉機密）。

### 5. 建置

```bash
python <skill 路徑>/scripts/build_manual.py --facts <輸出資料夾>/facts.json --content <輸出資料夾>/content.json -o <輸出資料夾>/handover-manual.html
```

結尾會顯示「待補 N 處」。也可以直接 `--project <專案資料夾>` 取代 `--facts`（會現場抽事實）。

### 6. 檢查（定稿前必做）

```bash
python <skill 路徑>/scripts/check_manual.py <輸出資料夾>/handover-manual.html --facts <輸出資料夾>/facts.json
```

檢查項目：結構與離線、**「待補」是否為 0**、引用是否完整（疑難排除對應的緊急操作與元件）、沒有未代入的變數、**沒有機密外洩**、與程式現況是否一致（版本、服務、設定項目、端點）。草稿階段可加 `--allow-pending` 讓「待補」只警告。結束碼 1 表示不合格，要處理完再交付。

### 7. 交付時告訴使用者

- 手冊放在哪、對應哪個版本（`meta.version`）。
- 還剩哪些「待補」、誰能補（有的話就不該交付，除非使用者明確說先交草稿）。
- **手冊裡的 PowerShell 指令沒有在正式主機上跑過**（Agent 的環境不是 Windows Server）。請有權限的人在實際伺服器上逐條試過，**唯讀的指令先試**；寫入類（重啟、停用、補跑、回滾）一律標了風險，不要在正式環境首次演練。
- 之後**每次發版（版本號變了）要重新產生**：重跑第 2、5、6 步即可（`content.json` 沿用）。`check_manual.py --facts` 會在版本不一致時擋下。

## 必須遵守

1. **不編造。** 機器抽得到的用 `facts.json`；抽不到、也不是通用知識的，一律「待補」。不要憑經驗補姓名、電話、頻率、業務規則。
2. **機密不進手冊。** 腳本已遮蔽；Agent 自己寫進 `content.json` 的文字也不得含密碼、金鑰、帶密碼的連線字串。`check_manual.py` 會掃。
3. **每個指令都要有「預期看到什麼」，唯讀的優先。** 寫入或有風險的指令必須在 `risk` 說明後果、在 `verify` 說明怎麼確認成功。
4. **專案特有的內容寫進 `content.json`，不要為了單一專案去改 `assets/kb/*.json`。** 只有「對所有同型態系統都成立」的知識才改知識庫。
5. **不要手改產出的 HTML**。改 `content.json` 或知識庫後重新建置。
6. **一專案一份。** 不要把多個系統塞進同一份手冊。
7. **手冊不屬於部署包**，輸出路徑由使用者決定（見步驟 1）。
8. 視覺沿用 `anti-ai-slop-ui` 的 Style Seed（礦物紙面、玄武岩深色、群青／朱砂、無外部字型）。不要另外換成紫藍漸層或卡片海；要調整樣式請改 `assets/template/manual.html` 並跑該 skill 的兩支掃描腳本。

## 內建知識庫

`assets/kb/` 是各型態系統共通的疑難排除、緊急操作與流程，依偵測到的模組載入：

| 檔案 | 內容 |
|---|---|
| `web.json` | IIS 錯誤頁、網址 404、改了沒生效、很慢、功能 500 |
| `auth.json` | 403 未開通、Windows 登入視窗、SSO 沒自動登入、AD 登入失敗、被登出 |
| `services.json` | 服務停了、最後成功時間過期、停機後資料缺口 |
| `database.json` | permission denied、連不上、Migration 失敗、回滾後欄位不存在、很慢（給 DBA 的 SQL 只放「交給 DBA 執行」） |
| `people.json` | 選人 502、「查無此工號」、改了權限沒生效 |
| `agent.json` | 空回應、500 No static resource、401、429／5xx、SSL、回答不準 |
| `heartbeat.json` | 監測告警（過期、無法連線、503）、心跳巡檢與流程 |
| `job.json` | 排程沒跑、`0x1`／`0x2`／`0x8007052E`／`0x41301`／`0x41306`、exe 被擋、資料庫連不上、資料重複、補跑、更新與回滾 |
| `ops.json` | 日常巡檢、緊急操作（含故障資料包）、接手檢核、目錄與流程 |
| `arch.json` | 架構圖的元件、連線與角色 |
| `known-config.json` | 常見設定項目的說明與「改了要不要重啟」 |

知識庫條目的格式與寫法見 `references/content-schema.md` 的「疑難排除條目」。

## 檔案

```text
system-handover-manual/
├─ SKILL.md
├─ references/
│  ├─ interview.md          訪談題目（哪些只有人才知道、怎麼問、答案填到哪）
│  └─ content-schema.md     content.json 全部欄位、可用變數、疑難排除條目格式
├─ scripts/
│  ├─ extract_facts.py      從專案抽事實 → facts.json（唯讀、只用標準函式庫）
│  ├─ build_manual.py       facts + content + 知識庫 → 單檔 HTML
│  └─ check_manual.py       定稿檢查（待補、引用、機密、新鮮度、離線）
└─ assets/
   ├─ kb/                   內建知識庫（JSON）
   ├─ template/manual.html  手冊範本（樣式、圖、互動）
   ├─ sample/               範例：facts.json、content.json、handover-manual.html
   └─ tests/                自測（只用標準函式庫）
```

`assets/sample/handover-manual.html` 是用部署規範範例專案產生的完整手冊，可直接用瀏覽器打開，給使用者看長什麼樣子。

## 與其他 skill 的關係

- **python-iis-deploy-standard**：`deployment.json` 是主要的事實來源（名稱、版本、服務、資料庫、Migration 相容性）；手冊的目錄、環境變數與回滾說明依它的標準。
- **python-job-packaging**：排程工作沒有 `deployment.json`，改讀 `deploy/register_task.ps1`、`config.py`、`.env.example`；疑難排除依該規範的 FAQ。
- **service-heartbeat-contract**、**platform-people-access**、**internal-agent-integration**：偵測到對應的程式（心跳端點、員工資料表、Agent client）時，載入各自的疑難排除。
- **anti-ai-slop-ui**：手冊的視覺語言。

## 交付前檢查

- [ ] 事實由 `extract_facts.py` 產生，沒有手改 `facts.json`
- [ ] 訪談過使用者；沒有編造的姓名、聯絡方式、頻率或業務規則
- [ ] `check_manual.py --facts` 通過（待補 0、沒有機密、與版本一致）
- [ ] 手冊存放位置是使用者指定的，沒有放進部署包
- [ ] 已提醒使用者：PowerShell 指令要在實際伺服器上試過，唯讀的先試
- [ ] 已告知使用者：之後每次發版要重新產生
