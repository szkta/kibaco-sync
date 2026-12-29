"""kibaco の課題にファイルを提出する処理。

学生が提出するための API はないので、提出画面を裏で開いて操作する。
誤提出を防ぐため、少しでも想定と違う画面なら「提出」を押す前に中止する。
"""
from __future__ import annotations

import html
import os
import re
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import attachments
import kibaco
import quiz
from paths import LOCK_FILE
from sync import _acquire_lock, log, site_dir, target_sites

MAX_FILES = 5  # kibaco 側の上限
# このアプリから提出できる種類と、添付できるファイル数
FILE_LIMITS = {
    "ATTACHMENT_ONLY_ASSIGNMENT_SUBMISSION": MAX_FILES,
    "SINGLE_ATTACHMENT_SUBMISSION": 1,
    "TEXT_AND_ATTACHMENT_ASSIGNMENT_SUBMISSION": MAX_FILES,
}
TEXT_KINDS = {"TEXT_ONLY_ASSIGNMENT_SUBMISSION", "TEXT_AND_ATTACHMENT_ASSIGNMENT_SUBMISSION"}
TEXT_FIELD = "Assignment.view_submission_text"  # 本文欄の名前（CKEditor）
NOT_SUBMITTED = "未提出"
SUBMITTED = "提出済"
DRAFT = "ドラフト"
NO_ATTACHMENT = "添付ファイルはありません"


class SubmitError(Exception):
    """提出できなかったとき（kibaco には提出されていない）。"""


class SubmitUnknown(Exception):
    """「提出」を押したあと、提出できたかを確かめられなかったとき。"""


@dataclass
class Item:
    """受付中の課題 1 件。"""
    id: str
    site: str
    course: str
    title: str
    kind: str
    due: float
    close: float
    tool: str = ""
    status: str = "不明"

    @property
    def max_files(self) -> int:
        return FILE_LIMITS.get(self.kind, 0)

    @property
    def is_test(self) -> bool:
        return self.id.startswith(quiz.ID_PREFIX)

    @property
    def has_text(self) -> bool:
        return self.kind in TEXT_KINDS

    @property
    def blocked_reason(self) -> str:
        """アプリから提出できない理由（提出できるなら空文字）。"""
        if self.is_test:
            return "" if self.status.startswith((NOT_SUBMITTED, "提出済（")) else f"このテストは「{self.status}」です。"
        if not self.max_files and not self.has_text:
            return "アプリからの提出に対応していない種類の課題です。kibaco で提出してください。"
        if self.status.startswith(SUBMITTED):
            return "提出済みです。再提出は kibaco で行ってください。"
        if self.status != NOT_SUBMITTED:
            return f"状態が「{self.status}」です。kibaco で確認してください。"
        return ""

    @property
    def url(self) -> str:
        """課題一覧の URL（tool-reset で、前に開いた画面ではなく一覧に戻す）。"""
        if not self.tool:
            return f"{kibaco.BASE_URL}/portal/site/{self.site}"
        return f"{kibaco.BASE_URL}/portal/site/{self.site}/tool-reset/{self.tool}"


def _norm(text: str) -> str:
    """空白と Unicode の表記ゆれ（Mac の濁点など）をそろえる。"""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", text)).strip()


def first_line(e: Exception) -> str:
    """Playwright のエラー文には Cookie などが含まれるので 1 行目だけ使う。"""
    return (str(e).splitlines() or [""])[0][:200]


@contextmanager
def _session(progress, wait_sec: int = 300, headless: bool = True):
    """自動同期と重ならないように順番を待ち、ログイン済みのブラウザを返す。"""
    deadline = time.time() + wait_sec
    while not _acquire_lock():
        if time.time() > deadline:
            raise SubmitError("自動同期が終わらないため中止しました。急ぐときは kibaco から直接提出してください。")
        progress("自動同期が終わるのを待っています…")
        time.sleep(2)
    try:
        progress("kibaco に接続しています…")
        with kibaco.open_context(headless=headless) as ctx:
            kibaco.ensure_login(ctx)
            yield ctx
    finally:
        # 自分が取ったロックだけを外す
        if LOCK_FILE.exists() and LOCK_FILE.read_text(encoding="utf-8") == str(os.getpid()):
            LOCK_FILE.unlink(missing_ok=True)


# ---------------- 一覧 ----------------

def find_tool(ctx, site: str, tool_id: str = "sakai.assignment.grades") -> str:
    for page in kibaco.get_json(ctx, f"/direct/site/{site}/pages.json"):
        for tool in page.get("tools") or []:
            if tool.get("toolId") == tool_id:
                return tool["id"]
    return ""


