"""課題とテストの画面に添付された資料の保存。

課題の API（/direct/assignment）は添付があっても空の一覧を返すので、課題の画面から読み取る。
"""
from __future__ import annotations

import re
import time
from html import unescape
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import kibaco

ASSIGNMENT_DIR = "_課題添付"
TEST_DIR = "_テスト添付"
CHECKED = "assignment:"  # 確認済みの課題を記録するときのキー


def file_name(url: str, label: str = "") -> str:
    """リンクの文字がファイル名らしければそれを、違えば URL の末尾を使う。"""
    from sync import safe_name
    tail = unquote(urlparse(url).path.rstrip("/").rsplit("/", 1)[-1])
    label = " ".join(label.split())
    return safe_name(label if Path(label).suffix and Path(label).suffix == Path(tail).suffix else tail)


def folder_name(title: str) -> str:
    """課題名のフォルダ。Windows のパスの長さ制限にかからないよう短めにする。"""
    from sync import safe_name
    return safe_name(safe_name(title)[:50])


def parse_list(html: str) -> dict[str, tuple[str, bool]]:
    """課題一覧の HTML から {課題 ID: (リンク先, 添付の有無)} を返す。"""
    found = {}
    for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", html, re.S):
        title = re.search(r'headers="title".*?href="([^"]+)"', row, re.S)
        mark = re.search(r'headers="attachments"[^>]*>(.*?)</td>', row, re.S)
        link = unescape(title.group(1)) if title else ""
        ident = re.search(r"/assignment/[as]/[^/]+/([^/&?]+)", link)
        if ident:
            found[ident.group(1)] = (link, bool(mark and re.search(r"<(i|img)\b", mark.group(1))))
    return found


def parse_attachments(html: str) -> list[tuple[str, str]]:
    """課題の画面から、教員が付けた「課題の追加資料」だけを [(URL, 表示名)] で返す。"""
    start = re.search(r"<h\d[^>]*>[^<]*(?:追加資料|Additional resources)", html)
    if not start:
        return []
    # 自分の提出ファイルも同じ形で並ぶので、次の見出しより前だけを見る
    rest = html[start.end():]
    rest = re.split(r"<h\d\b", re.sub(r"^[^<]*</h\d>", "", rest), maxsplit=1)[0]
    block = re.search(r"<ul\b[^>]*>(.*?)</ul>", rest, re.S)
    if not block:
        return []
    links = re.findall(r'<a\b[^>]*href="([^"]*/access/[^"]+)"[^>]*>(.*?)</a>', block.group(1), re.S)
    return [(urljoin(kibaco.BASE_URL, unescape(u)), unescape(re.sub(r"<[^>]+>", "", t))) for u, t in links]


def _free_path(dest: Path, url: str, state: dict) -> Path:
    """別の資料と同じ名前になるときは番号を付ける。"""
    known = state.get(url, {}).get("path")
    if known:
        return Path(known)
    used = {v.get("path") for v in state.values() if isinstance(v, dict)}
    path, n = dest, 2
    while str(path) in used:
        path, n = dest.with_name(f"{dest.stem} ({n}){dest.suffix}"), n + 1
    return path


def _get_html(ctx, url: str) -> str:
    res = ctx.request.get(url, timeout=60_000)
    if not res.ok:
        raise RuntimeError(f"画面を開けませんでした（{res.status}）")
    return res.text()


