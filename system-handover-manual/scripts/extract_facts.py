#!/usr/bin/env python3
"""extract_facts.py — 從專案抽出「接手手冊」需要的事實。

只用 Python 標準函式庫；只讀檔、不執行專案程式、不連網。
輸出 facts.json：手冊裡「能從專案推得」的部分都以它為準，每一項都帶 source（檔案:行），
讓讀手冊的人可以回頭驗證。推不出來的不猜，列在 gaps，由人在 content.json 補。

用法：
    python extract_facts.py <專案資料夾> -o facts.json
"""
import argparse
import ast
import datetime
import json
import os
import re
import sys

SCHEMA = 1
SKIP_DIRS = {".git", ".venv", "venv", "env", "node_modules", "__pycache__", "dist", "build",
             ".pytest_cache", ".mypy_cache", ".idea", ".vscode", "site-packages"}
SECRET_RE = re.compile(r"(SECRET|PASSWORD|PASSWD|PWD|TOKEN|API_?KEY|PRIVATE|CREDENTIAL)", re.I)
URL_CRED_RE = re.compile(r"(://[^:/@\s]+:)([^@\s]+)(@)")
HTTP_METHODS = {"get", "post", "put", "delete", "patch", "route", "head", "options"}
GUARD_WORDS = ("login", "auth", "role", "require", "permission", "protected")
KNOWN_PACKAGES = {
    "flask", "fastapi", "django", "starlette", "waitress", "uvicorn", "gunicorn", "sqlalchemy", "alembic",
    "psycopg", "psycopg2", "psycopg2-binary", "pyodbc", "oracledb", "cx-oracle", "ldap3", "requests", "httpx",
    "apscheduler", "celery", "pywin32", "pandas", "openpyxl", "pillow", "pydantic", "nuitka",
}


def read_text(path):
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def rel(root, path):
    return os.path.relpath(path, root).replace(os.sep, "/")


def walk_py(root, only=None):
    """列出專案內的 .py（略過虛擬環境、快取等）。only：只看這些相對路徑底下的檔案或資料夾。"""
    result = []
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith(".") or d == ".github")
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(base, name)
            r = rel(root, path)
            if only and not any(r == o or r.startswith(o.rstrip("/") + "/") for o in only):
                continue
            result.append(path)
    return result


def load_declaration(root):
    path = os.path.join(root, "deployment.json")
    if not os.path.isfile(path):
        return None
    try:
        return json.loads(read_text(path))
    except ValueError:
        return {"_invalid": True}


def mask_value(key, value):
    if SECRET_RE.search(key):
        return ""
    return URL_CRED_RE.sub(r"\1***\3", value)


def parse_env_example(root, name):
    """解析 .env.example：KEY=VALUE，前面連續的 # 註解當作說明。機密欄位不輸出預設值。"""
    path = os.path.join(root, name)
    if not os.path.isfile(path):
        return []
    items, comment = [], []
    for lineno, raw in enumerate(read_text(path).splitlines(), 1):
        line = raw.strip()
        if not line:
            comment = []
            continue
        if line.startswith("#"):
            body = line.lstrip("#").strip()
            if re.match(r"^[A-Z][A-Z0-9_]*\s*=", body):  # 被註解掉的設定項目
                key, _, value = body.partition("=")
                items.append({"key": key.strip(), "default": mask_value(key.strip(), value.strip()), "desc": " ".join(comment),
                              "secret": bool(SECRET_RE.search(key)), "commented": True, "source": "%s:%d" % (name, lineno)})
                comment = []
            else:
                comment.append(body)
            continue
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        items.append({"key": key, "default": mask_value(key, value.strip()), "desc": " ".join(comment),
                      "secret": bool(SECRET_RE.search(key)), "commented": False, "source": "%s:%d" % (name, lineno)})
        comment = []
    return items


def parse_lock(root):
    path = os.path.join(root, "requirements.lock")
    if not os.path.isfile(path):
        return {"count": 0, "key": {}}
    count, key = 0, {}
    for line in read_text(path).splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;\\]+)", line.strip())
        if not m:
            continue
        count += 1
        name = m.group(1).lower().replace("_", "-")
        if name in KNOWN_PACKAGES:
            key[name] = m.group(2)
    return {"count": count, "key": key}


def parse_changelog(root, limit=8):
    path = os.path.join(root, "CHANGELOG.md")
    if not os.path.isfile(path):
        return []
    entries, cur = [], None
    for line in read_text(path).splitlines():
        m = re.match(r"^##\s+\[?v?(\d+\.\d+\.\d+[^\]\s]*)\]?\s*(?:[-–—(（]\s*(.*?)[)）]?)?\s*$", line)
        if m:
            cur = {"version": m.group(1), "date": (m.group(2) or "").strip(), "items": []}
            entries.append(cur)
        elif cur is not None and re.match(r"^\s*[-*]\s+", line):
            cur["items"].append(re.sub(r"^\s*[-*]\s+", "", line).strip())
    return entries[:limit]


