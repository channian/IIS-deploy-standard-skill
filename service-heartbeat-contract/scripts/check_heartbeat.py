#!/usr/bin/env python3
"""服務心跳 API 約定檢查（只用標準函式庫）。

用法：
  check_heartbeat.py <網址> [--map status=路徑 version=路徑 lastSuccess=路徑 ...] [--timeout 秒]
  check_heartbeat.py --static <專案資料夾>

--map 的路徑支援巢狀，例如 data.state。沒指定時會依常見名稱自動尋找。
結束碼：0 沒有不合格項目；1 有不合格項目；2 用法錯誤。
"""
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

FAIL, WARN, INFO, PASS = "不合格", "警告", "提示", "通過"

ALIASES = {
    "status": ["status", "state", "health", "healthStatus", "result"],
    "version": ["version", "app_version", "appVersion", "ver", "release"],
    "lastSuccess": ["lastSuccess", "last_success", "lastSuccessAt", "last_success_at", "lastOk", "last_ok",
                    "lastSuccessTime", "last_success_time", "lastRun", "last_run", "last_heartbeat", "lastHeartbeat"],
}
OK_VALUES = {"ok", "up", "healthy", "running", "success", "normal", "alive", "good", "true", "pass"}
DEGRADED_VALUES = {"degraded", "warning", "warn", "partial", "slow", "stale"}
ERROR_VALUES = {"error", "down", "fail", "failed", "unhealthy", "critical", "stopped", "dead", "false"}

SENSITIVE_KEY = re.compile(r"(password|passwd|pwd|secret|token|api[_-]?key|dsn|connection|conn[_-]?str|database[_-]?url|"
                           r"db[_-]?url|host(name)?$|server$|path$|dir$|directory$|username$|user$)", re.I)
SENSITIVE_VALUE = [
    (re.compile(r"[a-z][a-z0-9+.-]*://[^/\s:@]+:[^/\s@]+@", re.I), "含帳號密碼的連線字串"),
    (re.compile(r"(password|pwd|passwd|secret|token)\s*[=:]\s*\S+", re.I), "含密碼或金鑰的字串"),
    (re.compile(r"\b[A-Za-z]:\\[^\s\"']+"), "Windows 檔案路徑"),
    (re.compile(r"\\\\[\w.-]+\\"), "UNC 網路路徑"),
    (re.compile(r"Traceback \(most recent call last\)|\bFile \".+\", line \d+"), "例外堆疊"),
]


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, rule, message):
        self.items.append((level, rule, message))

    @property
    def failed(self):
        return any(level == FAIL for level, _, _ in self.items)

    def print(self):
        for level in (FAIL, WARN, INFO, PASS):
            rows = [(r, m) for lv, r, m in self.items if lv == level]
            if rows:
                print(f"\n── {level}（{len(rows)}）")
                for rule, message in rows:
                    print(f"{rule}  {message}")
        print()
        print("結果：有不合格項目" if self.failed else "結果：沒有不合格項目")


def dig(data, path):
    """依 a.b.c 取值；找不到回傳 (False, None)。"""
    current = data
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return False, None
    return True, current


def find_field(data, name, mapping):
    if name in mapping:
        found, value = dig(data, mapping[name])
        return (mapping[name], value) if found else (None, None)
    lowered = {k.lower(): k for k in data} if isinstance(data, dict) else {}
    for alias in ALIASES[name]:
        key = lowered.get(alias.lower())
        if key is not None:
            return key, data[key]
    return None, None


def parse_iso(text):
    if not isinstance(text, str):
        return None, "不是字串"
    value = text.strip()
    if value.endswith(("Z", "z")):
        value = value[:-1] + "+00:00"
    value = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", value)        # +0800 → +08:00
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None, "不是 ISO 8601 格式"
    if parsed.tzinfo is None:
        return None, "沒有時區"
    return parsed, None


def walk(data, prefix=""):
    if isinstance(data, dict):
        for key, value in data.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            yield path, str(key), value
            yield from walk(value, path)
    elif isinstance(data, list):
        for index, value in enumerate(data):
            yield from walk(value, f"{prefix}[{index}]")


def check_leaks(data, report):
    status_words = OK_VALUES | DEGRADED_VALUES | ERROR_VALUES
    leaks, suspects = [], []
    for path, key, value in walk(data):
        if not isinstance(value, str):
            continue
        if SENSITIVE_KEY.search(key) and value.strip() and value.strip().lower() not in status_words:
            suspects.append(f"欄位 {path} 的名稱像是敏感資訊（值為字串）")
        for pattern, label in SENSITIVE_VALUE:
            if pattern.search(value):
                leaks.append(f"欄位 {path} 的內容含有{label}")
                break
    for item in leaks:
        report.add(FAIL, "HB-07", item + "；心跳不可洩漏連線、主機、金鑰、路徑")
    for item in suspects:
        report.add(WARN, "HB-07", item + "；確認不是主機名稱、帳號、路徑或金鑰")
    if not leaks and not suspects:
        report.add(PASS, "HB-07", "沒有發現敏感欄位或內容")


