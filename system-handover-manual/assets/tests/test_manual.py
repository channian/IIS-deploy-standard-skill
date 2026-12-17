"""接手手冊 skill 的自測：知識庫格式、抽事實、建置、檢查腳本。只用標準函式庫。

執行：  python -m unittest discover -s assets/tests -v     （在 system-handover-manual 資料夾內）
或：    python -m pytest -q assets/tests
"""
import copy
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

TESTS = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.dirname(os.path.dirname(TESTS))
REPO = os.path.dirname(SKILL)
SCRIPTS = os.path.join(SKILL, "scripts")
KB = os.path.join(SKILL, "assets", "kb")
SAMPLE = os.path.join(SKILL, "assets", "sample")
SAMPLE_APP = os.path.join(REPO, "python-iis-deploy-standard", "assets", "sample-app")
JOB_SCAFFOLD = os.path.join(REPO, "python-job-packaging", "scripts", "scaffold.py")

sys.path.insert(0, SCRIPTS)
import build_manual  # noqa: E402
import check_manual  # noqa: E402
import extract_facts  # noqa: E402

ALL_MODULES = {m: True for m in build_manual.MODULE_FILES}
OWNERS = {"self", "dev", "dba", "ad", "infra", "biz", "up"}
KNOWN_WHEN = set(build_manual.MODULE_FILES) | {"job-db", "ext"}


