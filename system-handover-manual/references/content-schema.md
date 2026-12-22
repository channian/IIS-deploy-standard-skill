# content.json 欄位說明

`content.json` 放**人才知道**的內容與**這個專案特有**的內容。沒寫到的地方，手冊會由事實（`facts.json`）與內建知識庫自動帶出。

- 檔案是 UTF-8 的 JSON；`_說明` 之類以底線開頭的欄位會被忽略。
- 值是字串的欄位，可以使用 `{{變數}}`（見下方「可用變數」）；建置時代入，未知的變數會變成「待補」。
- **「待補」是特殊字串**：只要手冊的內容裡還有它，手冊上就會出現醒目的「還有 N 處待補」，`check_manual.py` 也不讓定稿。不知道就留著「待補」，**不要**寫「N/A」「依實際情況」。
- 以 `{add, override, remove}` 修改清單的欄位：`add` 新增項目、`override` 以編號為鍵、只覆寫有寫的欄位、`remove` 列出要移除的編號。

## 頂層欄位

| 欄位 | 型別 | 說明 |
|---|---|---|
| `schema` | 數字 | 固定 `1` |
| `modules` | 物件 | 開關模組，例如 `{"agent": true, "heartbeat": false}`。可用：`web` `auth` `services` `database` `people` `agent` `heartbeat` `job`。預設依 `facts.json` 偵測 |
| `overview` | 物件 | 系統總覽，見下 |
| `variables` | 物件 | 自訂或覆寫變數，見「可用變數」 |
| `config` | 物件 | 設定項目的說明，見下 |
| `contacts` | 清單 | 聯絡人，見下 |
| `architecture` | 物件 | 修改架構圖，見下 |
| `flows` | 清單或 `{add,override,remove}` | 關鍵流程 |
| `troubleshooting` | `{add,override,remove}` | 專案特有的疑難排除 |
| `routine` | 清單或 `{add,override,remove}` | 日常巡檢項目 |
| `ops` | 清單或 `{add,override,remove}` | 緊急操作 |
| `checklist` | `{add:[…]}` 或清單 | 接手檢核表（群組） |
| `endpoints` | `{override,add}` | 網站端點的說明 |
| `identity` | 物件 | 「系統資料」表的列：`{"欄位名": "值"}` 覆寫或新增，值 `null` 移除。沒有 `deployment.json` 的專案（例如自行封裝的 WinSW 服務）用它補版本、型態、部署方式 |
| `dirs` | 清單 | 「目錄與設定」的目錄列，每項 `{path, meaning, rw}`，接在內建目錄後面（不依部署標準目錄結構的專案用） |
| `quick` | 清單或 `{add}` | 總覽的「三步快速判斷」：清單整個取代，`add` 接在後面；每項 `{t, c, why}` |
| `sample`、`sampleNote` | 布林、字串 | 標示為範例手冊（正式手冊不要用） |

## overview

```json
"overview": {
  "purpose": "一句話：這個系統替誰做什麼事",
  "users": "誰在用、大約多少人、哪個部門",
  "impact": "停擺時誰受影響、影響多大、能容忍停多久",
  "upstream": "資料或請求從哪裡來",
  "downstream": "結果交給誰／哪個系統",
  "notes": ["只有老手才知道的陷阱，例如「每月 1 日結帳時不要重啟」"]
}
```

五個欄位沒填就是「待補」。`notes` 可以是空清單。

## variables

覆寫或新增變數。值一律當字串。常用的：

