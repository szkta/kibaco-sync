"""新しい版が GitHub Releases に公開されていないかを調べる。"""
from __future__ import annotations

import json
import re
import time

from paths import UPDATE_STATE
from version import VERSION

API_URL = "https://api.github.com/repos/szkta/kibaco-sync/releases/latest"
RELEASE_PAGE = "https://github.com/szkta/kibaco-sync/releases/latest"
CHECK_INTERVAL = 24 * 3600  # 自動同期のときに調べる間隔（秒）


def _parse(version: str) -> tuple[int, ...] | None:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", version.strip())
    return tuple(map(int, m.groups())) if m else None


def newer_version() -> str | None:
    """今より新しい版があればその版を返す。調べられないときは None。"""
    import requests
    try:
        res = requests.get(API_URL, timeout=10, headers={
            "User-Agent": "kibaco-sync", "Accept": "application/vnd.github+json"})
        res.raise_for_status()
        tag = str(res.json().get("tag_name", ""))
    except Exception:
        return None  # 更新の確認に失敗しても、本来の機能は止めない
    latest, current = _parse(tag), _parse(VERSION)
    return tag if latest and current and latest > current else None


def version_to_notify() -> str | None:
    """自動同期用：1 日 1 回だけ調べ、まだ通知していない新しい版があれば返す。"""
    try:
        state = json.loads(UPDATE_STATE.read_text(encoding="utf-8"))
        last, notified = float(state.get("checked", 0)), state.get("notified")
    except Exception:
        last, notified = 0.0, None
    if 0 <= time.time() - last < CHECK_INTERVAL:
        return None
    tag = newer_version()
    fresh = tag if tag and tag != notified else None
    UPDATE_STATE.write_text(json.dumps({"checked": time.time(), "notified": fresh or notified}), encoding="utf-8")
    return fresh
