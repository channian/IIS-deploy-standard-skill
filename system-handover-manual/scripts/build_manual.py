#!/usr/bin/env python3
"""build_manual.py — 把「事實＋內建知識庫＋人工補充」組成單一檔案的互動式 HTML 接手手冊。

輸入
  facts.json    extract_facts.py 的輸出（機器產生，不手改）
  content.json  人（或 Agent）補充的內容：系統用途、業務流程、聯絡人、專案特有的疑難排除…
輸出
  一個自給自足的 HTML（內嵌 CSS／JS／SVG，不連外網，可直接用瀏覽器開）。

content.json 沒寫到的地方，一律由事實與知識庫自動帶出；需要人才知道的資訊填「待補」，
手冊上會用醒目的標示列出，check_manual.py 在定稿時會擋下。

用法
    python build_manual.py --facts facts.json --content content.json -o handover-manual.html
    python build_manual.py --project <專案資料夾> --content content.json -o handover-manual.html
    python build_manual.py --facts facts.json --init-content content.json   # 產生 content.json 初稿
"""
import argparse
import copy
import datetime
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(HERE)
KB_DIR = os.path.join(SKILL, "assets", "kb")
TEMPLATE = os.path.join(SKILL, "assets", "template", "manual.html")
TODO = "待補"
CLIENT_TOKENS = {"host", "service"}           # 這兩個由瀏覽器端即時代入
MODULE_FILES = ["web", "auth", "services", "database", "people", "agent", "heartbeat", "job"]
MODULE_LABEL = {"web": "網站（IIS）", "auth": "登入與權限", "services": "背景服務（WinSW）", "database": "資料庫（PostgreSQL）",
                "people": "人員與權限（員工資料表）", "agent": "內部 Agent 串接", "heartbeat": "服務心跳", "job": "排程打包（工作排程器）"}
OWNER_LABEL = {"self": "自行處理", "dev": "找開發", "dba": "找 DBA", "ad": "找 AD 管理者", "infra": "找伺服器管理者", "biz": "找業務窗口", "up": "找上下游／平台窗口"}
TOKEN_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.]*)\s*\}\}")


def load_json(path, default=None):
    if not path or not os.path.isfile(path):
        return default
    with open(path, "r", encoding="utf-8-sig") as fh:
        return json.load(fh)


def kb(name):
    return load_json(os.path.join(KB_DIR, name + ".json"), {})


