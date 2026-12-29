"""提出処理のテスト。kibaco の画面を再現した模擬サイトだけを使い、本物の kibaco には接続しない。

  python -m unittest discover tests
"""
import json
import re
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import sync_playwright

import kibaco
import submit

TOOL = "/portal/site/2026X/tool/t1"


class FakeKibaco(BaseHTTPRequestHandler):
    mode = "ok"
    status = "未提出"
    kind = "ATTACHMENT_ONLY_ASSIGNMENT_SUBMISSION"
    text = ""
    tests: list = []
    attached: list = []
    submitted: list = []
    post_count = 0

    def log_message(self, *args):
        pass

    def _send(self, body, kind="text/html"):
        data = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _list(self):
        cls = FakeKibaco
        rows = "".join(
            f'<tr><td headers="title"><a href="{TOOL}?assignmentReference=/assignment/a/2026X/{i}'
            f'&sakai_action=doView_submission">{t}</a></td><td headers="status">\n {s}\n</td></tr>'
            for i, t, s in (("a1", "期末レポート", cls.status), ("a2", "別の課題", "提出済 2026/12/01 10:00")))
        self._send(f"<table><tr><th>課題</th></tr>{rows}</table>")

    def _form(self):
        cls = FakeKibaco
        files = "".join(f"<li>{n} (1 KB)</li>" for n in cls.attached) or "添付ファイルはありません"
        title = "違う課題" if cls.mode == "wrong_title" else "期末レポート"
        pledge = '<input type="checkbox">' if cls.mode == "pledge" else ""
        area = f'<textarea name="{submit.TEXT_FIELD}"></textarea>' if cls.kind in submit.TEXT_KINDS else ""
        self._send(f"""<h3>{title}</h3><form id="addSubmissionForm" method="post" action="{TOOL}"
            enctype="multipart/form-data"><input type="hidden" name="option" id="option">{pledge}{area}
            <div id="attachmentspanel">{files}<input type="file" name="upload" id="clonableUpload"
            onchange="var f=document.getElementById('addSubmissionForm');
            f.action='{TOOL}?sakai_action=doAttachUpload#attachmentspanel';f.submit()"></div>
            <input type="button" id="confirm" value="提出" onclick="
            document.getElementById('option').value='confirm';
            document.getElementById('addSubmissionForm').submit()"></form>""")

    def do_GET(self):
        if self.path.endswith("pages.json"):
            self._send(json.dumps([{"tools": [{"toolId": "sakai.assignment.grades", "id": "t1"},
                                          {"toolId": "sakai.samigo", "id": "t2"}]}]),
                       "application/json")
        elif self.path.startswith("/direct/site.json"):
            self._send(json.dumps({"site_collection": [{"id": "2026X", "title": "授業X"}]}), "application/json")
        elif self.path.startswith("/direct/assignment/my.json"):
            now = time.time()
            base = {"context": "2026X", "submissionType": FakeKibaco.kind,
                    "openTime": {"epochSecond": now - 100}}
            self._send(json.dumps({"assignment_collection": [
                {**base, "id": "a2", "title": "別の課題", "dueTime": {"epochSecond": now + 900}},
                {**base, "id": "a1", "title": "期末レポート", "dueTime": {"epochSecond": now + 500}},
                {**base, "id": "a0", "title": "終了済み", "dueTime": {"epochSecond": now - 5}},
            ]}), "application/json")
        elif self.path.startswith("/direct/sam_pub/"):
            self._send(json.dumps({"sam_pub_collection": FakeKibaco.tests}), "application/json")
        elif "/t2" in self.path:
            self._send("""<table id="f:selectTable"><tbody><tr><td><a href="#"
                onclick="x({'publishedId':'7'})">週1</a></td></tr></tbody></table>
                <table id="f:reviewTable"><tbody><tr><td>週2</td><td>済</td></tr></tbody></table>""")
        elif "doView_submission" in self.path:
            self._form()
        else:
            self._list()

    def do_POST(self):
        cls = FakeKibaco
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if "doAttachUpload" in self.path:
            name = re.search(rb'filename="([^"]*)"', body).group(1).decode("utf-8")
            if cls.mode != "upload_fails":
                cls.attached.append(name)
            self._form()
            return
        if b"\r\nconfirm\r\n" in body:
            # 1 回目の「提出」は下書きの保存だけで、確認画面が出る
            if cls.mode == "confirm_page_fails":
                self._form()
                return
            cls.status = "ドラフト - 進行中"
            shown = "" if cls.mode == "confirm_no_file" else "、".join(cls.attached)
            found = re.search(rb'name="Assignment.view_submission_text"\r\n\r\n(.*?)\r\n--', body, re.S)
            cls.text = found.group(1).decode("utf-8") if found else ""
            shown += "<p>違う内容</p>" if cls.mode == "text_broken" else cls.text
            ref = "a2" if cls.mode == "confirm_wrong_id" else "a1"
            self._send(f"""<h3>提出確認</h3>{shown}<form id="addSubmissionForm" method="post" action="{TOOL}"
                enctype="multipart/form-data">
                <input type="hidden" name="assignmentId" value="/assignment/a/2026X/{ref}">
                <input type="hidden" name="option" id="option">
                <input type="button" id="post" value="提出" onclick="
                document.getElementById('option').value='post';
                document.getElementById('addSubmissionForm').submit()"></form>""")
            return
        cls.post_count += 1
        if cls.mode != "post_fails":
            cls.submitted, cls.status = list(cls.attached), "提出済 2026/12/29 09:30"
        if cls.mode == "list_breaks":
            cls.status = ""
        self._send("提出しました")


class SubmitTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeKibaco)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.patches = [mock.patch.object(kibaco, "BASE_URL", f"http://127.0.0.1:{cls.server.server_port}"),
                       mock.patch.object(submit, "log", lambda msg: None)]
        for p in cls.patches:
            p.start()
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel="msedge" if sys.platform == "win32" else "chrome")
        cls.files = []
        for name in ("レポート が最終.pdf", "資料 (2).docx"):
            path = Path(cls.tmp.name) / name
            path.write_bytes(b"test")
            cls.files.append(path)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        for p in cls.patches:
            p.stop()
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def setUp(self):
        FakeKibaco.mode, FakeKibaco.status = "ok", "未提出"
        FakeKibaco.kind, FakeKibaco.text = "ATTACHMENT_ONLY_ASSIGNMENT_SUBMISSION", ""
        FakeKibaco.tests = []
        FakeKibaco.attached, FakeKibaco.submitted, FakeKibaco.post_count = [], [], 0
        self.ctx = self.browser.new_context()
        self.addCleanup(self.ctx.close)
        self.items = submit.fetch_items(self.ctx, {"site_prefixes": ["2026"]})

    def run_mode(self, mode, error, confirms):
        FakeKibaco.mode = mode
        with self.assertRaises(error) as caught:
            submit.submit_files(self.ctx, self.items[0], self.files)
        self.assertEqual(FakeKibaco.post_count, confirms)
        return str(caught.exception)

    def test_list(self):
        self.assertEqual([(i.id, i.status) for i in self.items],
                         [("a1", "未提出"), ("a2", "提出済 2026/12/01 10:00")])
        self.assertEqual(self.items[0].blocked_reason, "")
        self.assertTrue(self.items[1].blocked_reason)

    def test_submit(self):
        status = submit.submit_files(self.ctx, self.items[0], self.files)
        self.assertTrue(status.startswith("提出済"))
        self.assertEqual(FakeKibaco.submitted, [f.name for f in self.files])
        self.assertEqual(FakeKibaco.post_count, 1)

    def test_already_submitted(self):
        # 一覧を読んだあとに、別の場所から提出された場合
        FakeKibaco.status = "提出済 2026/12/29 09:00"
        self.run_mode("ok", submit.SubmitError, 0)

    def test_leftover_attachment(self):
        FakeKibaco.attached = ["古い.pdf"]
        self.run_mode("ok", submit.SubmitError, 0)

    def test_stops_before_submit(self):
        for mode in ("wrong_title", "pledge", "upload_fails",
                     "confirm_page_fails", "confirm_no_file", "confirm_wrong_id"):
            with self.subTest(mode):
                FakeKibaco.status, FakeKibaco.attached = "未提出", []
                self.run_mode(mode, submit.SubmitError, 0)

    def test_post_fails(self):
        self.assertIn("ドラフト", self.run_mode("post_fails", submit.SubmitError, 1))

    def test_result_unknown(self):
        self.run_mode("list_breaks", submit.SubmitUnknown, 1)

    def text_item(self, kind):
        FakeKibaco.kind = kind
        return submit.fetch_items(self.ctx, {"site_prefixes": ["2026"]})[0]

    def test_text_only(self):
        item = self.text_item("TEXT_ONLY_ASSIGNMENT_SUBMISSION")
        text = "1行目 <b>太字ではない</b> & 記号\n\n3行目"
        status = submit.submit_files(self.ctx, item, [], text=text)
        self.assertTrue(status.startswith("提出済"))
        self.assertEqual(FakeKibaco.text, submit.text_to_html(text))
        with self.assertRaises(submit.SubmitError):
            submit.check_files(item, self.files, text)

    def test_text_and_file(self):
        item = self.text_item("TEXT_AND_ATTACHMENT_ASSIGNMENT_SUBMISSION")
        submit.submit_files(self.ctx, item, self.files, text="本文")
        self.assertEqual((FakeKibaco.submitted, FakeKibaco.text), ([f.name for f in self.files], "<p>本文</p>"))

    def test_text_mismatch(self):
        item = self.text_item("TEXT_ONLY_ASSIGNMENT_SUBMISSION")
        FakeKibaco.mode = "text_broken"
        with self.assertRaises(submit.SubmitError):
            submit.submit_files(self.ctx, item, [], text="本文")
        self.assertEqual(FakeKibaco.post_count, 0)

    def test_tests_in_list(self):
        now = time.time() * 1000
        base = {"startDate": now - 1000, "dueDate": now + 9e6}
        FakeKibaco.tests = [
            {**base, "publishedAssessmentId": 7, "title": "週1"},
            {**base, "publishedAssessmentId": 8, "title": "週2"},
            {**base, "publishedAssessmentId": 9, "title": "未公開", "startDate": now + 1e6},
            {**base, "publishedAssessmentId": 10, "title": "終了", "dueDate": now - 1},
        ]
        items = [i for i in submit.fetch_items(self.ctx, {"site_prefixes": ["2026"]}) if i.is_test]
        self.assertEqual([(i.id, i.status, bool(i.blocked_reason)) for i in items],
                         [("test-7", "未提出", False), ("test-8", "提出済", True)])

    def test_bad_files(self):
        item = self.items[0]
        empty = Path(self.tmp.name) / "空.txt"
        empty.touch()
        for files in ([], [empty], [Path(self.tmp.name) / "ない.pdf"], self.files[:1] * 2, self.files * 3):
            with self.subTest(files), self.assertRaises(submit.SubmitError):
                submit.check_files(item, files)


if __name__ == "__main__":
    unittest.main()
