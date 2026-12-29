"""kibaco のテスト/アンケート（Samigo）。

問題の形式や時間制限はさまざまなので、アプリでは一覧と締切だけを扱い、
解答はログイン済みの専用ウィンドウで kibaco の画面を開いて行う。
"""
from __future__ import annotations

import time

import kibaco
from paths import LOCK_FILE

TOOL_ID = "sakai.samigo"
ID_PREFIX = "test-"  # 課題の ID と区別するため


def fetch_tests(ctx, sites: dict[str, str]) -> tuple[list[dict], bool]:
    """公開中のテストを課題と同じ形の辞書で返す。2 つ目は全授業を読めたかどうか。"""
    tests, complete, now = [], True, time.time()
    for site in sites:
        try:
            found = kibaco.get_json(ctx, f"/direct/sam_pub/context/{site}.json").get("sam_pub_collection", [])
        except Exception:  # テストを見られない授業や、一時的な通信エラー
            complete = False
            continue
        for t in found:
            due, start = (t.get("dueDate") or 0) / 1000, (t.get("startDate") or 0) / 1000
            if start > now:
                continue
            tests.append({"id": f"{ID_PREFIX}{t['publishedAssessmentId']}", "context": site,
                          "title": (t.get("title") or "").strip(), "isTest": True,
                          "dueTime": {"epochSecond": int(due)} if due else None})
    return tests, complete


def read_status(page, url: str, test_id: str, title: str) -> str:
    """テスト一覧を開いて状態を読む（テストそのものは開かない）。"""
    page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    listed = _link(page, test_id).count() == 1
    # 提出済みの表は 1 列目がテスト名（リンクにならないこともある）
    rows = page.locator("[id$='reviewTable'] tbody tr").all_inner_texts()
    done = title in [row.split("\t")[0].strip() for row in rows]
    if done:
        return "提出済（再受験可）" if listed else "提出済"
    return "未提出" if listed else "受験できません"


def _link(page, test_id: str):
    number = test_id.removeprefix(ID_PREFIX)
    return page.locator(f"""[id$='selectTable'] a[onclick*="'publishedId':'{number}'"]""")


def answer(ctx, url: str, test_id: str, on_tick=lambda: None) -> None:
    """専用ウィンドウでテストの開始画面を開き、閉じられるまで待つ。「開始」は利用者が押す。

    開いている間は、約 1 秒ごとに on_tick を呼ぶ。
    """
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    link = _link(page, test_id)
    if link.count() == 1:  # 見つからなければ一覧を開いたままにする
        with page.expect_navigation(wait_until="domcontentloaded", timeout=60_000):
            link.click()
    while ctx.pages:
        LOCK_FILE.touch()  # 長いテストでもロックが古いとみなされないようにする
        try:
            ctx.pages[0].wait_for_timeout(1000)
            on_tick()
        except Exception:
            pass  # ウィンドウが閉じられた