# ---------------------------------------------------------------- 變數與條件
class Ctx:
    """建置時可代入的變數（{{app}}、{{root}} …）。host、service 留給瀏覽器。"""

    def __init__(self, facts, content):
        v = {}
        self.facts = facts
        app = facts.get("application") or "<系統名稱>"
        web = facts.get("web") or {}
        svcs = facts.get("services") or []
        first = svcs[0] if svcs else {}
        db = facts.get("database") or {}
        mig = facts.get("migrations") or {}
        auth = facts.get("auth") or {}
        logs_web = (facts.get("logs") or {}).get("web") or []
        status = [s["file"] for s in facts.get("statusFiles") or []]
        pkgs = (facts.get("packages") or {}).get("key") or {}
        v["app"] = app
        v["display"] = facts.get("displayName") or app
        v["prefix"] = "/" + app
        v["version"] = facts.get("version") or TODO
        hb = next((r["path"] for r in facts.get("routes") or [] if "heartbeat" in r["path"].lower()), None)
        v["heartbeat"] = (v["prefix"] + hb) if hb else TODO
        v["root"] = "D:\\WebServices\\" + app
        v["logdir"] = v["root"] + "\\shared\\logs"
        v["datadir"] = v["root"] + "\\shared\\data"
        v["configfile"] = v["root"] + "\\shared\\config\\.env"
        v["weblog"] = logs_web[0] if logs_web else "*.log"
        v["svclog"] = (first.get("logs") or ["*.log"])[0]
        v["statusfile"] = status[0] if status else "*status*.json"
        v["webfw"] = next((n.capitalize() for n in ("flask", "fastapi", "django", "starlette") if n in pkgs), "Python")
        wf = web.get("framework")
        v["webserver"] = "Waitress" if wf == "wsgi" else ("Uvicorn" if wf == "asgi" else "Waitress／Uvicorn")
        v["entry"] = web.get("entry") or TODO
        v["rbac"] = auth.get("rbac") or TODO
        v["dbname"] = db.get("name") or TODO
        v["schema"] = db.get("schema") or TODO
        v["dbprefix"] = db.get("prefix") or TODO
        v["catchup"] = first.get("catchUp") or TODO
        v["dedup"] = first.get("dedup") or TODO
        v["stoptimeout"] = str(first.get("stopTimeoutSeconds") or TODO)
        comp = mig.get("compatibility")
        note = mig.get("notes") or ""
        if comp == "backward-compatible":
            v["migration"] = "本版宣告「向後相容」：" + (note or "舊版程式仍可在新資料庫結構上運作") + "。回滾通常可以直接進行。"
        elif comp == "restore-plan":
            v["migration"] = "本版宣告「需要還原計畫」，這代表舊版程式無法直接使用新的資料庫結構。還原計畫：" + (note or TODO) + "。請不要自行回滾，先聯絡開發。"
        elif comp == "none":
            v["migration"] = "本版沒有資料庫變更（" + (note or "無 Migration") + "），回滾不會碰到資料庫。"
        else:
            v["migration"] = "專案沒有宣告 Migration 相容性（" + TODO + "）。回滾前先請開發確認這一版有沒有改資料庫。"
        job = facts.get("job") or {}
        kinds = active_modules(facts, content)
        self.job_only = "job" in kinds and not ({"web", "services"} & set(kinds))
        if job or "job" in kinds:
            self._job_vars(v, job, app)
        interval = (content.get("variables") or {}).get("interval")
        v["interval"] = interval or (v["schedule"] if self.job_only else "最後成功時間距現在不超過一個工作週期（週期長度" + TODO + "）。")
        v.update({k: str(x) for k, x in (content.get("variables") or {}).items() if k != "interval" and not k.startswith("_")})
        if "root" in (content.get("variables") or {}):
            for k in ("logdir", "datadir", "configfile"):
                if k not in (content.get("variables") or {}):
                    v[k] = v["root"] + {"logdir": "\\shared\\logs", "datadir": "\\shared\\data", "configfile": "\\shared\\config\\.env"}[k]
        self.v = v
        self.svc = {}

    def _job_vars(self, v, job, app):
        """排程打包專案的變數：安裝目錄、排程名稱、頻率、日誌位置…（可被 content.variables 覆寫）。"""
        jroot = "D:\\Jobs\\" + app
        prog = job.get("appDirName") or TODO
        iv, at = job.get("intervalMinutes"), (job.get("at") or "00:00:00")
        if iv is None:
            schedule, limit = TODO, TODO
        else:
            schedule = ("每 %d 分鐘執行一次" % iv) if iv > 0 else ("每天 %s 執行一次" % at[:5])
            limit = job.get("timeLimitMinutes") or 0
            if limit <= 0:  # register_task.ps1 的預設規則
                limit = (iv - 1) if iv > 1 else (1 if iv == 1 else 60)
        db = job.get("db") or ""
        v.update({
            "jobroot": jroot, "jobexe": jroot + "\\app\\" + app + ".exe", "jobenv": jroot + "\\.env",
            "taskname": job.get("taskName") or TODO, "envprefix": job.get("prefix") or TODO, "programdata": prog,
            "joblogdir": "C:\\ProgramData\\" + prog + "\\logs", "joblog": app + ".log",
            "schedule": schedule, "timelimit": str(limit), "runas": TODO,
            "jobdb": {"sqlserver": "SQL Server", "oracle": "Oracle"}.get(db, "資料庫"),
            "jobdbkey": (job.get("prefix") or TODO) + ("_ORA_DSN" if db == "oracle" else "_SQL_SERVER"),
        })
        if self.job_only:  # 沒有網站與背景服務時，通用段落（目錄、設定檔、log）指向排程程式
            v.update({"root": jroot, "logdir": v["joblogdir"], "configfile": v["jobenv"], "weblog": v["joblog"], "svclog": v["joblog"]})

    def sub(self, text, extra=None):
        if not isinstance(text, str):
            return text

        def rep(m):
            key = m.group(1)
            if key in CLIENT_TOKENS:
                return m.group(0)
            if extra and key in extra:
                return str(extra[key])
            if key.startswith("svc.") and self.svc:
                return str(self.svc.get(key[4:], TODO))
            if key in self.v:
                return self.v[key]
            return TODO
        return TOKEN_RE.sub(rep, text)

    def walk(self, obj, extra=None):
        if isinstance(obj, str):
            return self.sub(obj, extra)
        if isinstance(obj, list):
            return [self.walk(x, extra) for x in obj]
        if isinstance(obj, dict):
            return {k: self.walk(x, extra) for k, x in obj.items()}
        return obj


def active_modules(facts, content):
    mods = list((facts.get("detected") or {}).get("kinds") or [])
    for name, on in (content.get("modules") or {}).items():
        if on and name not in mods:
            mods.append(name)
        if not on and name in mods:
            mods.remove(name)
    return mods


def cond_ok(when, mods, node_ids=()):
    """條件全部成立才顯示（AND）。每一項可以是：模組名、"ext"（有外部資料來源節點）、
    "a|b"（任一成立）、"!a"（不成立）。"""
    def one(c):
        if c.startswith("!"):
            return not one(c[1:])
        if "|" in c:
            return any(one(x) for x in c.split("|"))
        if c == "ext":
            return "ext-source" in node_ids
        return c in mods
    return all(one(c) for c in when or [])


