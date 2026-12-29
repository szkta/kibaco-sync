"""添付資料の保存のテスト（kibaco には接続しない）。"""
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import sync_playwright

import attachments
import kibaco
import sync

LIST = """<table><tr><th id="attachments">x</th></tr>
<tr><td headers="attachments"><i class="icon-sakai--clip"></i></td><td headers="title"><strong>
<a name="asnActionLink" href="{base}/detail?submissionId=/assignment/s/S1/a1/s9&amp;sakai_action=doView_grade">A</a>
</strong></td></tr>
<tr><td headers="attachments"> &nbsp; </td><td headers="title">
<a href="{base}/none?assignmentReference=/assignment/a/S1/a2&amp;sakai_action=doView_submission">B</a></td></tr></table>"""
DETAIL = """<h4>説明</h4><h4>課題の追加資料：</h4><ul class="attachList"><li><img src="/pdf.gif">
<a href="{base}/access/content/attachment/S1/x/%E8%B3%87%E6%96%99.pdf" target="_blank">資料.pdf</a></li></ul>
<h4>提出した添付ファイル</h4><ul class="attachList"><li><a href="{base}/access/content/mine.docx">mine.docx</a></li></ul>"""
QUIZ = """<form><a href="{base}/access/content/attachment/S1/q/%E5%95%8F%E9%A1%8C.pdf">問題.pdf</a>
<img src="{base}/access/content/attachment/S1/q/fig.png"><a href="{base}/dl">保存</a></form>
<a href="{base}/access/content/group/S1/outside.pdf">フォーム外</a>"""


class Handler(BaseHTTPRequestHandler):
    requests: list = []
    fail = False

    def log_message(self, *args):
        pass

    def do_GET(self):
        Handler.requests.append(self.path)
        base = kibaco.BASE_URL
        headers, code, kind = {}, 200, "text/html; charset=utf-8"
        if self.path.endswith("pages.json"):
            body, kind = '[{"tools": [{"toolId": "sakai.assignment.grades", "id": "t"}]}]', "application/json"
        elif "tool-reset" in self.path:
            body = LIST.format(base=base)
        elif self.path.startswith("/detail"):
            body = DETAIL.format(base=base)
        elif self.path == "/quiz":
            body = QUIZ.format(base=base)
        elif self.path == "/dl":
            body, kind = "download", "application/octet-stream"
            headers["Content-Disposition"] = 'attachment; filename="dl.txt"'
        else:
            body, code, kind = f"data:{self.path}", 500 if Handler.fail else 200, "application/octet-stream"
        self.send_response(code)
        self.send_header("Content-Type", kind)
        for k, v in headers.items():
            self.send_header(k, v)
        data = body.encode()
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class AttachmentTest(unittest.TestCase):
    def setUp(self):
        Handler.requests, Handler.fail = [], False
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        for target, name, value in ((kibaco, "BASE_URL", f"http://127.0.0.1:{server.server_port}"),
                                    (sync, "log", lambda msg: None)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        pw = sync_playwright().start()
        self.addCleanup(pw.stop)
        browser = pw.chromium.launch(channel="msedge" if sys.platform == "win32" else "chrome")
        self.addCleanup(browser.close)
        self.ctx = browser.new_context()

    def files(self):
        return sorted(p.relative_to(self.base).as_posix() for p in self.base.rglob("*") if p.is_file())

    def run_sync(self, state, modified="1"):
        items = [{"id": i, "context": "S1", "title": t, "timeLastModified": modified}
                 for i, t in (("a1", "課題: 1"), ("a2", "課題2"))]
        return attachments.sync_assignments(self.ctx, items, {"S1": "授業"}, self.base, state)

    def test_assignment(self):
        state = {}
        Handler.fail = True
        self.assertEqual(self.run_sync(state), 0)
        self.assertNotIn("assignment:a1", state)  # 失敗したら次の同期でやり直す
        Handler.fail = False
        self.assertEqual(self.run_sync(state), 1)
        self.assertEqual(self.files(), ["その他/授業/_課題添付/課題_ 1/資料.pdf"])
        Handler.requests = []
        self.assertEqual(self.run_sync(state), 0)
        self.assertEqual(Handler.requests, [])  # 変わっていない課題は画面を開かない
        self.assertEqual(self.run_sync(state, "2"), 0)  # 課題文だけの更新では取り直さない
        self.assertEqual(len(self.files()), 1)

    def test_quiz(self):
        page = self.ctx.new_page()
        saver = attachments.TestFiles(self.ctx, self.base)
        page.goto(kibaco.BASE_URL + "/quiz")
        saver.scan()
        saver.scan()
        with page.expect_download():
            page.click("text=保存")
        page.wait_for_timeout(300)
        self.assertEqual(self.files(), sorted(["dl.txt", "fig.png", "問題.pdf"]))
        # 開き直しても同じ資料を増やさない
        attachments.TestFiles(self.ctx, self.base).scan()
        self.assertEqual(len(self.files()), 3)


if __name__ == "__main__":
    unittest.main()
