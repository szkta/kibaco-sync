"""kibaco（東京都立大学 Sakai）へのアクセス共通処理。

ログイン状態は専用の Edge プロファイルと Cookie の保存ファイルに残し、
以降の実行ではそれを使って Sakai の /direct API を呼ぶ。
"""
from __future__ import annotations

import json
import time
from contextlib import contextmanager

from playwright.sync_api import BrowserContext, sync_playwright

from paths import ACCOUNT_FILE, PROFILE_DIR, STATE_FILE

BASE_URL = "https://kibaco.tmu.ac.jp"
# kibaco 本体の SSO 入口（kibaco-d はダッシュボードという別アプリなので使わない）
LOGIN_URL = f"{BASE_URL}/portal/login"


class LoginRequired(Exception):
    """kibaco のセッションが切れていて再ログインが必要なとき。"""


def save_state(ctx: BrowserContext) -> None:
    """セッション Cookie も含めて保存する（ブラウザを閉じると消えるため）。"""
    STATE_FILE.write_text(json.dumps(ctx.cookies(), ensure_ascii=False), encoding="utf-8")


# PC に入っているブラウザを使う（ブラウザ本体は同梱しない）。Windows は Edge が標準、Mac は Chrome が多い
BROWSER_CHANNELS = ["msedge", "chrome"]


class BrowserNotFound(Exception):
    """Edge も Chrome も見つからないとき。"""


def _launch(p, headless: bool) -> BrowserContext:
    last_error = None
    for channel in BROWSER_CHANNELS:
        try:
            return p.chromium.launch_persistent_context(
                str(PROFILE_DIR), channel=channel, headless=headless, accept_downloads=True,
                # 画面を出すときは、ウィンドウの大きさに合わせて表示する
                no_viewport=not headless)
        except Exception as e:
            last_error = e
            # 「ブラウザが見つからない」以外のエラー（プロファイル使用中など）はそのまま伝える
            msg = str(e)
            if "is not found" not in msg and "Executable doesn't exist" not in msg \
                    and "not installed" not in msg.lower():
                raise
    raise BrowserNotFound(
        "Microsoft Edge か Google Chrome が見つかりません。どちらかをインストールしてください。") from last_error


@contextmanager
def open_context(headless: bool = True):
    """専用プロファイルでブラウザを起動し、保存済み Cookie を戻したコンテキストを返す。"""
    with sync_playwright() as p:
        ctx = _launch(p, headless)
        if STATE_FILE.exists():
            try:
                ctx.add_cookies(json.loads(STATE_FILE.read_text(encoding="utf-8")))
            except Exception:
                pass
        try:
            yield ctx
        finally:
            try:
                if current_user(ctx):
                    save_state(ctx)
            except Exception:
                pass
            ctx.close()


def current_user(ctx: BrowserContext) -> str | None:
    """ログイン中のユーザー ID を返す（未ログインなら None）。"""
    res = ctx.request.get(f"{BASE_URL}/direct/session/current.json")
    if not res.ok:
        return None
    try:
        data = res.json()
    except Exception:
        return None
    return data.get("userEid") or data.get("userId")


def remember_account(ctx: BrowserContext) -> None:
    """ログイン中の大学アカウントのメールアドレスを保存する（自動再ログインで使う）。"""
    try:
        res = ctx.request.get(f"{BASE_URL}/direct/user/current.json")
        email = res.json().get("email") if res.ok else None
    except Exception:
        email = None
    if email:
        ACCOUNT_FILE.write_text(json.dumps({"email": email}), encoding="utf-8")


def _saved_email() -> str | None:
    try:
        return json.loads(ACCOUNT_FILE.read_text(encoding="utf-8")).get("email")
    except Exception:
        return None


def _step_microsoft(page) -> bool:
    """Microsoft のサインイン画面を 1 段階進める。人の操作が必要な画面なら False。"""
    # パスワードや多要素認証を求められたら自動では進めない
    if page.locator("input[type=password]:visible, input[name=otc]:visible").count():
        return False
    # 「アカウントを選択する」画面 → 大学アカウントのタイルを押す
    email = _saved_email()
    tiles = page.locator("[data-test-id]:visible")
    if tiles.count():
        target = page.locator(f'[data-test-id="{email}"]') if email else None
        if not target or not target.count():
            target = page.locator('[data-test-id$="tmu.ac.jp"]')
        if target.count() == 1:
            target.click()
            return True
    # 「サインインの状態を維持しますか？」画面 → 「はい」
    if page.locator("#KmsiCheckboxField, #KmsiDescription").count():
        page.locator("#idSIButton9").click()
        return True
    return True  # 遷移中なので待つ


def ensure_login(ctx: BrowserContext) -> str:
    """セッションを確認し、切れていれば SSO の自動再ログインを試みる。"""
    user = current_user(ctx)
    if user:
        return user
    # Microsoft 側のサインイン状態が残っていれば、アカウント選択などを押すだけで戻れる
    page = ctx.new_page()
    try:
        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60_000)
        deadline = time.time() + 90
        while time.time() < deadline:
            if page.url.startswith(f"{BASE_URL}/portal"):
                break
            if "login.microsoftonline.com" in page.url:
                try:
                    if not _step_microsoft(page):
                        break
                except Exception:
                    pass  # 画面の切り替わり途中の失敗は次の周回で再試行
            time.sleep(2)
    except Exception:
        pass
    finally:
        page.close()
    user = current_user(ctx)
    if not user:
        raise LoginRequired("kibaco に再ログインが必要です。アプリの「kibaco にログイン」を押してください。")
    remember_account(ctx)
    return user


def login_interactive(timeout_sec: int = 600) -> str | None:
    """Edge の画面を開いて利用者にログインしてもらう。成功したらユーザー ID を返す。"""
    with open_context(headless=False) as ctx:
        user = current_user(ctx)
        if user:
            return user
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(LOGIN_URL)
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            # URL ではなく API でログイン済みかを判定する
            try:
                user = current_user(ctx)
            except Exception:
                return None  # ウィンドウが閉じられた
            if user:
                save_state(ctx)
                remember_account(ctx)
                return user
            time.sleep(3)
    return None


def get_json(ctx: BrowserContext, path: str) -> dict:
    """/direct API を呼んで JSON を返す。"""
    res = ctx.request.get(f"{BASE_URL}{path}", timeout=60_000)
    if res.status in (401, 403):
        raise LoginRequired(f"{path} へのアクセスが拒否されました（{res.status}）")
    if not res.ok:
        raise RuntimeError(f"{path} の取得に失敗しました（{res.status}）")
    return json.loads(res.text())
