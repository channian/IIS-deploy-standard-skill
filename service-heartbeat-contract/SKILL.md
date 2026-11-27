---
name: service-heartbeat-contract
description: 部門「服務心跳 API」約定（給 CIMSENTRY 服務監測系統呼叫）：規定心跳端點的行為與語意（免 token、能判斷死活、status／version／lastSuccess、2 秒內回應、不洩漏資訊、唯讀），欄位名稱可彈性，靠 CIMSENTRY 設定對應。只要是在新增、檢查或修改網站或常駐背景服務的「心跳」「heartbeat」「/api/heartbeat」「健康回報」「lastSuccess」「讓 CIMSENTRY 監測」「服務監測」，或要確認某個系統的心跳 API 是否符合約定時，都要使用這個 skill——即使使用者沒有說出約定的名稱。
---

# 服務心跳 API 約定

CIMSENTRY 會依使用者填入的網址呼叫每個系統的心跳 API，判斷系統是否活著、有沒有在持續工作。各系統原本就有心跳 API，格式可以略有不同，所以這份約定**只規定語意與行為，不規定欄位名稱與路徑**。系統只要語意對得上，就算符合，不需要為了統一而改名。

與 `python-iis-deploy-standard` 的關係：`/health`、`/version` 照部署標準維持簡單回應，不動它；心跳是另一個端點，提供「最後成功時間」等監測資訊。

## 約定內容

### 必要（HB-01 到 HB-07）

| 編號 | 要求 | 不符合時 |
|---|---|---|
| HB-01 | **免 token 的 `GET`**：不需登入、SSO、Cookie，也不放在權限檢查之後。401、403、轉址到登入頁都不合格 | 不合格 |
| HB-02 | **回應 JSON 物件**。HTTP 200，或系統判斷自己異常時回 503，兩種都接受。程序無法回應或逾時，由 CIMSENTRY 視為異常 | 不合格 |
| HB-03 | **2 秒內回應**。不在這個端點做重查詢，用快取的狀態 | 超過 2 秒警告 |
| HB-04 | 有**目前狀態**，值可對應到 `ok`、`degraded`、`error` | 不合格 |
| HB-05 | 有**版本** | 不合格 |
| HB-06 | 有**最後成功時間**：ISO 8601 且**帶時區**（例如 `2026-11-28T00:40:00+08:00`）；從未成功則為 `null`。沒有時區的時間不合格 | 不合格 |
| HB-07 | **不洩漏資訊**：不放資料庫連線字串、主機名稱、密碼、金鑰、內部檔案路徑 | 不合格 |

「最後成功」的定義由系統自己決定，但要有意義：Collector 是最後一次成功寫入資料庫；排程類是最後一次完整執行成功；網站則是最近一次內部檢查通過。

### 建議（HB-08，缺少只提示）

| 欄位 | 用途 |
|---|---|
| `application` | 系統名稱 |
| `checkedAt` | 回應當下的伺服器時間（帶時區），用來發現主機時間差 |
| `expectedIntervalSeconds` | 預期多久成功一次；CIMSENTRY 比對 `lastSuccess` 自動判斷「多久沒成功算過期」。沒宣告時由 CIMSENTRY 手動設定閾值 |
| `details` | 子項目狀態（資料庫、OPC 連線、佇列積壓量）。轉拋類建議放落後量，意思是資料比來源慢多久 |

### 範例回應

```json
{
  "application": "kepware-collector",
  "status": "ok",
  "version": "1.4.0",
  "lastSuccess": "2026-11-28T00:39:41+08:00",
  "checkedAt": "2026-11-28T00:40:02+08:00",
  "expectedIntervalSeconds": 60,
  "details": { "database": "ok", "opcSession": "ok", "lagSeconds": 3 }
}
```

## 路徑與位置

- 路徑不強制。網站建議放在 `/<系統名稱>/api/heartbeat`（要帶 `URL_PREFIX`）。
- **只有背景服務、沒有網站的系統**：服務若已經自己開了 HTTP 埠，在該系統文件與 CIMSENTRY 設定中記錄網址與埠號。部署標準的 `deployment.json` 沒有這個欄位，這點屬於待提給標準維護者的項目，不要自行在宣告檔加欄位。
- 網站加背景服務的系統：背景服務照部署標準寫 `APP_DATA_DIR\worker-status.json`，網站的心跳端點讀這個檔案再回傳，不要讓網站自己去查工作結果。

## 工作流程（每個系統）

1. **先找現有的心跳 API**，不要重寫。找不到才新增。
2. **逐條對照約定**，把現有欄位對應到 `status`、`version`、`lastSuccess`。語意對得上就不改名稱。
3. **跑檢查腳本**（見下）。把「不合格」處理完，警告視情況處理。
4. **產出給 CIMSENTRY 的對應表**：網址、方法、`status`／`version`／`lastSuccess` 各自的欄位路徑（例如 `data.state`）、狀態值如何對應、預期間隔。使用者會把它填進 CIMSENTRY。
5. 修改前先跟使用者確認，不要一次重寫整個端點。

## 檢查腳本

只用 Python 標準函式庫，不需要安裝套件：

```bash
# 對執行中的心跳 API 做實際檢查（欄位名稱不同時用 --map 指定，支援 a.b 的巢狀路徑）
python <skill 路徑>/scripts/check_heartbeat.py http://localhost:8000/myapp/api/heartbeat
python <skill 路徑>/scripts/check_heartbeat.py <網址> --map status=data.state version=data.ver lastSuccess=data.last_ok

# 靜態找出專案裡的心跳路由與可疑的洩漏欄位（不需要啟動程式）
python <skill 路徑>/scripts/check_heartbeat.py --static <專案資料夾>
```

結束碼 0 表示沒有不合格項目，1 表示有。實際檢查需要先啟動程式（開發機即可）。腳本只做單次取樣，所以回應時間只會警告，不會判為不合格。

## 實作範例

### 網站（Flask，狀態來自背景服務的狀態檔）

```python
@bp.get("/api/heartbeat")          # 不要加登入檢查，也不要掛在 /auth 底下
def heartbeat():
    state = _read_worker_status()  # 讀 APP_DATA_DIR 的 worker-status.json，失敗時回 None，不要拋例外
    ok = state is not None
    body = {
        "application": config.APP_NAME,
        "status": "ok" if ok else "degraded",
        "version": config.APP_VERSION,
        "lastSuccess": state.get("last_success") if ok else None,
        "checkedAt": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "expectedIntervalSeconds": 60,
    }
    return jsonify(body), 200
```

### 注意事項

- 心跳路由要排除在登入中介層、CSRF 檢查、角色檢查之外；排除後仍要確認它**只讀**。
- 不要在請求裡連資料庫或呼叫外部系統；由背景工作定期更新狀態，端點只讀快取。
- 時間一律帶時區輸出；Windows 上用 `datetime.now(timezone.utc).astimezone()`。
- 錯誤回應不要帶例外訊息或堆疊，避免洩漏路徑與連線資訊（HB-07）。
- 常駐服務要保留真正的「最後成功」：失敗時不要更新它，CIMSENTRY 才看得出停滯。