def patch_list(base, patch, key="id"):
    """對一個以 id 識別的清單套用 content 的 {add, override, remove}。"""
    if not patch:
        return base
    items = [x for x in base if x.get(key) not in set(patch.get("remove") or [])]
    ov = patch.get("override") or {}
    items = [dict(x, **ov[x[key]]) if x.get(key) in ov else x for x in items]
    items.extend(copy.deepcopy(patch.get("add") or []))
    return items


# ---------------------------------------------------------------- 架構
def build_arch(facts, content, ctx, mods):
    spec = kb("arch")
    services = facts.get("services") or []
    nodes, edges = [], []
    for n in spec["nodes"]:
        if not cond_ok(n.get("when"), mods):
            continue
        if n.get("repeat") == "services":
            for s in services:
                ctx.svc = {"id": s["id"], "args": " ".join(s.get("args") or []), "restart": s.get("restart") or TODO,
                           "stop": s.get("stopTimeoutSeconds") or TODO, "log": (s.get("logs") or [ctx.v["svclog"]])[0]}
                node = ctx.walk(copy.deepcopy(n))
                node["id"] = "svc-" + s["id"]
                node.pop("repeat", None)
                node["when"] = n.get("when")
                nodes.append(node)
            ctx.svc = {}
        else:
            node = ctx.walk(copy.deepcopy(n))
            node["when"] = n.get("when")
            nodes.append(node)
    first_svc = "svc-" + services[0]["id"] if services else None
    for e in spec["edges"]:
        if not cond_ok(e.get("when"), mods):
            continue
        if e.get("repeat") == "services":
            for s in services:
                edges.append({"from": "svc-" + s["id"], "to": e["to"], "label": e["label"], "dash": e.get("dash", False)})
        else:
            edges.append({"from": e["from"], "to": e["to"], "label": e["label"], "dash": e.get("dash", False)})
    arch = (content.get("architecture") or {})
    nodes = patch_list(nodes, {"remove": arch.get("remove"), "override": arch.get("override"), "add": arch.get("nodes")})
    ids = {n["id"] for n in nodes}
    for n in nodes:
        n.pop("when", None)
    edges = [e for e in edges if e["from"] in ids and e["to"] in ids]
    for e in arch.get("edges") or []:
        edges.append({"from": e["from"], "to": e["to"], "label": e.get("label", ""), "dash": e.get("dash", False)})
    edges = [e for e in edges if e["from"] in ids and e["to"] in ids]
    return {"layers": spec["layers"], "roles": spec["roles"], "nodes": nodes, "edges": edges}, first_svc


