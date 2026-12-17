#!/usr/bin/env python3
"""check_manual.py — 檢查接手手冊能不能定稿交付。

檢查項目
  結構      資料區塊存在、必要欄位齊全、沒有殘留的範本佔位字串、沒有連外網的資源
  待補      手冊上還有幾處「待補」（定稿前必須是 0；草稿階段用 --allow-pending 只回報）
  引用      疑難排除引用的緊急操作、流程與架構圖的節點、元件角色都存在；編號沒有重複
  變數      沒有未代入的 {{變數}}（{{host}}、{{service}} 由瀏覽器代入，不算）
  機密      手冊裡沒有密碼、金鑰、帶密碼的連線字串（設定項目的預設值只能是空的或遮蔽的）
  新鮮度    給 --facts 或 --project 時，比對版本、服務、設定項目、端點，程式改了但手冊沒更新就擋下

用法
    python check_manual.py handover-manual.html
    python check_manual.py handover-manual.html --project <專案資料夾>
    python check_manual.py handover-manual.html --facts facts.json --allow-pending
    python check_manual.py handover-manual.html --json

結束碼：0 沒有不合格項目；1 有不合格項目；2 參數或檔案錯誤。
只使用 Python 標準函式庫。
"""
import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
TODO = "待補"
CLIENT_TOKENS = {"host", "service"}
TOKEN_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_.]*)\s*\}\}")
DATA_RE = re.compile(r'<script id="manual-data" type="application/json">(.*?)</script>', re.S)
REQUIRED_KEYS = ["meta", "overview", "identity", "quick", "arch", "flows", "dirs", "config", "routine", "ts", "ops", "checklist", "contacts", "pending"]
KNOWN_OWNERS = {"self", "dev", "dba", "ad", "infra", "biz", "up"}
PLACEHOLDER_VALUE = re.compile(r"^(<[^>]*>|\*+|…+|\.\.\.|x+|待補)?$", re.I)