def probe(url, timeout, mapping):
    report = Report()
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "heartbeat-check/1"})

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(NoRedirect)
    started = time.monotonic()
    status_code, body, error = None, b"", None
    try:
        with opener.open(request, timeout=max(timeout, 10)) as response:
            status_code, body = response.status, response.read(1_000_000)
    except urllib.error.HTTPError as exc:
        status_code = exc.code
        try:
            body = exc.read(1_000_000)
        except Exception:
            body = b""
    except Exception as exc:                                       # 連線失敗、逾時
        error = f"{type(exc).__name__}: {exc}"
    elapsed = time.monotonic() - started

    if error:
        report.add(FAIL, "HB-02", f"呼叫失敗（{error}）；請確認程式已啟動、網址與埠號正確")
        return report

    if status_code in (301, 302, 303, 307, 308, 401, 403):
        report.add(FAIL, "HB-01", f"HTTP {status_code}：需要登入或被轉址；心跳必須免 token、免登入")
        return report
    report.add(PASS, "HB-01", f"未帶任何憑證即可呼叫（HTTP {status_code}）")

    if elapsed > 2:
        report.add(WARN, "HB-03", f"回應 {elapsed:.2f} 秒，超過 2 秒；確認端點只讀快取、沒有做重查詢（單次取樣，僅供參考）")
    else:
        report.add(PASS, "HB-03", f"回應 {elapsed:.2f} 秒")

    if status_code not in (200, 503):
        report.add(FAIL, "HB-02", f"HTTP {status_code}；只接受 200（正常或自報異常）或 503（自報異常）")
    try:
        data = json.loads(body.decode("utf-8-sig"))
    except Exception:
        report.add(FAIL, "HB-02", "回應不是 JSON")
        return report
    if not isinstance(data, dict):
        report.add(FAIL, "HB-02", "回應不是 JSON 物件")
        return report
    if status_code in (200, 503):
        report.add(PASS, "HB-02", f"HTTP {status_code}，回應為 JSON 物件")

    # HB-04 狀態
    key, value = find_field(data, "status", mapping)
    normalized = None
    if key is None:
        report.add(FAIL, "HB-04", "找不到狀態欄位；用 --map status=欄位路徑 指定")
    else:
        text = str(value).strip().lower()
        if text in OK_VALUES:
            normalized = "ok"
        elif text in DEGRADED_VALUES:
            normalized = "degraded"
        elif text in ERROR_VALUES:
            normalized = "error"
        if normalized is None:
            report.add(FAIL, "HB-04", f"{key} = {value!r} 無法對應到 ok／degraded／error；請在 CIMSENTRY 對應表中說明各值的意思")
        else:
            report.add(PASS, "HB-04", f"{key} = {value!r}，對應為 {normalized}")
            if status_code == 503 and normalized == "ok":
                report.add(WARN, "HB-04", "HTTP 503 但狀態是 ok，兩者不一致")

    # HB-05 版本
    key, value = find_field(data, "version", mapping)
    if key is None or value in (None, ""):
        report.add(FAIL, "HB-05", "找不到版本欄位或值為空；用 --map version=欄位路徑 指定")
    else:
        report.add(PASS, "HB-05", f"{key} = {value!r}")

    # HB-06 最後成功時間
    key, value = find_field(data, "lastSuccess", mapping)
    last_success = None
    if key is None:
        report.add(FAIL, "HB-06", "找不到最後成功時間欄位；用 --map lastSuccess=欄位路徑 指定")
    elif value is None:
        report.add(PASS, "HB-06", f"{key} = null（從未成功）")
    else:
        last_success, problem = parse_iso(value)
        if problem:
            report.add(FAIL, "HB-06", f"{key} = {value!r}：{problem}；要用帶時區的 ISO 8601，例如 2026-11-28T00:40:00+08:00")
        else:
            report.add(PASS, "HB-06", f"{key} = {value!r}")

    check_leaks(data, report)

    # HB-08 建議項目
    for name in ("application", "checkedAt", "expectedIntervalSeconds", "details"):
        if name not in data:
            report.add(INFO, "HB-08", f"沒有 {name}（建議項目）")
    interval = data.get("expectedIntervalSeconds")
    if "expectedIntervalSeconds" in data and not (isinstance(interval, (int, float)) and not isinstance(interval, bool) and interval > 0):
        report.add(WARN, "HB-08", f"expectedIntervalSeconds = {interval!r} 應為正數（秒）")
    elif last_success is not None and isinstance(interval, (int, float)):
        age = datetime.now(timezone.utc) - last_success.astimezone(timezone.utc)
        if age > timedelta(seconds=interval * 3):
            report.add(WARN, "HB-08", f"最後成功距今 {int(age.total_seconds())} 秒，超過預期間隔 {interval} 秒的 3 倍；CIMSENTRY 會判定過期")
    if "checkedAt" in data:
        _, problem = parse_iso(data["checkedAt"])
        if problem:
            report.add(WARN, "HB-08", f"checkedAt {problem}")
    return report