def _read_statuses(page, item: Item) -> dict[str, tuple[str, str]]:
    """授業の課題一覧を開き、{リンク先: (課題名, 状態)} を返す。"""
    page.goto(item.url, wait_until="domcontentloaded", timeout=60_000)
    rows = page.eval_on_selector_all("tr", """trs => trs.map(tr => {
        const a = tr.querySelector('td[headers=title] a[href]');
        const s = tr.querySelector('td[headers=status]');
        return a && s ? [a.href, a.innerText, s.innerText] : null;
    }).filter(Boolean)""")
    return {href: (_norm(title), _norm(status)) for href, title, status in rows}


def _find_row(rows: dict, item: Item) -> tuple[str, str] | None:
    """一覧から課題を ID で探し、(リンク先, 状態) を返す。"""
    hits = [(href, status) for href, (_, status) in rows.items() if item.id in href]
    return hits[0] if len(hits) == 1 else None


def fetch_items(ctx, cfg: dict) -> list[Item]:
    """受付中の課題を締切の早い順に、提出状況つきで返す。"""
    sites = target_sites(ctx, cfg)
    now = time.time()
    sec = lambda a, key: (a.get(key) or {}).get("epochSecond") or 0
    items = []
    for a in kibaco.get_json(ctx, "/direct/assignment/my.json").get("assignment_collection", []):
        close = sec(a, "closeTime") or sec(a, "dueTime")
        if a.get("context") not in sites or a.get("draft") or sec(a, "openTime") > now or close <= now:
            continue
        if a.get("submissionType") == "NON_ELECTRONIC_ASSIGNMENT_SUBMISSION":
            continue  # 紙などで提出する課題
        items.append(Item(a["id"], a["context"], sites[a["context"]], _norm(a["title"]),
                          a.get("submissionType") or "", sec(a, "dueTime") or close, close))
    for t in quiz.fetch_tests(ctx, sites)[0]:
        due = sec(t, "dueTime") or float("inf")
        if due > now:
            items.append(Item(t["id"], t["context"], sites[t["context"]], "【テスト】" + _norm(t["title"]),
                              "", due, due))
    items.sort(key=lambda i: i.due)

    page = ctx.new_page()
    pages: dict[str, tuple[str, dict]] = {}
    for item in items:
        if item.is_test:
            try:
                item.tool = find_tool(ctx, item.site, quiz.TOOL_ID)
                item.status = quiz.read_status(page, item.url, item.id, item.title.removeprefix("【テスト】"))
            except Exception as e:
                log(f"テストの状態を読み取れませんでした（{item.course}）: {first_line(e)}")
            continue
        if item.site not in pages:
            item.tool, rows = find_tool(ctx, item.site), {}
            if item.tool:
                try:
                    rows = _read_statuses(page, item)
                except Exception as e:
                    log(f"提出状況を読み取れませんでした（{item.course}）: {first_line(e)}")
            pages[item.site] = (item.tool, rows)
        item.tool, rows = pages[item.site]
        row = _find_row(rows, item)
        if row:
            item.status = row[1]
    page.close()
    return items


def list_items(cfg: dict, progress=lambda msg: None) -> list[Item]:
    with _session(progress) as ctx:
        progress("課題を読み込んでいます…")
        return fetch_items(ctx, cfg)


# ---------------- 提出 ----------------

def check_files(item: Item, files: list[Path], text: str = "") -> None:
    """提出できる内容かを確かめる。"""
    if text.strip() and not item.has_text:
        raise SubmitError("この課題には本文を入力できません。")
    if not files and not text.strip():
        raise SubmitError("提出するファイルを選ぶか、本文を入力してください。" if item.has_text and item.max_files
                          else "本文を入力してください。" if item.has_text else "提出するファイルを選んでください。")
    if len(files) > item.max_files:
        raise SubmitError("この課題にはファイルを添付できません。" if not item.max_files else f"この課題に添付できるのは {item.max_files} ファイルまでです。")
    if len({_norm(f.name) for f in files}) != len(files):
        raise SubmitError("同じ名前のファイルが含まれています。名前を変えてください。")
    for f in files:
        if not f.is_file():
            raise SubmitError(f"ファイルが見つかりません: {f}")
        if f.stat().st_size == 0:
            raise SubmitError(f"中身が空のファイルです: {f.name}")


def _attachment_text(page) -> str:
    return _norm(page.locator("#attachmentspanel").inner_text(timeout=20_000))