# 機密的樣式：只抓「看起來是真的值」，避免誤判指令範例（例如 -Pattern '^API_KEY\s*='）
SECRET_PATTERNS = [
    ("帶密碼的連線字串", re.compile(r"://[^\s:/@'\"<>]+:(?!\*+@)(?!<)[^\s@'\"<>]{3,}@")),
    ("私鑰", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("AWS 金鑰", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("密碼或金鑰的賦值", re.compile(r"(?i)\b(?:password|passwd|pwd|secret|api[_-]?key|token)\b[ \t]*[=:][ \t]*[\"']?(?!<)(?!\*)(?!\\s)(?!\\S)([A-Za-z0-9+/_\-]{12,})")),
    ("很長的十六進位字串", re.compile(r"\b[0-9a-fA-F]{40,}\b")),
]


class Report:
    def __init__(self):
        self.items = []

    def add(self, level, area, msg):
        self.items.append({"level": level, "area": area, "msg": msg})

    def ok(self, area, msg):
        self.add("OK", area, msg)

    def warn(self, area, msg):
        self.add("WARN", area, msg)

    def fail(self, area, msg):
        self.add("FAIL", area, msg)

    @property
    def failed(self):
        return sum(1 for i in self.items if i["level"] == "FAIL")

    @property
    def warned(self):
        return sum(1 for i in self.items if i["level"] == "WARN")


def load_model(path, rep):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            html = fh.read()
    except OSError as exc:
        print("讀不到檔案：%s（%s）" % (path, exc), file=sys.stderr)
        raise SystemExit(2)
    m = DATA_RE.search(html)
    if not m:
        rep.fail("結構", "找不到手冊資料區塊（manual-data）：這不是 build_manual.py 產生的手冊，或檔案被改壞。")
        return html, None
    try:
        model = json.loads(m.group(1))
    except ValueError as exc:
        rep.fail("結構", "手冊資料不是合法的 JSON：%s" % exc)
        return html, None
    return html, model


def strings(obj, trail=""):
    """走訪所有字串，回傳 (路徑, 字串)。"""
    if isinstance(obj, str):
        yield trail, obj
    elif isinstance(obj, list):
        for i, x in enumerate(obj):
            yield from strings(x, "%s[%d]" % (trail, i))
    elif isinstance(obj, dict):
        for k, x in obj.items():
            yield from strings(x, "%s.%s" % (trail, k) if trail else k)


def check_structure(html, model, rep):
    miss = [k for k in REQUIRED_KEYS if k not in model]
    if miss:
        rep.fail("結構", "資料缺少欄位：%s（手冊是舊版範本產生的？請重新產生）" % "、".join(miss))
    else:
        rep.ok("結構", "資料區塊與必要欄位齊全")
    for ph in ("__MANUAL_DATA__", "__MANUAL_TITLE__"):
        if ph in DATA_RE.sub("", html):
            rep.fail("結構", "HTML 殘留範本佔位字串 %s" % ph)
    outside = DATA_RE.sub("", html)
    ext = re.findall(r"""(?:src|href)\s*=\s*["']https?://[^"']+["']|@import\s+url\(\s*["']?https?://|url\(\s*["']?https?://""", outside)
    if ext:
        rep.fail("結構", "手冊引用了外部網路資源（離線時會壞掉）：%s" % ext[0][:80])
    else:
        rep.ok("結構", "沒有外部網路資源，可離線開啟")
    if (model.get("meta") or {}).get("sample"):
        rep.warn("結構", "這是範例手冊（meta.sample），不能當成正式手冊交付")


def check_pending(model, rep, allow):
    pend = model.get("pending") or []
    # 以資料本身再數一次，不只相信 build 時算的數字
    live = [p for p, s in strings({k: v for k, v in model.items() if k not in ("pending", "meta", "codemap", "changelog", "packages", "gaps")}) if TODO in s]
    n = len(pend) or len(live)
    if n == 0:
        rep.ok("待補", "沒有待補的項目")
        return
    shown = "；".join(p.get("where", "") for p in pend[:8]) + ("……" if len(pend) > 8 else "")
    msg = "還有 %d 處「待補」：%s" % (n, shown or "；".join(live[:6]))
    if allow:
        rep.warn("待補", msg + "（草稿階段允許，定稿前必須是 0）")
    else:
        rep.fail("待補", msg + "。請向負責人確認後填入 content.json 重新產生；真的不適用的項目請移除，不要留著。")


def check_tokens(model, rep):
    bad = {}
    for path, s in strings({k: v for k, v in model.items() if k != "meta"}):
        for m in TOKEN_RE.finditer(s):
            if m.group(1) not in CLIENT_TOKENS:
                bad.setdefault(m.group(1), path)
    if bad:
        rep.fail("變數", "有未代入的變數：%s" % "、".join("{{%s}}（%s）" % (k, v) for k, v in list(bad.items())[:6]))
    else:
        rep.ok("變數", "沒有未代入的變數")


def check_refs(model, rep):
    arch = model.get("arch") or {}
    nodes = arch.get("nodes") or []
    node_ids = [n.get("id") for n in nodes]
    roles = set((arch.get("roles") or {}).keys())
    problems = []

    def dup(label, ids):
        seen, d = set(), set()
        for i in ids:
            if i in seen:
                d.add(i)
            seen.add(i)
        if d:
            problems.append("%s編號重複：%s" % (label, "、".join(sorted(map(str, d)))))

    entries = (model.get("ts") or {}).get("entries") or []
    ops_ids = {o.get("id") for o in model.get("ops") or []}
    dup("架構節點", node_ids)
    dup("疑難排除", [e.get("id") for e in entries])
    dup("緊急操作", [o.get("id") for o in model.get("ops") or []])
    dup("日常巡檢", [r.get("id") for r in model.get("routine") or []])
    dup("流程", [f.get("id") for f in model.get("flows") or []])
    dup("檢核項目", [i.get("id") for g in model.get("checklist") or [] for i in g.get("items") or []])
    for n in nodes:
        if n.get("role") not in roles:
            problems.append("節點 %s 的角色 %s 沒有定義" % (n.get("id"), n.get("role")))
    for e in arch.get("edges") or []:
        for end in ("from", "to"):
            if e.get(end) not in node_ids:
                problems.append("架構圖連線的 %s 指向不存在的節點 %s" % (end, e.get(end)))
    for f in model.get("flows") or []:
        for i, st in enumerate(f.get("steps") or []):
            for end in ("from", "to"):
                if st.get(end) and st[end] not in node_ids:
                    problems.append("流程「%s」第 %d 步的 %s 指向不存在的節點 %s" % (f.get("title"), i + 1, end, st[end]))
    contacts = {c.get("id") for c in model.get("contacts") or []}
    for e in entries:
        for k in ("id", "title", "symptom"):
            if not e.get(k):
                problems.append("疑難排除條目缺少 %s（%s）" % (k, e.get("id") or "?"))
        if not e.get("causes"):
            problems.append("疑難排除「%s」沒有任何可能原因" % e.get("title"))
        for r in e.get("touch") or []:
            if r not in roles:
                problems.append("疑難排除「%s」的元件角色 %s 沒有定義" % (e.get("id"), r))
        for nid in e.get("nodes") or []:
            if nid not in node_ids:
                problems.append("疑難排除「%s」指向不存在的節點 %s" % (e.get("id"), nid))
        for c in e.get("causes") or []:
            if not c.get("fix"):
                problems.append("疑難排除「%s」的原因「%s」沒有處理步驟" % (e.get("id"), c.get("t")))
            if c.get("ref") and c["ref"] not in ops_ids:
                problems.append("疑難排除「%s」引用了不存在的緊急操作 %s" % (e.get("id"), c["ref"]))
            own = c.get("own")
            if own and own not in KNOWN_OWNERS:
                problems.append("疑難排除「%s」的負責人類型 %s 不認得" % (e.get("id"), own))
            elif own and own != "self" and own not in contacts:
                problems.append("疑難排除「%s」要找「%s」，但「聯絡與升級路徑」沒有這個角色" % (e.get("id"), own))
    if not entries:
        problems.append("疑難排除是空的")
    if len(nodes) < 2:
        problems.append("架構圖少於 2 個元件，看不出系統怎麼運作")
    if problems:
        for p in problems[:20]:
            rep.fail("引用", p)
        if len(problems) > 20:
            rep.fail("引用", "……另有 %d 項" % (len(problems) - 20))
    else:
        rep.ok("引用", "編號沒有重複，流程、連線、緊急操作與元件角色的引用都存在（疑難排除 %d 條）" % len(entries))


def check_secrets(model, rep):
    hits = []
    for c in model.get("config") or []:
        if c.get("secret") and c.get("default") not in ("", None) and not PLACEHOLDER_VALUE.match(str(c.get("default"))):
            hits.append("設定項目 %s 是機密，預設值卻不是空的" % c.get("key"))
    for path, s in strings({k: v for k, v in model.items() if k not in ("meta", "codemap", "changelog", "packages")}):
        for name, rx in SECRET_PATTERNS:
            m = rx.search(s)
            if m:
                hits.append("%s：%s（…%s…）" % (name, path, s[max(0, m.start() - 12):m.start()].replace("\n", " ")))
                break
    if hits:
        for h in hits[:10]:
            rep.fail("機密", h)
    else:
        rep.ok("機密", "沒有發現密碼、金鑰或帶密碼的連線字串")


def facts_from(args, rep):
    if args.facts:
        try:
            with open(args.facts, "r", encoding="utf-8-sig") as fh:
                return json.load(fh)
        except (OSError, ValueError) as exc:
            print("讀不到 facts：%s" % exc, file=sys.stderr)
            raise SystemExit(2)
    if args.project:
        sys.path.insert(0, HERE)
        from extract_facts import extract
        return extract(args.project)
    return None


def check_fresh(model, facts, rep):
    meta = model.get("meta") or {}
    problems = []
    if facts.get("application") and facts["application"] != meta.get("application"):
        problems.append("系統名稱不同：手冊是 %s，程式現況是 %s" % (meta.get("application"), facts["application"]))
    if (facts.get("version") or "") != (meta.get("version") or ""):
        problems.append("版本不同：手冊是 %s，程式現況是 %s（請重新產生手冊）" % (meta.get("version") or "（無）", facts.get("version") or "（無）"))
    f_svc = sorted(s["id"] for s in facts.get("services") or [])
    if f_svc != sorted(meta.get("services") or []):
        problems.append("背景服務不同：手冊是 %s，程式現況是 %s" % ("、".join(meta.get("services") or []) or "無", "、".join(f_svc) or "無"))
    have = {c["key"] for c in model.get("config") or []}
    miss = [e["key"] for e in facts.get("env") or [] if e["key"] not in have]
    if miss:
        problems.append("設定檔範本新增了項目但手冊沒有：%s" % "、".join(miss[:8]))
    prefix = meta.get("prefix") or ""
    have_ep = {(e.get("method"), e.get("path")) for e in model.get("endpoints") or []}
    miss_ep = ["%s %s" % (r["method"], prefix + r["path"]) for r in facts.get("routes") or [] if (r["method"], prefix + r["path"]) not in have_ep]
    if miss_ep:
        problems.append("程式新增了端點但手冊沒有：%s" % "、".join(miss_ep[:6]))
    if problems:
        for p in problems:
            rep.fail("新鮮度", p)
    else:
        rep.ok("新鮮度", "版本、服務、設定項目與端點都和程式現況一致（版本 %s）" % (meta.get("version") or "無"))
    kinds, mkinds = set((facts.get("detected") or {}).get("kinds") or []), set(meta.get("kinds") or [])
    if kinds != mkinds:
        rep.warn("新鮮度", "偵測到的模組與手冊不同（程式：%s；手冊：%s）。若是 content.json 刻意關掉的可以忽略" % ("、".join(sorted(kinds)) or "無", "、".join(sorted(mkinds)) or "無"))


def main(argv=None):
    ap = argparse.ArgumentParser(description="檢查接手手冊能不能定稿交付")
    ap.add_argument("manual", help="build_manual.py 產生的 HTML")
    ap.add_argument("--facts", help="用這份 facts.json 比對新鮮度")
    ap.add_argument("--project", help="直接指定專案資料夾，現場抽事實比對新鮮度")
    ap.add_argument("--allow-pending", action="store_true", help="草稿階段：「待補」只警告，不算不合格")
    ap.add_argument("--json", action="store_true", help="以 JSON 輸出結果")
    args = ap.parse_args(argv)

    rep = Report()
    html, model = load_model(args.manual, rep)
    if model is not None:
        check_structure(html, model, rep)
        check_pending(model, rep, args.allow_pending)
        check_tokens(model, rep)
        check_refs(model, rep)
        check_secrets(model, rep)
        facts = facts_from(args, rep)
        if facts:
            check_fresh(model, facts, rep)
        else:
            rep.warn("新鮮度", "沒有指定 --facts 或 --project，無法確認手冊與程式現況是否一致")
        rep.warn("指令", "手冊裡的 PowerShell 指令沒有在正式主機上執行驗證過；定稿前請有權限的人在實際伺服器上逐條試過（唯讀的先試）")
    if args.json:
        print(json.dumps({"failed": rep.failed, "warned": rep.warned, "items": rep.items}, ensure_ascii=False, indent=2))
    else:
        tag = {"OK": "[ OK ]", "WARN": "[WARN]", "FAIL": "[FAIL]"}
        for i in rep.items:
            print("%s %s：%s" % (tag[i["level"]], i["area"], i["msg"]))
        print("\n結果：%s" % ("可以定稿（%d 項警告）" % rep.warned if rep.failed == 0 else "%d 項不合格，%d 項警告" % (rep.failed, rep.warned)))
    return 1 if rep.failed else 0


if __name__ == "__main__":
    sys.exit(main())