ROUTE = re.compile(r"""(?:@\w+\.(?:get|route|api_route)|\.add_url_rule|path|re_path|add_api_route)\s*\(\s*["']([^"']*(?<![a-z])(?:heartbeat|health|alive|ping|status)(?![a-z])[^"']*)["']""", re.I)
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "dist", "build", ".claude"}


def handler_text(lines, start):
    """取出路由下方到該處理函式結束為止的文字（含夾在中間的其他裝飾器），最多 25 行。"""
    collected, seen_def = [], False
    for line in lines[start: start + 25]:
        if re.match(r"(async\s+)?def\s", line):
            seen_def = True
        elif seen_def and line.strip() and not line[0].isspace():
            break
        elif not seen_def and line.startswith("@") and ROUTE.search(line):
            break                                   # 下一個路由的裝飾器，前一個處理函式沒有 def 就結束
        collected.append(line)
    return "\n".join(collected)


def static_scan(root):
    report = Report()
    base = Path(root)
    if not base.is_dir():
        print(f"找不到資料夾 {root}")
        sys.exit(2)
    routes, leaks = [], []
    for path in base.rglob("*.py"):
        if any(part in SKIP_DIRS for part in path.parts) or "tests" in path.parts:
            continue
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        relative = path.relative_to(base).as_posix()
        for number, line in enumerate(lines, 1):
            match = ROUTE.search(line)
            if match:
                routes.append((relative, number, match.group(1), handler_text(lines, number)))
    heartbeat_like = [r for r in routes if re.search(r"(?<![a-z])(heartbeat|alive|status)(?![a-z])", r[2], re.I)]
    if not heartbeat_like:
        report.add(WARN, "HB-02", "沒有找到名稱含 heartbeat／alive／status 的路由；若心跳 API 用別的路徑，請以實際網址做動態檢查")
    for relative, number, route, following in routes:
        report.add(INFO, "HB-02", f"{relative}:{number}  路由 {route}")
        if re.search(r"login_required|Depends\(\s*(get_current_user|require_|verify_)|require_role|@jwt_required|current_user", following):
            report.add(WARN, "HB-01", f"{relative}:{number}  路由 {route} 附近有登入或權限檢查，心跳必須免登入")
        if re.search(r"password|secret|connection_string|DATABASE_URL|dsn", following, re.I):
            report.add(WARN, "HB-07", f"{relative}:{number}  路由 {route} 附近出現可能洩漏的內容，請人工確認")
    if not routes:
        report.add(INFO, "HB-02", "沒有找到任何 health／heartbeat／status 路由（可能是只有背景服務的專案）")
    return report


def main(argv):
    args = argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    if args[0] == "--static":
        if len(args) < 2:
            print(__doc__)
            return 2
        report = static_scan(args[1])
        print(f"===== 心跳約定靜態檢查：{args[1]} =====")
        report.print()
        return 1 if report.failed else 0
    url, timeout, mapping, index = args[0], 5.0, {}, 1
    while index < len(args):
        if args[index] == "--timeout" and index + 1 < len(args):
            timeout = float(args[index + 1])
            index += 2
        elif args[index] == "--map":
            index += 1
            while index < len(args) and not args[index].startswith("--"):
                if "=" not in args[index]:
                    print(f"--map 的格式是 名稱=路徑，收到 {args[index]!r}")
                    return 2
                name, path = args[index].split("=", 1)
                if name not in ALIASES:
                    print(f"--map 只能指定 {'、'.join(ALIASES)}，收到 {name!r}")
                    return 2
                mapping[name] = path
                index += 1
        else:
            print(f"無法辨識的參數 {args[index]!r}")
            return 2
    print(f"===== 心跳約定檢查：{url} =====")
    report = probe(url, timeout, mapping)
    report.print()
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