def _error_banner(page) -> str:
    try:
        texts = page.locator(".sak-banner-error:visible, .alertMessage:visible").all_inner_texts()
        return _norm(" ".join(texts))[:200]
    except Exception:
        return ""


def _squash(text: str) -> str:
    """本文の照合用に、空白をすべて取り除く。"""
    return re.sub(r"[\s\u200b]+", "", unicodedata.normalize("NFC", text))


def text_to_html(text: str) -> str:
    """入力された文章を、改行を保ったまま HTML にする。"""
    lines = [html.escape(line) for line in text.strip("\n").replace("\r\n", "\n").split("\n")]
    return "".join(f"<p>{line or '&nbsp;'}</p>" for line in lines)


def _fill_text(page, text: str) -> None:
    """本文欄に入力する。kibaco の編集欄（CKEditor）があればそこへ、なければ textarea へ入れる。"""
    area = page.locator(f'textarea[name="{TEXT_FIELD}"]')
    if area.count() != 1:
        raise SubmitError("本文の入力欄が見つかりませんでした。")
    page.wait_for_function("""name => !window.CKEDITOR || !CKEDITOR.instances[name]
        || CKEDITOR.instances[name].status === 'ready'""", arg=TEXT_FIELD, timeout=30_000)
    shown = page.evaluate("""([name, value]) => new Promise(resolve => {
        const area = document.getElementsByName(name)[0];
        const show = v => { const d = new DOMParser().parseFromString(v, 'text/html'); return d.body.textContent; };
        const editor = window.CKEDITOR && CKEDITOR.instances[name];
        if (!editor) { area.value = value; resolve(show(area.value)); return; }
        editor.setData(value, () => { editor.updateElement(); resolve(show(area.value)); });
    })""", [TEXT_FIELD, text_to_html(text)])
    if _squash(shown) != _squash(text):
        raise SubmitError("本文を正しく入力できませんでした。")


def _prepare(page, item: Item, files: list[Path], text: str, progress) -> None:
    """提出画面を開いてファイルを添付する（「提出」はまだ押さない）。"""
    row = _find_row(_read_statuses(page, item), item)
    if not row:
        raise SubmitError("課題一覧でこの課題が見つかりませんでした。")
    href, status = row
    if status != NOT_SUBMITTED:
        raise SubmitError(f"状態が「{status}」に変わっています。kibaco で確認してください。")
    page.goto(href, wait_until="domcontentloaded", timeout=60_000)
    if page.locator("#addSubmissionForm").count() != 1:
        raise SubmitError("提出画面を開けませんでした。")
    if _norm(item.title) not in _norm(page.locator("body").inner_text()):
        raise SubmitError("開いた画面の課題名が一致しませんでした。")
    if item.max_files and NO_ATTACHMENT not in _attachment_text(page):
        raise SubmitError("以前に添付したファイルが残っています。kibaco で確認してください。")
    extra = page.locator("#addSubmissionForm input[type=checkbox]:visible, "
                         f'#addSubmissionForm textarea:visible:not([name="{TEXT_FIELD}"])')
    if extra.count() or (not item.has_text and page.locator(f'textarea[name="{TEXT_FIELD}"]').count()):
        raise SubmitError("同意のチェックなど、アプリで入力できない項目がある課題です。kibaco で提出してください。")

    for n, f in enumerate(files, 1):
        progress(f"添付しています（{n}/{len(files)}）: {f.name}")
        # ファイルを選ぶと、その場で添付として送られて画面が読み込み直される
        with page.expect_navigation(wait_until="domcontentloaded", timeout=300_000):
            page.locator("#clonableUpload").set_input_files(str(f), timeout=20_000)
        if _norm(f.name) not in _attachment_text(page):
            raise SubmitError(f"添付できませんでした: {f.name}　{_error_banner(page)}".strip())
    attached = _attachment_text(page) if files else ""
    missing = [f.name for f in files if _norm(f.name) not in attached]
    if missing:
        raise SubmitError("添付されていないファイルがあります: " + "、".join(missing))
    if text.strip():
        # 添付のたびに画面が読み込み直されるので、本文は最後に入れる
        progress("本文を入力しています…")
        _fill_text(page, text)
    button = page.locator("#confirm")
    if button.count() != 1 or not button.is_enabled():
        raise SubmitError("「提出」ボタンが見つからないか、押せない状態です。")
    if time.time() >= item.close:
        raise SubmitError("受付が終了しました。")