# ---------------------------------------------------------------- 故障資料包
def bundle_cmd(facts, ctx, mods):
    lines = [
        "$out = Join-Path $env:USERPROFILE ('Desktop\\' + '%s-diag-' + (Get-Date -Format yyyyMMdd-HHmmss) + '.txt')" % ctx.v["app"],
        "& {",
        "  '時間: ' + (Get-Date -Format o); '主機: ' + $env:COMPUTERNAME",
    ]
    if "web" in mods:
        for path in ("health", "version"):
            lines.append("  '--- /%s'; try { (Invoke-WebRequest 'https://{{host}}%s/%s' -UseBasicParsing -TimeoutSec 10).Content } catch { $_.Exception.Message }" % (path, ctx.v["prefix"], path))
    if "services" in mods:
        for s in facts.get("services") or []:
            lines.append("  '--- 服務 %s'; Get-Service '%s' -ErrorAction SilentlyContinue | Format-List Name, Status, StartType" % (s["id"], s["id"]))
        lines.append("  '--- 狀態檔'; Get-Content '%s\\%s' -ErrorAction SilentlyContinue" % (ctx.v["datadir"], ctx.v["statusfile"]))
    if "job" in mods:
        lines += [
            "  '--- 工作排程'; $t = Get-ScheduledTask -TaskName '%s' -ErrorAction SilentlyContinue; if ($t) { $t.State; $t | Get-ScheduledTaskInfo | Format-List LastRunTime, LastTaskResult, NextRunTime, NumberOfMissedRuns; $t.Actions | Format-List Execute, Arguments, WorkingDirectory; $t.Principal | Format-List UserId } else { '找不到這個排程' }" % ctx.v["taskname"],
            "  '--- 程式版本'; & '%s' --version" % ctx.v["jobexe"],
        ]
    lines += [
        "  '--- log（每個檔案最後 200 行）'; Get-ChildItem '%s\\*.log' -ErrorAction SilentlyContinue | ForEach-Object { '## ' + $_.Name; Get-Content $_.FullName -Tail 200 }" % ctx.v["logdir"],
        "  '--- 事件檢視器 Application 最近 20 筆錯誤'; Get-WinEvent -FilterHashtable @{LogName='Application'; Level=2} -MaxEvents 20 -ErrorAction SilentlyContinue | Format-List TimeCreated, ProviderName, Message",
        "} *>&1 | Out-File $out -Encoding utf8",
        "'已寫到 ' + $out + '（不含設定檔與密碼）'",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- 模組自帶的巡檢／操作／流程
EXTRA_KEYS = ("dirs", "routine", "ops", "flows", "injected")
PREPEND = {"routine", "flows", "dirs"}      # 專屬於模組的巡檢、流程、目錄排在通用項目前面


def merged_ops(mods):
    """通用的 ops.json，加上每個啟用模組檔案裡自帶的 dirs／routine／ops／flows／checklist。"""
    base = copy.deepcopy(kb("ops"))
    for name in MODULE_FILES:
        data = kb(name)
        if name not in mods or not data:
            continue
        for key in EXTRA_KEYS:
            extra = copy.deepcopy(data.get(key) or [])
            base[key] = (extra + base.get(key, [])) if key in PREPEND else (base.get(key, []) + extra)
        for g in data.get("checklist") or []:
            hit = next((x for x in base["checklist"] if x["group"] == g["group"]), None)
            if hit:
                hit["items"].extend(copy.deepcopy(g["items"]))
            else:
                base["checklist"].append(copy.deepcopy(g))
    return base


def known_config(known, key, facts):
    """已知設定項目的說明；排程打包專案的鍵是「<前綴>_SQL_SERVER」，以「*_SQL_SERVER」比對。"""
    if key in known:
        return known[key]
    prefix = ((facts.get("job") or {}).get("prefix") or "")
    if prefix and key.startswith(prefix + "_"):
        return known.get("*_" + key[len(prefix) + 1:], {})
    return {}


def _gap_covered(gap, known, facts, cfg_content):
    """「XXX 沒有說明」這類缺口，若內建知識庫或 content.json 已經有說明就不再列出。"""
    m = re.match(r"^([A-Z][A-Z0-9_]+) 沒有說明", gap)
    if not m:
        return False
    key = m.group(1)
    return bool(known_config(known, key, facts).get("desc") or (cfg_content.get(key) or {}).get("desc"))


# ---------------------------------------------------------------- 主要組裝
def build_model(facts, content):
    kinds = active_modules(facts, content)
    mods = list(kinds)
    if "job" in mods and (facts.get("job") or {}).get("db"):
        mods.append("job-db")          # 條件用的衍生旗標，不當成模組顯示
    ctx = Ctx(facts, content)
    ctx.v["bundle"] = ""  # 先佔位，稍後填入（含 {{host}}）
    ctx.v["bundle"] = bundle_cmd(facts, ctx, mods)
    content = ctx.walk(content)        # 人寫的內容也可以用 {{變數}}；未知的變數變成「待補」
    app = ctx.v["app"]
    services = facts.get("services") or []

    arch, first_svc = build_arch(facts, content, ctx, mods)
    node_ids = {n["id"] for n in arch["nodes"]}
    roles_present = {n["role"] for n in arch["nodes"]}

    def sid(x):  # 流程中的 svc → 第一個服務節點
        return first_svc if x == "svc" else x

    ops_kb = merged_ops(mods)
    flows = []
    for f in ops_kb.get("flows", []):
        if not cond_ok(f.get("when"), mods, node_ids):
            continue
        steps = []
        for s in f["steps"]:
            if not cond_ok(s.get("when"), mods, node_ids):
                continue
            a, b = sid(s.get("from") or ""), sid(s.get("to") or "")
            steps.append({"from": a if a in node_ids else "", "to": b if b in node_ids else "", "t": ctx.walk(s["t"])})
        flows.append({"id": f["id"], "title": f["title"], "summary": f["summary"], "steps": steps})
    flows = patch_list(flows, content.get("flows") if isinstance(content.get("flows"), dict) else {"add": content.get("flows") or []})

    # 疑難排除
    entries, modules = [], []
    for name in MODULE_FILES:
        data = kb(name)
        if name not in mods or not data:
            continue
        modules.append({"id": name, "label": data.get("label") or MODULE_LABEL.get(name, name)})
        for e in data["entries"]:
            if not cond_ok(e.get("when"), mods):
                continue
            e = ctx.walk(copy.deepcopy(e))
            e["module"] = name
            entries.append(e)
    tsc = content.get("troubleshooting") or {}
    added = copy.deepcopy(tsc.get("add") or [])
    for e in added:
        e.setdefault("module", "project")
        e = ctx.walk(e)
    if added and not any(m["id"] == "project" for m in modules):
        modules.append({"id": "project", "label": "本系統特有"})
    entries = patch_list(entries, {"remove": tsc.get("remove"), "override": tsc.get("override"), "add": [ctx.walk(e) for e in added]})
    for e in entries:
        e.setdefault("touch", [])
        e.setdefault("first", [])
        e.setdefault("causes", [])
        e.setdefault("kw", [])
        e["touch"] = [r for r in e["touch"] if r in roles_present or r == "external"]
    ops_ids = set()

    def sect(name, key, extra=None):
        items = []
        for it in ops_kb.get(key, []):
            if cond_ok(it.get("when"), mods, node_ids):
                items.append(ctx.walk(copy.deepcopy(it)))
        c = content.get(name)
        if isinstance(c, list):
            c = {"add": c}
        return patch_list(items, c)

    routine = sect("routine", "routine")
    ops = sect("ops", "ops")
    for o in ops:
        ops_ids.add(o["id"])
    for e in entries:  # 引用不存在的緊急操作時去掉，避免死連結
        for c in e["causes"]:
            if c.get("ref") and c["ref"] not in ops_ids:
                c.pop("ref")

    # 清單
    groups = []
    ck_content = content.get("checklist") or {}
    for g in ops_kb.get("checklist", []):
        items = [{"id": i["id"], "t": ctx.walk(i["t"])} for i in g["items"] if cond_ok(i.get("when"), mods, node_ids)]
        if items:
            groups.append({"group": g["group"], "items": items})
    for g in (ck_content.get("add") if isinstance(ck_content, dict) else ck_content) or []:
        groups.append(g)

    # 目錄、環境變數
    dirs = [ctx.walk({"path": d["path"], "meaning": d["meaning"], "rw": d["rw"]}) for d in ops_kb.get("dirs", []) if cond_ok(d.get("when"), mods)]
    injected = [ctx.walk(i) for i in ops_kb.get("injected", []) if cond_ok(i.get("when"), mods)]
    # 不依部署標準目錄結構的專案：content.dirs（清單，每項 {path, meaning, rw}）接在後面
    dirs += [{"path": d.get("path", ""), "meaning": d.get("meaning", ""), "rw": d.get("rw", "")}
             for d in (content.get("dirs") or []) if isinstance(d, dict)]
    known = kb("known-config")
    default_restart = "否，下次排程執行時生效" if ctx.job_only else "是"
    cfg_content = content.get("config") or {}
    config = []
    for e in facts.get("env") or []:
        k = known_config(known, e["key"], facts)
        c = cfg_content.get(e["key"], {})
        desc = c.get("desc") or k.get("desc") or e.get("desc") or TODO
        config.append({"key": e["key"], "default": e.get("default", ""), "secret": bool(e.get("secret")), "desc": desc,
                       "restart": c.get("restart") or k.get("restart") or default_restart, "source": e.get("source", ""), "commented": e.get("commented", False)})
    for k, c in cfg_content.items():
        if not any(x["key"] == k for x in config):
            config.append({"key": k, "default": "", "secret": False, "desc": c.get("desc") or TODO, "restart": c.get("restart") or default_restart, "source": "content.json", "commented": False})

    # 端點
    endpoints = []
    for r in facts.get("routes") or []:
        auth = "免登入" if r["path"] in ("/health", "/version") else ("需要登入" if r.get("guard") else "")
        endpoints.append({"method": r["method"], "path": ctx.v["prefix"] + r["path"], "desc": r.get("doc") or "", "auth": auth, "source": r["source"]})
    ep_patch = content.get("endpoints") or {}
    for e in endpoints:
        o = (ep_patch.get("override") or {}).get(e["path"].replace(ctx.v["prefix"], "", 1) or "/")
        if o:
            e.update(o)
    endpoints += copy.deepcopy(ep_patch.get("add") or [])

    # 總覽
    ov = content.get("overview") or {}
    overview = {
        "purpose": ov.get("purpose") or TODO,
        "users": ov.get("users") or TODO,
        "impact": ov.get("impact") or TODO,
        "upstream": ov.get("upstream") or TODO,
        "downstream": ov.get("downstream") or TODO,
        "notes": ov.get("notes") or [],
    }
    typ = {"web": "網站", "services": "背景服務", "web+services": "網站＋背景服務", "job": "排程工作（工作排程器）"}.get(facts.get("type"), facts.get("type") or TODO)
    job = facts.get("job") or {}
    identity = [
        ["系統名稱", "%s（%s）" % (facts.get("displayName"), app) if facts.get("displayName") else app],
        ["目前版本", facts.get("version") or TODO],
        ["型態", typ],
        ["網址", "https://{{host}}%s/" % ctx.v["prefix"] if "web" in mods else "沒有網站"],
        ["伺服器目錄", ctx.v["root"]],
    ]
    if ctx.job_only:
        identity += [
            ["執行方式", "Nuitka 打包的獨立執行檔 %s（伺服器不需安裝 Python）" % ctx.v["jobexe"]],
            ["工作排程", "%s（%s）" % (ctx.v["taskname"], ctx.v["schedule"])],
            ["單次執行上限", ctx.v["timelimit"] + " 分鐘（超過會被排程器終止）" if ctx.v["timelimit"] != TODO else TODO],
            ["執行帳號", ctx.v["runas"]],
            ["日誌", ctx.v["logdir"] + "\\" + ctx.v["joblog"]],
            ["部署標準", "排程打包規範（python-job-packaging）"],
        ]
    else:
        identity += [
            ["Python／框架", "%s／%s %s" % (facts.get("python") or "?", ctx.v["webfw"], ctx.v["webserver"])] if "web" in mods else ["Python", facts.get("python") or "?"],
            ["背景服務", "、".join(s["id"] for s in services) if services else "無"],
            ["部署標準", "v" + facts["standard"] if facts.get("standard") else TODO],
        ]
    if facts.get("database"):
        identity.append(["資料庫", "%s／Schema %s" % (ctx.v["dbname"], ctx.v["schema"])])
    elif job.get("db"):
        identity.append(["資料庫", "%s（連線設定在 .env 的 %s）" % (ctx.v["jobdb"], ctx.v["jobdbkey"])])
    quick = [
        {"t": "先看網站活著嗎", "c": "Invoke-WebRequest 'https://{{host}}%s/health' -UseBasicParsing | Select-Object StatusCode, Content" % ctx.v["prefix"], "why": "200 與 ok 表示網站程序有在回應；打不開 → 疑難排除「IIS 錯誤頁」。", "when": "web"},
        {"t": "再看背景服務有沒有在成功工作", "c": "Get-Service '{{service}}'; Get-Content '%s\\%s'" % (ctx.v["datadir"], ctx.v["statusfile"]), "why": "服務 Running 不等於成功；要看狀態檔的最後成功時間是否過期。", "when": "services"},
        {"t": "最後看 log 有沒有新的錯誤", "c": "Select-String -Path '%s\\*.log' -Pattern 'ERROR|Traceback' | Select-Object -Last 10" % ctx.v["logdir"], "why": "錯誤訊息通常已指出原因；把它拿去「疑難排除」搜尋。", "when": "any"},
    ]
    if "job" in mods:
        quick.insert(0, {"t": "先看工作排程最近一次的結果", "c": "$t = Get-ScheduledTask -TaskName '%s'; $t.State; $t | Get-ScheduledTaskInfo | Select-Object LastRunTime, LastTaskResult, NextRunTime" % ctx.v["taskname"],
                         "why": "State 是 Disabled 表示排程被停用；LastTaskResult 為 0 表示最近一次成功，0x1 是部分失敗，0x2 是整輪失敗，其他代碼見「疑難排除」。", "when": "job"})
    quick = [q for q in quick if q["when"] == "any" or q["when"] in mods]
    for q in quick:
        q.pop("when")
    # 沒有 deployment.json 的專案（例如自行封裝的 WinSW 服務），系統資料與快速判斷由 content.json 補：
    # identity：{"欄位名": "值"}，覆寫同名列或新增；值為 null 表示移除該列。
    # quick：清單（整個取代）或 {"add": [...]}（接在後面），每項 {t, c, why}。
    id_patch = content.get("identity") or {}
    if isinstance(id_patch, dict):
        for label, value in id_patch.items():
            if label.startswith("_"):
                continue
            row = next((r for r in identity if r[0] == label), None)
            if value is None:
                identity = [r for r in identity if r[0] != label]
            elif row:
                row[1] = value
            else:
                identity.append([label, value])
    q_patch = content.get("quick")
    if isinstance(q_patch, list):
        quick = copy.deepcopy(q_patch)
    elif isinstance(q_patch, dict):
        quick += copy.deepcopy(q_patch.get("add") or [])

    contacts = [
        {"id": "dev", "role": "系統開發負責人", "name": TODO, "how": TODO, "when": "程式錯誤、需要修改程式、故障資料包交給誰"},
        {"id": "biz", "role": "業務窗口／使用者代表", "name": TODO, "how": TODO, "when": "使用者回報影響範圍、業務規則的疑問"},
        {"id": "infra", "role": "伺服器／IIS 管理者", "name": TODO, "how": TODO, "when": "主機資源、IIS、網路與防火牆"},
    ]
    if ctx.job_only:
        contacts[2] = {"id": "infra", "role": "伺服器管理者", "name": TODO, "how": TODO, "when": "主機資源、工作排程器、防毒排除、時間同步、網路與防火牆"}
    if "database" in mods or "people" in mods:
        contacts.append({"id": "dba", "role": "DBA", "name": TODO, "how": TODO, "when": "資料庫權限（permission denied）、連線、資料庫主機問題；Migration 還原"})
    elif "job-db" in mods:
        contacts.append({"id": "dba", "role": "資料庫管理者（DBA）", "name": TODO, "how": TODO, "when": "資料庫帳號與權限、密碼更換、連線被拒、資料庫主機問題"})
    if "auth" in mods:
        contacts.append({"id": "ad", "role": "AD 管理者／IT 服務台", "name": TODO, "how": TODO, "when": "帳號鎖定、密碼重設、AD 連線、憑證"})
    if "ext-source" in node_ids or "agent" in mods or "job-db" in mods:
        contacts.append({"id": "up", "role": "上下游系統與平台窗口", "name": TODO, "how": TODO, "when": "資料來源或接收端異常；Agent 平台的金鑰、模型或平台維護問題"})
    cpatch = content.get("contacts")
    if isinstance(cpatch, list):
        removed = {c["id"] for c in cpatch if c.get("id") and c.get("remove")}
        cpatch = [c for c in cpatch if not c.get("remove")]
        contacts = [c for c in contacts if c["id"] not in removed]
        byid = {c["id"]: c for c in cpatch if c.get("id")}
        contacts = [dict(c, **byid[c["id"]]) if c["id"] in byid else c for c in contacts]
        contacts += [c for c in cpatch if not c.get("id") or c["id"] not in {x["id"] for x in contacts}]

    # 疑難排除指到的負責角色，若這份手冊沒有對應的聯絡人（例如系統沒有資料庫就沒有 DBA），改找上下游窗口或開發
    contact_ids = {c.get("id") for c in contacts}
    fallback = "up" if "up" in contact_ids else "dev"
    for e in entries:
        for c in e["causes"]:
            if c.get("own") and c["own"] != "self" and c["own"] not in contact_ids:
                c["own"] = fallback

    model = {
        "meta": {
            "application": app, "displayName": facts.get("displayName") or app, "version": facts.get("version") or "",
            "type": typ, "python": facts.get("python") or "", "prefix": ctx.v["prefix"], "root": ctx.v["root"],
            "kinds": kinds, "services": [s["id"] for s in services],
            "factsAt": facts.get("generatedAt") or "", "builtAt": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "sample": bool(content.get("sample")), "sampleNote": content.get("sampleNote") or "",
            "ownerLabels": OWNER_LABEL, "hostDefault": (content.get("variables") or {}).get("host_hint", ""),
        },
        "overview": overview, "identity": identity, "quick": quick, "arch": arch, "flows": flows,
        "dirs": dirs, "injected": injected, "config": config, "endpoints": endpoints,
        "routine": routine, "ts": {"modules": modules, "entries": entries}, "ops": ops, "checklist": groups, "contacts": contacts,
        "codemap": facts.get("codeMap") or [], "changelog": facts.get("changelog") or [], "packages": (facts.get("packages") or {}).get("key") or {},
        "gaps": [g for g in facts.get("gaps") or [] if not _gap_covered(g, known, facts, cfg_content)],
    }
    # 節點與疑難排除互相對應
    by_role = {}
    for e in entries:
        for r in e["touch"]:
            by_role.setdefault(r, []).append(e["id"])
    for n in arch["nodes"]:
        ids = list(by_role.get(n["role"], []))
        for e in entries:
            if n["id"] in (e.get("nodes") or []) and e["id"] not in ids:
                ids.append(e["id"])
        n["ts"] = ids
    model["pending"] = find_pending(model)
    return model


# ---------------------------------------------------------------- 待補
LABELS = {"overview": "系統總覽", "arch": "架構圖", "flows": "關鍵流程", "config": "設定項目", "endpoints": "端點", "routine": "日常巡檢",
          "ts": "疑難排除", "ops": "緊急操作", "checklist": "接手檢核表", "contacts": "聯絡與升級路徑", "identity": "系統資料"}


def find_pending(model):
    found = []

    def name_of(node, fallback):
        for k in ("title", "label", "key", "role", "path"):
            if isinstance(node, dict) and isinstance(node.get(k), str):
                return node[k]
        return fallback

    def walk(obj, trail, label):
        if isinstance(obj, str):
            if TODO in obj:
                found.append({"where": " › ".join(trail), "chapter": label})
        elif isinstance(obj, list):
            for i, x in enumerate(obj):
                walk(x, trail + ([name_of(x, "#%d" % (i + 1))] if isinstance(x, dict) else []), label)
        elif isinstance(obj, dict):
            for k, x in obj.items():
                if k in ("source", "when", "id"):
                    continue
                walk(x, trail + ([k] if isinstance(x, str) and len(trail) == 1 else []), label)

    for key, label in LABELS.items():
        val = model.get(key)
        if key == "ts":
            val = model["ts"]["entries"]
        if key == "arch":
            val = model["arch"]["nodes"]
        walk(val, [label], label)
    seen, out = set(), []
    for f in found:
        if f["where"] not in seen:
            seen.add(f["where"])
            out.append(f)
    return out


# ---------------------------------------------------------------- 輸出
def render(model, template_path=TEMPLATE):
    with open(template_path, "r", encoding="utf-8") as fh:
        html = fh.read()
    data = json.dumps(model, ensure_ascii=False, separators=(",", ":"))
    data = data.replace("</", "<\\/").replace("<!--", "<\\u0021--").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    title = "%s 接手手冊" % (model["meta"]["displayName"] or model["meta"]["application"])
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    if "__MANUAL_DATA__" not in html:
        raise SystemExit("範本缺少 __MANUAL_DATA__ 位置：" + template_path)
    return html.replace("__MANUAL_TITLE__", esc(title)).replace("__MANUAL_DATA__", data)


def init_content(facts):
    mods = active_modules(facts, {})
    content = {
        "schema": 1,
        "_說明": "把下面每一個「待補」換成真實內容；不知道的就留著，手冊會用醒目標示提醒。詳見 references/content-schema.md。",
        "overview": {
            "purpose": TODO, "users": TODO, "impact": "待補：停擺時誰受影響、影響多大、能容忍停多久",
            "upstream": TODO, "downstream": TODO, "notes": [],
        },
        "variables": {},
        "config": {e["key"]: {"desc": TODO} for e in facts.get("env") or []
                   if not e.get("desc") and not known_config(kb("known-config"), e["key"], facts).get("desc")},
        "contacts": [],
        "architecture": {"remove": [], "override": {}, "nodes": [], "edges": []},
        "flows": {"add": [{"id": "flow-business", "title": "業務資料怎麼流動", "summary": TODO,
                           "steps": [{"from": "", "to": "", "t": TODO}]}]},
        "troubleshooting": {"add": [], "remove": [], "override": {}},
        "routine": {"add": [], "override": {}, "remove": []},
        "ops": {"add": [], "override": {}, "remove": []},
        "checklist": {"add": []},
    }
    if "services" in mods:
        content["variables"]["interval"] = TODO
        content["variables"]["_interval"] = "背景服務多久成功一次，例如「最後成功時間距現在不超過 3 分鐘（程式每 60 秒一輪）。」（整句會放在日常巡檢的「預期」）"
    if "job" in mods:
        content["variables"]["runas"] = TODO
        content["variables"]["_runas"] = "工作排程的執行帳號。在伺服器查：(Get-ScheduledTask -TaskName '<排程名>').Principal.UserId"
        content["variables"]["rollback"] = TODO
        content["variables"]["_rollback"] = "緊急回滾時怎麼把資料切回舊做法（依專案的交付文件；沒有舊做法就寫「沒有舊做法」）"
    return content


def main(argv=None):
    ap = argparse.ArgumentParser(description="組成單一檔案的互動式接手手冊")
    ap.add_argument("--facts", help="extract_facts.py 產生的 facts.json")
    ap.add_argument("--project", help="直接指定專案資料夾（會先抽事實）")
    ap.add_argument("--content", help="人工補充的 content.json")
    ap.add_argument("-o", "--out", help="輸出的 HTML 路徑")
    ap.add_argument("--init-content", metavar="PATH", help="產生 content.json 初稿後結束（已存在不覆寫）")
    ap.add_argument("--dump-model", metavar="PATH", help="另外輸出組好的資料模型（除錯用）")
    args = ap.parse_args(argv)

    if args.project:
        sys.path.insert(0, HERE)
        from extract_facts import extract
        facts = extract(args.project)
    else:
        facts = load_json(args.facts)
    if not facts:
        print("需要 --facts 或 --project", file=sys.stderr)
        return 2
    if args.init_content:
        if os.path.exists(args.init_content):
            print("已存在，不覆寫：%s" % args.init_content, file=sys.stderr)
            return 1
        os.makedirs(os.path.dirname(os.path.abspath(args.init_content)), exist_ok=True)
        with open(args.init_content, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(init_content(facts), fh, ensure_ascii=False, indent=2)
            fh.write("\n")
        print("已建立 content.json 初稿：%s" % args.init_content, file=sys.stderr)
        return 0
    if not args.out:
        print("需要 -o 指定輸出的 HTML", file=sys.stderr)
        return 2
    content = load_json(args.content, {}) or {}
    model = build_model(facts, content)
    html = render(model)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(html)
    if args.dump_model:
        with open(args.dump_model, "w", encoding="utf-8") as fh:
            json.dump(model, fh, ensure_ascii=False, indent=2)
    n = len(model["pending"])
    print("已產生 %s（%d KB）；模組：%s；疑難排除 %d 條；待補 %d 處" % (
        args.out, os.path.getsize(args.out) // 1024, "、".join(model["meta"]["kinds"]), len(model["ts"]["entries"]), n), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