| 變數 | 用途 |
|---|---|
| `interval` | 背景服務「最後成功時間在多久內算正常」，例如 `"最後成功時間距現在不超過 3 分鐘（程式每 60 秒一輪）。"` |
| `runas` | 排程工作的執行帳號（排程打包專案；伺服器上用 `(Get-ScheduledTask -TaskName '<排程名>').Principal.UserId` 查） |
| `rollback` | 排程工作緊急回滾時，怎麼把資料切回舊做法（依專案交付文件；沒有舊做法就寫「沒有舊做法」） |
| `host_hint` | 手冊上方「主機」欄位的預設值，例如 `app01.corp.local`；留空則由接手人自己填 |
| `root`、`logdir`、`datadir`、`configfile` | 專案目錄與標準不同時才覆寫 |
| `taskname`、`envprefix`、`programdata` | 排程打包專案：抽不到時手動指定排程名稱、環境變數前綴、`C:\ProgramData\` 底下的資料夾名 |

## config

設定項目（`.env.example` 的每個鍵）的說明。內建知識庫已涵蓋常見項目；沒涵蓋、又沒有註解的項目會列在 `facts.json` 的 `gaps`，請補：

```json
"config": {
  "REPORT_HOUR": { "desc": "每天幾點產生日報（0–23）。", "restart": "是" }
}
```

`restart` 是「改了要不要重啟」，網站與服務預設「是」，排程工作預設「否，下次排程執行時生效」。**不要**放值，尤其是機密。

## contacts

內建角色的編號：`dev`（開發）、`biz`（業務窗口）、`infra`（伺服器／IIS）、`dba`、`ad`、`up`（上下游與平台窗口）。依系統型態出現。以編號覆蓋或新增：

```json
"contacts": [
  { "id": "dev", "name": "王小明（資訊部）", "how": "分機 1234／Teams：wang.xm", "when": "程式錯誤、需要改程式" },
  { "id": "mes", "role": "MES 窗口", "name": "李大華", "how": "分機 5678", "when": "工單資料沒進來" }
]
```

- 要**真人姓名＋怎麼聯絡**。不適用的內建角色（例如這個系統其實沒有人負責 AD）用 `{ "id": "ad", "remove": true }` 移除，不要留著「待補」。
- 疑難排除的「找誰」會引用這些編號；被移除或本來就沒有對應聯絡人的角色，會自動改指向 `up`（有的話）或 `dev`。

## architecture

```json
"architecture": {
  "remove": ["ext-source"],
  "override": { "web": { "desc": "…補充這個網站特有的說明…" } },
  "nodes": [
    { "id": "mes", "role": "external", "layer": 3, "label": "MES", "sub": "工單系統",
      "desc": "每 5 分鐘由背景服務取得新工單。",
      "ok": ["能連線，回傳工單清單。"], "bad": ["逾時或 401。"],
      "where": [ { "k": "窗口", "v": "李大華（分機 5678）" } ] }
  ],
  "edges": [ { "from": "svc-my-worker", "to": "mes", "label": "取得工單" } ]
}
```

- `layer`：`0` 入口與觸發、`1` 本系統程式、`2` 資料與狀態、`3` 外部依賴。
- `role`：`user` `iis` `web` `service` `scheduler` `job` `db` `shared` `ad` `external` `agent` `monitor`（決定圖示與顏色，也用來把疑難排除對應到元件）。
- 背景服務的節點編號是 `svc-<服務名>`；排程工作是 `scheduler`、`job`、`jobfiles`、`jobdb`。
- `pending: true` 的節點以虛線顯示，表示內容還要人補。
- 連線的 `label` 請控制在六個字以內。

## flows

```json
"flows": { "add": [
  { "id": "flow-business", "title": "工單資料怎麼流動",
    "summary": "一句話說明這條流程。",
    "steps": [
      { "from": "svc-my-worker", "to": "mes",  "t": "每 5 分鐘向 MES 取得新工單。" },
      { "from": "svc-my-worker", "to": "db",   "t": "寫入工單資料表；已存在的工單略過（可重複執行）。" }
    ] }
] }
```

`from`／`to` 是節點編號，空字串表示不在圖上（例如「開發在建置機打包」）。初稿會給一個 `flow-business` 範本：把它改成真的流程。

## troubleshooting.add（專案特有的疑難排除條目）

```json
{
  "id": "mes-no-order",
  "title": "工單沒有進來",
  "symptom": "現場回報最新工單沒有出現在畫面上，超過 10 分鐘。",
  "kw": ["工單", "MES", "沒進來", "同步"],
  "sev": "high",
  "touch": ["service", "external"],
  "first": [
    { "t": "先看背景服務最後成功時間。", "c": "Get-Content '{{datadir}}\\{{statusfile}}'" }
  ],
  "causes": [
    {
      "id": "mes-down",
      "t": "MES 沒有回應",
      "p": "高",
      "sig": "log 出現 MES 連線逾時；其他系統也抓不到工單。",
      "chk": { "t": "測 MES 的連接埠。", "c": "Test-NetConnection -ComputerName '<MES 主機>' -Port 443" },
      "fix": [ { "t": "通知 MES 窗口，等對方恢復後服務會在下一輪自動補上。" } ],
      "own": "up",
      "avoid": "不要重啟服務碰運氣；對方沒恢復前重啟沒有用。",
      "verify": "最後成功時間更新，畫面出現新工單。"
    }
  ],
  "esc": "兩項都不符合：先「收集故障資料包」，再聯絡開發。"
}
```

| 欄位 | 說明 |
|---|---|
| `id` | 唯一編號（小寫、連字號）；不要和內建的重複 |
| `title`、`symptom` | 標題是接手人會搜尋的說法；症狀寫「使用者看到什麼」 |
| `kw` | 搜尋關鍵字（錯誤碼、使用者的說法、英文訊息） |
| `sev` | `high`（整站或整個功能停擺）、`mid`、`low` |
| `touch` | 涉及的元件角色（見 architecture 的 `role`）；用來在圖上高亮與反查 |
| `nodes` | 另外指定的節點編號（選填） |
| `first` | 一開始先確認的 1–3 步，`c` 是指令（選填） |
| `causes` | 依可能性排序。`p` 高／中／低；`sig` 這個原因的徵兆；`chk` 怎麼確認（`t` 說明、`c` 指令）；`fix` 處理步驟；`own` 誰處理；`avoid` 不要做的事；`verify` 怎麼確認好了；`ref` 引用的緊急操作編號 |
| `own` | `self` 自行處理、`dev`、`dba`、`ad`、`infra`、`biz`、`up`（上下游與平台窗口） |
| `esc` | 都不符合時怎麼升級 |
| `when` | 只在特定模組出現（選填，內建知識庫用，例如 `["database"]`） |

寫法原則：

- 每個原因都要有**可驗證的徵兆**與**確認方法**，不要只寫「可能是網路問題」。
- **確認用的指令一律唯讀**；有風險的處理要在 `fix` 或 `avoid` 講清楚後果。
- 涉及資料庫權限、帳號鎖定等不是接手人該動的事：`own` 指向對的人，`fix` 寫「把什麼交給誰」，並在 `avoid` 寫「不要自己授權／改密碼」。
- 指令裡**不要出現密碼或金鑰**；查設定用「只列出項目名稱」或遮蔽密碼的寫法（內建知識庫有範例）。

## routine（日常巡檢）／ops（緊急操作）

```json
"routine": { "add": [
  { "id": "r-orders", "title": "今天的工單數量合理",
    "cmd": "…唯讀的指令…", "expect": "預期看到什麼" }
] },
"ops": { "add": [
  { "id": "ops-resync", "title": "重新同步昨天的工單",
    "use": "什麼情形下用",
    "steps": [ { "t": "步驟說明", "c": "指令（選填）" } ],
    "risk": "做了會怎樣、可能的後果",
    "verify": "怎麼確認成功" }
] }
```

`ops` 的 `id` 要以 `ops-` 開頭較好辨認；疑難排除的 `ref` 引用它。

## checklist

```json
"checklist": { "add": [
  { "group": "這個系統特有的", "items": [ { "id": "c-mes", "t": "我知道 MES 窗口是誰，並且試著聯絡過" } ] }
] }
```

## endpoints

```json
"endpoints": {
  "override": { "/api/orders": { "desc": "查詢工單", "auth": "需要登入" } },
  "add": [ { "method": "GET", "path": "/myapp/api/heartbeat", "desc": "心跳", "auth": "免登入", "source": "手動補充" } ]
}
```

`override` 的鍵是不含系統前綴的路徑。端點本身由程式碼掃描得出。

## 可用變數

建置時代入（`facts.json`＋`variables`）：

| 變數 | 內容 |
|---|---|
| `{{app}}` `{{display}}` `{{version}}` `{{prefix}}` | 系統名稱、顯示名稱、版本、網址子路徑（`/<系統名>`） |
| `{{root}}` `{{logdir}}` `{{datadir}}` `{{configfile}}` | 伺服器目錄、log、資料、設定檔（排程打包專案指向 `D:\Jobs\<app>`、`C:\ProgramData\<App>\logs`、`.env`） |
| `{{weblog}}` `{{svclog}}` `{{statusfile}}` | 網站 log、背景服務 log、狀態檔檔名 |
| `{{webfw}}` `{{webserver}}` `{{entry}}` `{{rbac}}` | 網站框架、伺服器、進入點、權限模型 |
| `{{dbname}}` `{{schema}}` `{{dbprefix}}` `{{migration}}` | 資料庫、Schema、角色前綴、本版 Migration 相容性說明 |
| `{{catchup}}` `{{dedup}}` `{{stoptimeout}}` `{{interval}}` | 服務的補資料策略、去重策略、停止等待秒數、正常的最後成功時間範圍 |
| `{{heartbeat}}` | 心跳端點完整路徑（含系統前綴） |
| `{{taskname}}` `{{schedule}}` `{{timelimit}}` `{{runas}}` | 排程名稱、頻率、單次上限（分鐘）、執行帳號 |
| `{{jobroot}}` `{{jobexe}}` `{{jobenv}}` `{{joblog}}` `{{envprefix}}` `{{programdata}}` `{{jobdb}}` `{{jobdbkey}}` | 排程程式的安裝目錄、exe、`.env`、日誌檔名、環境變數前綴、ProgramData 資料夾、資料庫種類與連線設定鍵 |
| `{{rollback}}` | 排程工作回滾說明（`variables.rollback`） |
| `{{bundle}}` | 「收集故障資料包」的整段 PowerShell |
| `{{svc.id}}` `{{svc.args}}` `{{svc.restart}}` `{{svc.stop}}` `{{svc.log}}` | 只在「每個背景服務各一個節點」的描述裡可用 |

由瀏覽器即時代入（手冊上方的欄位，接手人自己填，存在自己的瀏覽器）：

| 變數 | 內容 |
|---|---|
| `{{host}}` | 伺服器主機名稱 |
| `{{service}}` | 目前要操作的背景服務名稱 |

## 檢查

改完 `content.json` 就重新建置，並跑 `check_manual.py`；要求「待補 0、沒有機密、引用完整、與版本一致」才算定稿。