def _open_confirmation(page, item: Item, files: list[Path], text: str = "") -> None:
    """提出画面の「提出」を押して確認画面に進む（この時点では下書きの保存だけ）。"""
    left = "kibaco に下書きとして残っている場合があります。"
    with page.expect_navigation(wait_until="domcontentloaded", timeout=120_000):
        page.locator("#confirm").click(timeout=20_000)
    button = page.locator("#post")
    if button.count() != 1 or not button.is_enabled():
        raise SubmitError(f"提出の確認画面に進めませんでした。{left}{_error_banner(page)}")
    # 確認画面には課題の ID が入っているので、別の課題でないことを確かめる
    if item.id not in page.locator("#addSubmissionForm [name=assignmentId]").first.input_value():
        raise SubmitError(f"確認画面の課題が一致しませんでした。{left}")
    body = page.locator("body").inner_text()
    if any(_norm(f.name) not in _norm(body) for f in files):
        raise SubmitError(f"確認画面に添付したファイルが見当たりませんでした。{left}")
    if _squash(text) not in _squash(body):
        raise SubmitError(f"確認画面の本文が、入力した内容と一致しませんでした。{left}")


def submit_files(ctx, item: Item, files: list[Path], progress=lambda msg: None, text: str = "") -> str:
    """ファイルと本文を提出し、提出後の状態（例: 提出済 2026/12/29 09:30）を返す。"""
    if item.blocked_reason:
        raise SubmitError(item.blocked_reason)
    if item.is_test:
        raise SubmitError("テストは専用の画面で解答してください。")
    check_files(item, files, text)
    page = ctx.new_page()
    try:
        progress("提出画面を開いています…")
        try:
            _prepare(page, item, files, text, progress)
            _open_confirmation(page, item, files, text)
        except SubmitError:
            raise
        except Exception as e:
            raise SubmitError(f"提出画面の操作に失敗しました: {first_line(e)}") from e

        progress("提出しています…")
        try:
            # 二重提出を避けるため、押すのは 1 回だけ。成否は下で一覧を見て判定する
            with page.expect_navigation(wait_until="domcontentloaded", timeout=120_000):
                page.locator("#post").click(timeout=20_000)
        except Exception as e:
            log(f"提出ボタンの応答を確認できませんでした: {first_line(e)}")
        banner = _error_banner(page)

        progress("提出できたか確認しています…")
        status = ""
        for _ in range(3):
            try:
                row = _find_row(_read_statuses(page, item), item)
                status = row[1] if row else ""
            except Exception:
                status = ""
            if status.startswith(SUBMITTED):
                return status
            time.sleep(3)
        if status == NOT_SUBMITTED or status.startswith(DRAFT):
            raise SubmitError(f"kibaco の状態が「{status}」のままです。{banner}")
        raise SubmitUnknown(
            "提出できたか確認できませんでした。必ず kibaco を開いて確認してください。"
            + (f"（状態: {status}）" if status else ""))
    finally:
        page.close()


def submit(item: Item, files: list[Path], progress=lambda msg: None, text: str = "") -> str:
    """ブラウザの起動から提出の確認までをまとめて行う。"""
    names = "、".join([f.name for f in files] + ([f"本文 {len(text.strip())} 文字"] if text.strip() else []))
    status = ""
    try:
        with _session(progress) as ctx:
            status = submit_files(ctx, item, files, progress, text)
    except Exception as e:
        if not status:  # 提出の確認が済んだあとの、ブラウザを閉じるときの失敗は無視する
            log(f"[提出] 失敗: {item.course} / {item.title}: {first_line(e)}")
            raise
    log(f"[提出] {status}: {item.course} / {item.title}（{names}）")
    return status


def open_test(item: Item, cfg: dict, progress=lambda msg: None) -> list[Item]:
    """テストを専用ウィンドウで開き、閉じられたら最新の一覧を返す。"""
    with _session(progress, headless=False) as ctx:
        progress("開いたウィンドウで解答してください。終わったらウィンドウを閉じてください。")
        files = None
        if cfg.get("enable_files", True) and cfg.get("download_dir"):
            files = attachments.TestFiles(ctx, site_dir(Path(cfg["download_dir"]), item.site, item.course)
                                          / attachments.TEST_DIR
                                          / attachments.folder_name(item.title.removeprefix("【テスト】")))
        quiz.answer(ctx, item.url, item.id, files.scan if files else lambda: None)
    return list_items(cfg, progress)


def format_time(sec: float) -> str:
    if sec == float("inf"):
        return "なし"
    return f"{datetime.fromtimestamp(sec):%m/%d %H:%M}"