def first_doc_line(text):
    for line in (text or "").strip().splitlines():
        line = line.strip()
        if line:
            return line
    return ""


def _decorator_guard(dec):
    node = dec.func if isinstance(dec, ast.Call) else dec
    name = node.id if isinstance(node, ast.Name) else (node.attr if isinstance(node, ast.Attribute) else "")
    return name if any(w in name.lower() for w in GUARD_WORDS) and name.lower() not in HTTP_METHODS else ""


def scan_python(root, files):
    """用 ast 掃出：路由、Blueprint／Router 前綴、模組說明、log 與狀態檔名稱、是否有心跳端點。"""
    routes, code_map, logs, status_files = [], [], [], []
    text_hits = {"heartbeat": [], "lastSuccess": [], "agent": [], "employee": [], "apscheduler": []}
    for path in files:
        r = rel(root, path)
        src = read_text(path)
        try:
            tree = ast.parse(src)
        except SyntaxError:
            code_map.append({"path": r, "doc": "（語法錯誤，無法解析）", "defs": [], "lines": src.count("\n") + 1})
            continue
        prefixes = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                fn = node.value.func
                fname = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else "")
                if fname in ("Blueprint", "APIRouter") and node.targets and isinstance(node.targets[0], ast.Name):
                    prefix = ""
                    for kw in node.value.keywords:
                        if kw.arg in ("url_prefix", "prefix") and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            prefix = kw.value.value
                    prefixes[node.targets[0].id] = prefix
        defs = []
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and not node.name.startswith("_"):
                defs.append(node.name)
        code_map.append({"path": r, "doc": first_doc_line(ast.get_docstring(tree)), "defs": defs[:8], "lines": src.count("\n") + 1})
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            guards = [g for g in (_decorator_guard(d) for d in node.decorator_list) if g]
            for dec in node.decorator_list:
                if not (isinstance(dec, ast.Call) and isinstance(dec.func, ast.Attribute) and dec.func.attr in HTTP_METHODS):
                    continue
                if not (dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str)):
                    continue
                owner = dec.func.value.id if isinstance(dec.func.value, ast.Name) else ""
                methods = [dec.func.attr.upper()] if dec.func.attr != "route" else ["GET"]
                for kw in dec.keywords:
                    if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple)):
                        methods = [e.value.upper() for e in kw.value.elts if isinstance(e, ast.Constant) and isinstance(e.value, str)] or methods
                routes.append({"method": "/".join(methods), "path": prefixes.get(owner, "") + dec.args[0].value,
                               "func": node.name, "doc": first_doc_line(ast.get_docstring(node)),
                               "guard": guards[0] if guards else "", "source": "%s:%d" % (r, node.lineno)})
        for m in re.finditer(r"""["']([A-Za-z0-9_.\-]+\.log)["']""", src):
            logs.append({"file": m.group(1), "defined_in": r, "source": "%s:%d" % (r, src.count("\n", 0, m.start()) + 1)})
        for m in re.finditer(r"""["']([A-Za-z0-9_.\-]*status[A-Za-z0-9_.\-]*\.json)["']""", src):
            status_files.append({"file": m.group(1), "defined_in": r, "source": "%s:%d" % (r, src.count("\n", 0, m.start()) + 1)})
        low = src.lower()
        if "heartbeat" in low:
            text_hits["heartbeat"].append(r)
        if "lastsuccess" in low or "last_success" in low:
            text_hits["lastSuccess"].append(r)
        if "agent_client" in low or "/v1/chat/completions" in low:
            text_hits["agent"].append(r)
        if "kh_ad_employees" in low or "employee_directory" in low:
            text_hits["employee"].append(r)
        if "apscheduler" in low or "threading.timer" in low:
            text_hits["apscheduler"].append(r)
    # Django 風格 urls.py：只列路徑
    for path in files:
        if os.path.basename(path) == "urls.py":
            src = read_text(path)
            for m in re.finditer(r"""\bpath\(\s*["']([^"']*)["']""", src):
                routes.append({"method": "ANY", "path": "/" + m.group(1).lstrip("/"), "func": "", "doc": "", "guard": "",
                               "source": "%s:%d" % (rel(root, path), src.count("\n", 0, m.start()) + 1)})
    return routes, code_map, logs, status_files, text_hits


def dedupe(items, key):
    seen, out = set(), []
    for it in items:
        k = tuple(it.get(x) for x in key)
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out