def read_text(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def load(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def run_check(html_path, *args):
    out = io.StringIO()
    with redirect_stdout(out):
        code = check_manual.main([html_path] + list(args))
    return code, out.getvalue()


def build_to(tmp, facts, content, name="m.html"):
    model = build_manual.build_model(facts, content)
    path = os.path.join(tmp, name)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(build_manual.render(model))
    return model, path


def cond_names(when):
    for c in when or []:
        for part in c.lstrip("!").split("|"):
            yield part


class KnowledgeBase(unittest.TestCase):
    def setUp(self):
        self.arch = load(os.path.join(KB, "arch.json"))
        self.roles = set(self.arch["roles"])
        self.modules = {}
        for name in build_manual.MODULE_FILES:
            path = os.path.join(KB, name + ".json")
            self.assertTrue(os.path.isfile(path), "缺少知識庫檔案：%s.json" % name)
            self.modules[name] = load(path)
        self.ops_ids = {o["id"] for o in load(os.path.join(KB, "ops.json"))["ops"]}
        for data in self.modules.values():
            self.ops_ids |= {o["id"] for o in data.get("ops", [])}

    def test_every_json_parses(self):
        for fn in os.listdir(KB):
            if fn.endswith(".json"):
                load(os.path.join(KB, fn))

    def test_entries_are_complete(self):
        seen = set()
        for name, data in self.modules.items():
            self.assertTrue(data["entries"], "%s 沒有條目" % name)
            for e in data["entries"]:
                eid = e.get("id")
                self.assertTrue(eid and eid not in seen, "條目編號缺少或重複：%s" % eid)
                seen.add(eid)
                for k in ("title", "symptom", "sev", "touch", "first", "causes", "esc", "kw"):
                    self.assertIn(k, e, "%s 缺少 %s" % (eid, k))
                self.assertIn(e["sev"], ("high", "mid", "low"), eid)
                self.assertTrue(e["kw"], "%s 沒有搜尋關鍵字" % eid)
                for r in e["touch"]:
                    self.assertIn(r, self.roles, "%s 的元件角色 %s 不存在" % (eid, r))
                self.assertTrue(set(cond_names(e.get("when"))) <= KNOWN_WHEN, "%s 的 when 不認得" % eid)
                cids = set()
                for c in e["causes"]:
                    cid = c.get("id")
                    self.assertTrue(cid and cid not in cids, "%s 的原因編號缺少或重複：%s" % (eid, cid))
                    cids.add(cid)
                    for k in ("t", "p", "sig", "chk", "fix", "own"):
                        self.assertIn(k, c, "%s/%s 缺少 %s" % (eid, cid, k))
                    self.assertIn(c["p"], ("高", "中", "低"), "%s/%s" % (eid, cid))
                    self.assertIn(c["own"], OWNERS, "%s/%s 的負責人類型不認得" % (eid, cid))
                    self.assertTrue(c["chk"].get("t"), "%s/%s 的確認方法沒有說明" % (eid, cid))
                    self.assertTrue(c["fix"], "%s/%s 沒有處理步驟" % (eid, cid))
                    for st in c["fix"] + [c["chk"]] + e["first"]:
                        self.assertTrue(st.get("t"), "%s/%s 有步驟沒有說明" % (eid, cid))
                    if c.get("ref"):
                        self.assertIn(c["ref"], self.ops_ids, "%s/%s 引用不存在的緊急操作 %s" % (eid, cid, c["ref"]))

    def test_ops_and_routine_complete(self):
        base = load(os.path.join(KB, "ops.json"))
        pools = [base] + list(self.modules.values())
        seen = set()
        for pool in pools:
            for o in pool.get("ops", []):
                self.assertTrue(o["id"].startswith("ops-"), o["id"])
                self.assertNotIn(o["id"], seen, "緊急操作編號重複：%s" % o["id"])
                seen.add(o["id"])
                for k in ("title", "use", "steps", "risk", "verify"):
                    self.assertTrue(o.get(k), "%s 缺少 %s" % (o["id"], k))
            for r in pool.get("routine", []):
                for k in ("title", "cmd", "expect"):
                    self.assertIn(k, r, r["id"])
                self.assertTrue(r["expect"], "%s 沒有預期結果" % r["id"])

    def test_flows_reference_nodes(self):
        node_ids = {n["id"] for n in self.arch["nodes"]}
        pools = [load(os.path.join(KB, "ops.json"))] + list(self.modules.values())
        for pool in pools:
            for f in pool.get("flows", []):
                for st in f["steps"]:
                    for end in ("from", "to"):
                        v = st.get(end)
                        self.assertTrue(not v or v == "svc" or v in node_ids, "流程 %s 指向不存在的節點 %s" % (f["id"], v))

    def test_arch_is_consistent(self):
        ids = [n["id"] for n in self.arch["nodes"]]
        self.assertEqual(len(ids), len(set(ids)))
        for n in self.arch["nodes"]:
            self.assertIn(n["role"], self.roles)
            self.assertIn(n["layer"], range(len(self.arch["layers"])))
            for k in ("label", "desc", "ok", "bad", "where"):
                self.assertIn(k, n, n["id"])
        for e in self.arch["edges"]:
            self.assertIn(e["from"], ids)
            self.assertIn(e["to"], ids)
            self.assertLessEqual(len(e["label"]), 8, "連線標籤太長會被節點遮住：%s" % e["label"])

    def test_every_role_has_emblem(self):
        with open(build_manual.TEMPLATE, encoding="utf-8") as fh:
            tpl = fh.read()
        for r in self.roles:
            self.assertIn('id="em-%s"' % r, tpl, "範本缺少 %s 的徽章" % r)
            self.assertIn(".role-%s " % r, tpl, "範本缺少 %s 的顏色" % r)

    def test_no_secret_like_text_in_kb(self):
        for fn in os.listdir(KB):
            text = read_text(os.path.join(KB, fn))
            for name, rx in check_manual.SECRET_PATTERNS:
                m = rx.search(text)
                self.assertIsNone(m, "%s 含疑似機密（%s）：%s" % (fn, name, m and m.group(0)))


class Conditions(unittest.TestCase):
    def test_cond_ok(self):
        ok = build_manual.cond_ok
        self.assertTrue(ok([], []))
        self.assertTrue(ok(["web"], ["web", "auth"]))
        self.assertFalse(ok(["web", "services"], ["web"]))          # 全部成立才顯示（AND）
        self.assertTrue(ok(["web|services"], ["services"]))         # 任一成立（OR）
        self.assertFalse(ok(["web|services"], ["job"]))
        self.assertTrue(ok(["!job-db"], ["job"]))                   # 不成立
        self.assertFalse(ok(["!job-db"], ["job", "job-db"]))
        self.assertTrue(ok(["ext"], [], ["ext-source"]))
        self.assertFalse(ok(["ext"], [], ["x"]))

    def test_patch_list(self):
        base = [{"id": "a", "v": 1}, {"id": "b", "v": 2}]
        out = build_manual.patch_list(base, {"remove": ["a"], "override": {"b": {"v": 9}}, "add": [{"id": "c", "v": 3}]})
        self.assertEqual([x["id"] for x in out], ["b", "c"])
        self.assertEqual(out[0]["v"], 9)
        self.assertEqual(base[0]["id"], "a")                         # 不改動原本的清單


@unittest.skipUnless(os.path.isdir(SAMPLE_APP), "找不到範例專案（python-iis-deploy-standard/assets/sample-app）")
class ExtractAndBuildSample(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.facts = extract_facts.extract(SAMPLE_APP)
        cls.content = load(os.path.join(SAMPLE, "content.json"))
        cls.tmp = tempfile.TemporaryDirectory()
        cls.model, cls.html = build_to(cls.tmp.name, cls.facts, cls.content)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_facts(self):
        f = self.facts
        self.assertEqual(f["application"], "sample-app")
        self.assertEqual(f["detected"]["kinds"], ["web", "services", "auth"])
        self.assertTrue(f["services"])
        self.assertTrue(f["routes"])
        self.assertTrue(f["env"])
        for e in f["env"]:
            if e["secret"]:
                self.assertEqual(e["default"], "", "機密項目 %s 不可輸出預設值" % e["key"])
        for r in f["routes"]:
            self.assertRegex(r["source"], r"^.+:\d+$")

    def test_model(self):
        m = self.model
        self.assertEqual(m["meta"]["kinds"], ["web", "services", "auth"])
        self.assertEqual(len(m["ts"]["entries"]), 13)
        self.assertEqual(len(m["pending"]), 4)                       # 範例刻意保留 4 個聯絡人待補
        self.assertIn("svc-sample-app-worker", {n["id"] for n in m["arch"]["nodes"]})
        self.assertTrue(all(n["ts"] is not None for n in m["arch"]["nodes"]))

    def test_sample_file_is_current(self):
        """assets/sample/handover-manual.html 必須是用目前的範本與知識庫產生的。"""
        path = os.path.join(SAMPLE, "handover-manual.html")
        with open(path, encoding="utf-8") as fh:
            html = fh.read()
        data = json.loads(check_manual.DATA_RE.search(html).group(1))
        fresh = self.model
        for key in ("ts", "ops", "routine", "flows", "checklist", "dirs", "config", "endpoints", "arch"):
            self.assertEqual(data[key], fresh[key], "範例手冊的 %s 已過期，請重新產生（見 SKILL.md）" % key)
        self.assertIn("<style>", html.split("</head>")[0])           # 範本的樣式也要是最新的
        with open(build_manual.TEMPLATE, encoding="utf-8") as fh:
            tpl = fh.read()
        title = "%s 接手手冊" % fresh["meta"]["displayName"]
        self.assertEqual(html.replace(check_manual.DATA_RE.search(html).group(1), "__MANUAL_DATA__").replace(title, "__MANUAL_TITLE__"), tpl,
                         "範例手冊的範本已過期，請重新產生")

    def test_html_is_self_contained(self):
        with open(self.html, encoding="utf-8") as fh:
            html = fh.read()
        self.assertNotIn("__MANUAL_DATA__", html)
        self.assertNotIn("__MANUAL_TITLE__", html)
        self.assertIn("%s 接手手冊" % self.model["meta"]["displayName"], html)
        self.assertEqual(len(re.findall(r'id="manual-data"', html)), 1)

    def test_check_flags_only_pending_on_sample(self):
        facts_path = os.path.join(self.tmp.name, "f.json")
        with open(facts_path, "w", encoding="utf-8") as fh:
            json.dump(self.facts, fh, ensure_ascii=False)
        code, out = run_check(self.html, "--facts", facts_path)
        self.assertEqual(code, 1)
        self.assertIn("[FAIL] 待補", out)
        self.assertEqual(out.count("[FAIL]"), 1, out)
        code, out = run_check(self.html, "--facts", facts_path, "--allow-pending")
        self.assertEqual(code, 0, out)

    def test_every_module_builds_cleanly(self):
        content = copy.deepcopy(self.content)
        content["modules"] = ALL_MODULES
        facts = copy.deepcopy(self.facts)
        facts["database"] = {"name": "orders", "schema": "orders", "prefix": "ord"}
        facts["migrations"] = {"compatibility": "restore-plan", "notes": "新增欄位"}
        facts["routes"] = facts["routes"] + [{"method": "GET", "path": "/api/heartbeat", "func": "hb", "doc": "", "guard": False, "source": "x.py:1"}]
        facts["job"] = None
        with tempfile.TemporaryDirectory() as tmp:
            model, html = build_to(tmp, facts, content)
            code, out = run_check(html, "--allow-pending")
            self.assertEqual(code, 0, out)
            self.assertGreater(len(model["ts"]["entries"]), 25)
            mods = [m["id"] for m in model["ts"]["modules"]]
            for name in ("web", "auth", "services", "database", "people", "agent", "heartbeat"):
                self.assertIn(name, mods)

    def test_web_only_has_rollback_and_shared(self):
        facts = copy.deepcopy(self.facts)
        facts["services"] = []
        facts["detected"]["kinds"] = ["web", "auth"]
        model = build_manual.build_model(facts, copy.deepcopy(self.content))
        self.assertIn("ops-rollback", {o["id"] for o in model["ops"]})
        self.assertIn("shared", {n["id"] for n in model["arch"]["nodes"]})
        self.assertNotIn("flow-worker", {f["id"] for f in model["flows"]})


class CheckManualBehaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.path.isdir(SAMPLE_APP):
            raise unittest.SkipTest("找不到範例專案")
        cls.facts = extract_facts.extract(SAMPLE_APP)
        cls.content = load(os.path.join(SAMPLE, "content.json"))
        cls.content["contacts"] = [{"id": c, "name": "測試人員", "how": "分機 0000"} for c in ("dev", "biz", "infra", "ad")]
        cls.content.pop("sample", None)

    def build(self, tmp, content=None, facts=None):
        return build_to(tmp, facts or self.facts, content or self.content)

    def test_clean_manual_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, html = self.build(tmp)
            facts_path = os.path.join(tmp, "f.json")
            with open(facts_path, "w", encoding="utf-8") as fh:
                json.dump(self.facts, fh, ensure_ascii=False)
            code, out = run_check(html, "--facts", facts_path)
            self.assertEqual(code, 0, out)
            self.assertIn("待補", out)

    def test_pending_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            content = copy.deepcopy(self.content)
            content["overview"]["purpose"] = "待補"
            _, html = self.build(tmp, content)
            code, out = run_check(html)
            self.assertEqual(code, 1)
            self.assertIn("[FAIL] 待補", out)

    def test_secret_in_content_blocks(self):
        for leak in ("連線字串 postgresql://app:Sup3rS3cretPw@db01/orders", "password = hunter2hunter2hunter2",
                     "-----BEGIN RSA PRIVATE KEY-----"):
            with tempfile.TemporaryDirectory() as tmp:
                content = copy.deepcopy(self.content)
                content["overview"]["notes"] = [leak]
                _, html = self.build(tmp, content)
                code, out = run_check(html)
                self.assertEqual(code, 1, leak)
                self.assertIn("[FAIL] 機密", out, leak)

    def test_masked_url_is_not_a_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            content = copy.deepcopy(self.content)
            content["overview"]["notes"] = ["連線字串長這樣：postgresql://app:***@db01/orders"]
            _, html = self.build(tmp, content)
            code, out = run_check(html)
            self.assertEqual(code, 0, out)

    def test_unresolved_token_is_replaced_by_pending(self):
        with tempfile.TemporaryDirectory() as tmp:
            content = copy.deepcopy(self.content)
            content["overview"]["notes"] = ["這裡有 {{no_such_variable}}"]
            model, html = self.build(tmp, content)
            self.assertNotIn("{{no_such_variable}}", json.dumps(model, ensure_ascii=False))
            code, out = run_check(html)
            self.assertEqual(code, 1)
            self.assertIn("[FAIL] 待補", out)

    def test_unresolved_token_in_html_is_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, html = self.build(tmp)
            text = read_text(html).replace('"purpose":', '"purpose":"{{oops}}",\"x\":', 1)
            with open(html, "w", encoding="utf-8") as fh:
                fh.write(text)
            code, out = run_check(html, "--allow-pending")
            self.assertEqual(code, 1)
            self.assertIn("{{oops}}", out)

    def test_broken_reference_is_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            model, html = self.build(tmp)
            model["ts"]["entries"][0]["causes"][0]["ref"] = "ops-does-not-exist"
            model["arch"]["edges"].append({"from": "nope", "to": "web", "label": "x"})
            text = read_text(html)
            old = check_manual.DATA_RE.search(text).group(1)
            new = json.dumps(model, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
            with open(html, "w", encoding="utf-8") as fh:
                fh.write(text.replace(old, new))
            code, out = run_check(html, "--allow-pending")
            self.assertEqual(code, 1)
            self.assertIn("ops-does-not-exist", out)
            self.assertIn("nope", out)

    def test_stale_version_is_caught(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, html = self.build(tmp)
            newer = copy.deepcopy(self.facts)
            newer["version"] = "9.9.9"
            newer["env"].append({"key": "NEW_SETTING", "default": "", "desc": "x", "secret": False, "commented": False, "source": "x:1"})
            facts_path = os.path.join(tmp, "f.json")
            with open(facts_path, "w", encoding="utf-8") as fh:
                json.dump(newer, fh, ensure_ascii=False)
            code, out = run_check(html, "--facts", facts_path, "--allow-pending")
            self.assertEqual(code, 1)
            self.assertIn("9.9.9", out)
            self.assertIn("NEW_SETTING", out)

    def test_script_breakers_in_content_are_escaped(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, base_html = self.build(tmp)
            base = read_text(base_html)
            content = copy.deepcopy(self.content)
            content["overview"]["notes"] = ["</script><script>alert(1)</script><!-- x -->"]
            _, html = self.build(tmp, content)
            text = read_text(html)
            self.assertEqual(text.count("</script>"), base.count("</script>"), "資料裡的 </script> 沒有被跳脫")
            raw = check_manual.DATA_RE.search(text).group(1)
            self.assertNotIn("<!--", raw)
            data = json.loads(raw)
            self.assertIn("</script><script>alert(1)</script><!-- x -->", data["overview"]["notes"][0])

    def test_not_a_manual(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "x.html")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("<html></html>")
            code, out = run_check(path)
            self.assertEqual(code, 1)
            self.assertIn("manual-data", out)


class ExtractSecrets(unittest.TestCase):
    def test_secrets_never_leave_the_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, ".env.example"), "w", encoding="utf-8") as fh:
                fh.write("# 資料庫\nDATABASE_URL=postgresql://svc:RealPassw0rd@db01:5432/orders\nSECRET_KEY=abcdef0123456789abcdef0123456789\nAPI_KEY=sk-live-123456\nSMTP_PASSWORD=hunter2\nPAGE_SIZE=20\n")
            with open(os.path.join(tmp, "app.py"), "w", encoding="utf-8") as fh:
                fh.write("print('hello')\n")
            facts = extract_facts.extract(tmp)
            dump = json.dumps(facts, ensure_ascii=False)
            for secret in ("RealPassw0rd", "abcdef0123456789", "sk-live-123456", "hunter2"):
                self.assertNotIn(secret, dump)
            env = {e["key"]: e for e in facts["env"]}
            self.assertTrue(env["SECRET_KEY"]["secret"] and env["SECRET_KEY"]["default"] == "")
            self.assertEqual(env["PAGE_SIZE"]["default"], "20")
            self.assertIn("***", env["DATABASE_URL"]["default"])

    def test_extraction_does_not_execute_project_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            marker = os.path.join(tmp, "executed.txt")
            with open(os.path.join(tmp, "evil.py"), "w", encoding="utf-8") as fh:
                fh.write("open(%r, 'w').write('x')\n" % marker)
            extract_facts.extract(tmp)
            self.assertFalse(os.path.exists(marker))


@unittest.skipUnless(os.path.isfile(JOB_SCAFFOLD), "找不到 python-job-packaging 的 scaffold")
class JobProject(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.proj = os.path.join(cls.tmp.name, "proj")
        subprocess.run([sys.executable, "-I", JOB_SCAFFOLD, cls.proj, "--app", "meter_sync", "--db", "sqlserver", "--prefix", "MTR",
                        "--task-name", "MeterSync", "--description", "電表資料同步"], check=True, capture_output=True)
        cls.facts = extract_facts.extract(cls.proj)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_facts(self):
        f, j = self.facts, self.facts["job"]
        self.assertEqual(f["detected"]["kinds"], ["job"])
        self.assertEqual(f["application"], "meter_sync")
        self.assertEqual(f["version"], "0.1.0")
        self.assertEqual((j["taskName"], j["prefix"], j["appDirName"], j["db"], j["intervalMinutes"]), ("MeterSync", "MTR", "MeterSync", "sqlserver", 5))
        self.assertEqual(j["commands"], ["run", "dryrun", "selfcheck"])
        self.assertFalse([g for g in f["gaps"] if "deployment.json" in g])

    def test_manual(self):
        content = build_manual.init_content(self.facts)
        self.assertEqual(content["variables"]["runas"], "待補")
        self.assertNotIn("MTR_SQL_SERVER", content["config"])        # 內建知識庫已有說明，不必再要求補
        model = build_manual.build_model(self.facts, content)
        self.assertEqual(model["meta"]["kinds"], ["job"])
        self.assertEqual({n["id"] for n in model["arch"]["nodes"]}, {"scheduler", "job", "jobfiles", "jobdb"})
        self.assertEqual({e["to"] for e in model["arch"]["edges"]}, {"job", "jobfiles", "jobdb"})
        self.assertEqual(len(model["ts"]["entries"]), 14)
        ids = {o["id"] for o in model["ops"]}
        self.assertTrue({"ops-job-pause", "ops-job-runnow", "ops-job-rollback", "ops-bundle"} <= ids)
        self.assertNotIn("ops-rollback", ids)                        # 網站／服務的回滾不適用
        self.assertEqual(model["injected"], [])
        self.assertEqual(model["endpoints"], [])
        text = json.dumps(model, ensure_ascii=False)
        self.assertIn("Get-ScheduledTask -TaskName 'MeterSync'", text)
        self.assertIn("D:\\\\Jobs\\\\meter_sync\\\\app\\\\meter_sync.exe", text)
        self.assertNotIn("IIS", json.dumps(model["ts"]["entries"], ensure_ascii=False))
        self.assertNotIn("D:\\\\WebServices", text)
        desc = {c["key"]: c["desc"] for c in model["config"]}
        self.assertNotIn("待補", desc["MTR_SQL_DATABASE"])
        self.assertEqual({c["restart"] for c in model["config"]}, {"否，下次排程執行時生效"})
        self.assertEqual(model["gaps"], [])

    def test_check_passes_with_runas_and_rollback_filled(self):
        content = build_manual.init_content(self.facts)
        content["variables"]["runas"] = "SYSTEM"
        content["variables"]["rollback"] = "沒有舊做法"
        content["overview"] = {k: "測試說明" for k in ("purpose", "users", "impact", "upstream", "downstream")}
        content["overview"]["notes"] = []
        content["flows"] = {"add": []}
        content["contacts"] = [{"id": c, "name": "測試人員", "how": "分機 0000"} for c in ("dev", "biz", "infra", "dba", "up")]
        with tempfile.TemporaryDirectory() as tmp:
            _, html = build_to(tmp, self.facts, content)
            facts_path = os.path.join(tmp, "f.json")
            with open(facts_path, "w", encoding="utf-8") as fh:
                json.dump(self.facts, fh, ensure_ascii=False)
            code, out = run_check(html, "--facts", facts_path)
            self.assertEqual(code, 0, out)

    def test_job_without_database(self):
        facts = copy.deepcopy(self.facts)
        facts["job"]["db"] = ""
        model = build_manual.build_model(facts, build_manual.init_content(facts))
        ids = {n["id"] for n in model["arch"]["nodes"]}
        self.assertNotIn("jobdb", ids)
        self.assertIn("ext-source", ids)                             # 沒有資料庫時，資料來源要人補
        self.assertNotIn("job-db-connect", {e["id"] for e in model["ts"]["entries"]})
        self.assertNotIn("dba", {c["id"] for c in model["contacts"]})


class CommandLine(unittest.TestCase):
    def test_build_and_check_cli(self):
        if not os.path.isdir(SAMPLE_APP):
            self.skipTest("找不到範例專案")
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "m.html")
            facts = os.path.join(tmp, "f.json")
            r = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "extract_facts.py"), SAMPLE_APP, "-o", facts], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            r = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "build_manual.py"), "--facts", facts, "--init-content", os.path.join(tmp, "c.json")], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            r = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "build_manual.py"), "--facts", facts, "--init-content", os.path.join(tmp, "c.json")], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)                        # 不覆寫既有檔案
            r = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "build_manual.py"), "--facts", facts, "--content", os.path.join(tmp, "c.json"), "-o", out], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            r = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "check_manual.py"), out, "--facts", facts], capture_output=True, text=True)
            self.assertEqual(r.returncode, 1)                        # 初稿全是待補，不能定稿
            self.assertIn("[FAIL] 待補", r.stdout)
            r = subprocess.run([sys.executable, "-I", os.path.join(SCRIPTS, "check_manual.py"), out, "--facts", facts, "--allow-pending", "--json"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertEqual(json.loads(r.stdout)["failed"], 0)


if __name__ == "__main__":
    unittest.main()