def sync_assignments(ctx, assignments: list[dict], sites: dict[str, str], base: Path, state: dict) -> int:
    """新しい課題と更新された課題だけ画面を読み、添付資料を保存する。"""
    from submit import find_tool, first_line
    from sync import download, log, site_dir
    pending: dict[str, list[dict]] = {}
    for a in assignments:
        opened = (a.get("openTime") or {}).get("epochSecond") or 0
        if opened <= time.time() and state.get(CHECKED + a["id"], {}).get("modified") != str(a.get("timeLastModified")):
            pending.setdefault(a["context"], []).append(a)

    count = 0
    for site, targets in pending.items():
        try:
            tool = find_tool(ctx, site)
            listed = parse_list(_get_html(
                ctx, f"{kibaco.BASE_URL}/portal/site/{site}/tool-reset/{tool}")) if tool else {}
            if tool and not listed:
                raise RuntimeError("課題一覧を読み取れませんでした")
        except Exception as e:
            log(f"  ! 課題の添付を確認できませんでした（{sites[site]}）: {first_line(e)}")
            continue  # 次の同期でもう一度確認する
        for a in targets:
            link, has_files = listed.get(a["id"], ("", False))
            done = True
            if has_files:
                try:
                    files = parse_attachments(_get_html(ctx, link))
                    if not files:
                        log(f"  ! 添付資料を読み取れませんでした: {sites[site]} / {a['title']}")
                    folder = site_dir(base, site, sites[site]) / ASSIGNMENT_DIR / folder_name(a["title"])
                    for url, label in files:
                        dest = _free_path(folder / file_name(url, label), url, state)
                        if download(ctx, url, dest, "attachment", state):
                            log(f"  + {dest}")
                            count += 1
                        done = done and url in state
                except kibaco.LoginRequired as e:
                    log(f"  ! 開けない添付資料です: {a['title']}: {first_line(e)}")
                except Exception as e:
                    log(f"  ! 添付資料を保存できませんでした: {a['title']}: {first_line(e)}")
                    done = False
            if done:
                state[CHECKED + a["id"]] = {"modified": str(a.get("timeLastModified"))}
    return count


class TestFiles:
    """解答中のテスト画面に出た資料を保存する（画面の内容には触れない）。"""

    def __init__(self, ctx, folder: Path):
        self.ctx, self.folder = ctx, folder
        self.seen: set[str] = set()
        self.saved = 0
        ctx.on("page", self._watch)
        for page in ctx.pages:
            self._watch(page)

    def _watch(self, page) -> None:
        page.on("download", self._on_download)

    def _path(self, name: str) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        path, n = self.folder / name, 2
        while path.exists():
            path, n = self.folder / f"{Path(name).stem} ({n}){Path(name).suffix}", n + 1
        return path

    def _done(self, path: Path) -> None:
        from sync import log
        self.saved += 1
        log(f"  + {path}")

    def _on_download(self, item) -> None:
        """リンクを押してダウンロードしたファイル。そのままだとウィンドウを閉じたときに消えてしまう。"""
        from sync import safe_name
        if item.url in self.seen:
            return
        self.seen.add(item.url)
        try:
            path = self._path(safe_name(item.suggested_filename))
            item.save_as(path)
            self._done(path)
        except Exception:
            self.seen.discard(item.url)

    def scan(self) -> None:
        """今の画面にある添付資料のリンク・画像・音声を保存する。"""
        from submit import first_line
        from sync import log
        for page in list(self.ctx.pages):
            try:
                links = page.eval_on_selector_all(
                    "form a[href*='/access/content/'], form img[src*='/access/content/'],"
                    " form audio[src*='/access/content/'], form video[src*='/access/content/'],"
                    " form source[src*='/access/content/']",
                    "es => es.map(e => [e.href || e.src, e.href ? e.innerText : ''])")
            except Exception:
                continue  # 画面の切り替わり途中
            for url, label in links:
                if url in self.seen or not url.startswith(kibaco.BASE_URL + "/"):
                    continue
                self.seen.add(url)
                name = file_name(url, label)
                try:
                    res = self.ctx.request.get(url, timeout=60_000)
                    body = res.body() if res.ok else None
                    if body is None:
                        log(f"  ! テストの資料を取得できませんでした（{res.status}）: {name}")
                    elif not any(p.read_bytes() == body for p in self.folder.glob("*") if p.is_file()):
                        path = self._path(name)
                        path.write_bytes(body)
                        self._done(path)
                except Exception as e:
                    log(f"  ! テストの資料を保存できませんでした: {name}: {first_line(e)}")