def service_module(args):
    """services[].args 例如 ["-m", "sample_app.worker"] → 'sample_app/worker.py'。"""
    for i, a in enumerate(args or []):
        if a == "-m" and i + 1 < len(args):
            return args[i + 1].replace(".", "/") + ".py"
        if a.endswith(".py"):
            return a.replace("\\", "/")
    return ""


def detect_job(root):
    """排程打包（python-job-packaging）的專案：從 deploy/ 腳本與設定範本讀出排程參數。"""
    deploy = os.path.join(root, "deploy")
    has = {n: os.path.isfile(os.path.join(deploy, n)) for n in ("register_task.ps1", "build_nuitka.ps1", "preflight.ps1", "protect_env.ps1")}
    if not (has["register_task.ps1"] or has["build_nuitka.ps1"]):
        return None
    runner = next((f for f in sorted(os.listdir(root)) if re.match(r"^run_.+\.py$", f)), "")
    app = runner[4:-3] if runner else ""
    job = {"scripts": [n for n, ok in has.items() if ok], "runner": runner, "app": app,
           "taskName": "", "intervalMinutes": None, "at": "", "timeLimitMinutes": None, "runAs": "",
           "prefix": "", "appDirName": "", "db": "", "description": "", "version": "", "commands": []}
    reg = read_text(os.path.join(deploy, "register_task.ps1")) or ""

    def ps_default(name, kind):
        pat = r"\[%s\]\$%s\s*=\s*" % (kind, name)
        m = re.search(pat + (r'"([^"]*)"' if kind == "string" else r"(-?\d+)"), reg)
        return m.group(1) if m else ""
    job["taskName"] = ps_default("TaskName", "string")
    job["at"] = ps_default("At", "string")
    for key, name in (("intervalMinutes", "IntervalMinutes"), ("timeLimitMinutes", "TimeLimitMinutes")):
        v = ps_default(name, "int")
        job[key] = int(v) if v != "" else None
    m = re.search(r'\$desc\s*=\s*"([^"$]+?)[。.]', reg)
    job["description"] = m.group(1).strip() if m else ""
    if app:
        pkg = os.path.join(root, app)
        init = read_text(os.path.join(pkg, "__init__.py")) or ""
        m = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', init)
        job["version"] = m.group(1) if m else ""
        cfg = read_text(os.path.join(pkg, "config.py")) or ""
        m = re.search(r'APP_DIR_NAME\s*=\s*["\']([^"\']+)["\']', cfg)
        job["appDirName"] = m.group(1) if m else ""
        main_src = read_text(os.path.join(pkg, "__main__.py")) or ""
        job["commands"] = [c for c in re.findall(r'add_parser\(\s*["\']([A-Za-z_-]+)["\']', main_src)]
        if not job["description"]:
            m = re.match(r'\s*"""([^\n"]+)', init)
            job["description"] = m.group(1).strip() if m else ""
    env = read_text(os.path.join(root, ".env.example")) or ""
    keys = re.findall(r"^\s*#?\s*([A-Z][A-Z0-9]*)_[A-Z0-9_]+\s*=", env, re.M)
    if keys:
        job["prefix"] = max(set(keys), key=keys.count)
    if re.search(r"_SQL_SERVER\s*=", env):
        job["db"] = "sqlserver"
    elif re.search(r"_ORA_DSN\s*=", env):
        job["db"] = "oracle"
    return job


def extract(root):
    root = os.path.abspath(root)
    decl = load_declaration(root)
    d = decl if decl and not decl.get("_invalid") else {}
    only = d.get("include") or None
    py_files = walk_py(root, only)  # include 沒列到的根目錄檔案（如 run_xxx.py）不納入
    py_files = [p for p in py_files if "/tests/" not in "/" + rel(root, p)]  # 測試不放進程式地圖
    routes, code_map, logs, status_files, hits = scan_python(root, py_files)
    template = d.get("configTemplate") or ".env.example"
    env = parse_env_example(root, template)
    env_keys = {e["key"] for e in env}
    lock = parse_lock(root)
    job = detect_job(root)

    services = []
    for s in d.get("services") or []:
        mod = service_module(s.get("args"))
        svc_logs = [l["file"] for l in logs if mod and l["defined_in"] == mod]
        services.append(dict(s, module=mod, logs=sorted(set(svc_logs))))
    svc_modules = {s["module"] for s in services if s.get("module")}
    web_logs = sorted({l["file"] for l in logs if l["defined_in"] not in svc_modules})
    status = sorted({s["file"] for s in status_files})

    kinds, evidence = [], {}

    def add(kind, why):
        if kind not in kinds:
            kinds.append(kind)
        evidence.setdefault(kind, []).append(why)

    typ = d.get("type") or ""
    if "web" in typ or d.get("web"):
        add("web", "deployment.json type=%s" % typ)
    if "services" in typ or services:
        add("services", "deployment.json services[%d]" % len(services))
    auth = d.get("auth") or {}
    if auth.get("ad") or auth.get("sso") or "AUTH_MODE" in env_keys:
        add("auth", "deployment.json auth / .env.example AUTH_MODE")
    if d.get("database") or "DATABASE_URL" in env_keys:
        add("database", "deployment.json database / .env.example DATABASE_URL")
    if auth.get("employeeLookup") or "EMPLOYEE_TABLE" in env_keys or hits["employee"]:
        add("people", "員工資料表（kh_ad_employees／EMPLOYEE_TABLE）")
    if hits["agent"] or {"BASE_URL", "MODEL_ID"} <= env_keys:
        add("agent", "Agent client 或 BASE_URL／MODEL_ID")
    if hits["heartbeat"] or any("heartbeat" in r["path"].lower() for r in routes):
        add("heartbeat", "心跳端點")
    if job:
        add("job", "deploy/register_task.ps1 或 build_nuitka.ps1")

    gaps = []
    if decl is None and not job:
        gaps.append("找不到 deployment.json：無法得知系統名稱、版本、類型，請在 content.json 補。")
    elif decl and decl.get("_invalid"):
        gaps.append("deployment.json 不是合法的 JSON。")
    if not env:
        gaps.append("找不到 .env.example：設定項目表是空的。")
    for e in env:
        if not e["desc"]:
            gaps.append("%s 沒有說明（%s）：請在 content.json 的 config 補一句。" % (e["key"], e["source"]))
    if services and not status:
        gaps.append("有背景服務，但程式裡沒找到狀態檔（*status*.json）：lastSuccess 怎麼取得需要人補。")
    if hits["apscheduler"] and d.get("web"):
        gaps.append("程式裡有 APScheduler／threading.Timer：排程可能放在網站程序，請人工確認是否已拆成背景服務。")

    if job:
        if not job["taskName"]:
            gaps.append("deploy/register_task.ps1 找不到 -TaskName 預設值：工作排程名稱需要人補（content.json 的 variables.taskname）。")
        if job["intervalMinutes"] is None:
            gaps.append("deploy/register_task.ps1 找不到 -IntervalMinutes 預設值：執行頻率需要人補。")
        if not job["prefix"]:
            gaps.append(".env.example 找不到統一的環境變數前綴：請在 content.json 的 variables.envprefix 補。")
        if not job["appDirName"]:
            gaps.append("找不到 config.py 的 APP_DIR_NAME：C:\\ProgramData 底下的資料夾名稱需要人補（variables.programdata）。")

    app = d.get("application") or (job or {}).get("app") or os.path.basename(root)
    facts = {
        "schema": SCHEMA,
        "generatedAt": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "project": {"folder": os.path.basename(root)},
        "application": app,
        "displayName": d.get("displayName") or "",
        "version": d.get("version") or (job or {}).get("version") or "",
        "standard": d.get("standard") or "",
        "python": d.get("python") or "",
        "type": typ or ("job" if job else ""),
        "web": d.get("web") or {},
        "auth": auth,
        "services": services,
        "database": d.get("database") or None,
        "migrations": d.get("migrations") or {},
        "exceptions": d.get("exceptions") or [],
        "env": env,
        "routes": sorted(dedupe(routes, ("method", "path")), key=lambda r: (r["path"], r["method"])),
        "logs": {"web": web_logs, "all": dedupe(logs, ("file", "defined_in"))},
        "statusFiles": dedupe(status_files, ("file",)),
        "packages": lock,
        "changelog": parse_changelog(root),
        "codeMap": code_map,
        "job": job,
        "detected": {"kinds": kinds, "evidence": evidence},
        "gaps": gaps,
    }
    return facts


def main(argv=None):
    ap = argparse.ArgumentParser(description="從專案抽出接手手冊需要的事實（facts.json）")
    ap.add_argument("project", help="專案根目錄")
    ap.add_argument("-o", "--out", default="-", help="輸出的 facts.json 路徑；預設印到標準輸出")
    args = ap.parse_args(argv)
    if not os.path.isdir(args.project):
        print("找不到資料夾：%s" % args.project, file=sys.stderr)
        return 2
    facts = extract(args.project)
    text = json.dumps(facts, ensure_ascii=False, indent=2) + "\n"
    if args.out == "-":
        sys.stdout.write(text)
    else:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        print("已寫出 %s（偵測到：%s；待人補的缺口 %d 項）" % (args.out, "、".join(facts["detected"]["kinds"]) or "無", len(facts["gaps"])), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
