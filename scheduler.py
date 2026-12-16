"""自動同期の登録・解除。

Windows はタスクスケジューラ、Mac は launchd（~/Library/LaunchAgents）を使う。
"""
from __future__ import annotations

import os
import plistlib
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from paths import IS_MAC, IS_WINDOWS, LOG_FILE, NO_WINDOW, launch_command

TASK_NAME = "kibaco同期"
MAC_LABEL = "jp.ac.tmu.kibaco-sync"
MAC_PLIST = Path.home() / "Library" / "LaunchAgents" / f"{MAC_LABEL}.plist"


# ---------------- Windows（タスクスケジューラ） ----------------

def _ps(script: str) -> subprocess.CompletedProcess:
    # PowerShell 5.1 でも日本語が化けないよう、出力を UTF-8 にしてから実行する
    full = "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", full],
                          capture_output=True, text=True, encoding="utf-8", creationflags=NO_WINDOW)


def _q(s: str) -> str:
    """PowerShell の単一引用符文字列にする。"""
    return "'" + s.replace("'", "''") + "'"


def _win_register(interval_minutes: int) -> None:
    cmd = launch_command("--sync")
    exe, args = cmd[0], " ".join(f'"{a}"' for a in cmd[1:])
    script = f"""
$a = New-ScheduledTaskAction -Execute {_q(exe)} -Argument {_q(args)}
$t1 = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$t2 = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes {int(interval_minutes)})
$s = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
     -ExecutionTimeLimit (New-TimeSpan -Hours 3) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName {_q(TASK_NAME)} -Action $a -Trigger @($t1,$t2) -Settings $s `
     -Description 'kibaco の課題と資料を同期' -Force | Out-Null
"""
    r = _ps(script)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "タスクの登録に失敗しました")


def _win_unregister() -> None:
    _ps(f"Unregister-ScheduledTask -TaskName {_q(TASK_NAME)} -Confirm:$false -ErrorAction SilentlyContinue")


def _win_next_run() -> str | None:
    r = _ps(f"$i = Get-ScheduledTaskInfo -TaskName {_q(TASK_NAME)} -ErrorAction Stop; "
            "$i.NextRunTime.ToString('yyyy/MM/dd HH:mm')")
    out = r.stdout.strip()
    return out if r.returncode == 0 and out else None


# ---------------- Mac（launchd） ----------------

def _launchctl(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def _mac_register(interval_minutes: int) -> None:
    MAC_PLIST.parent.mkdir(parents=True, exist_ok=True)
    plist = {
        "Label": MAC_LABEL,
        "ProgramArguments": launch_command("--sync"),
        "StartInterval": int(interval_minutes) * 60,  # この間隔ごとに実行（スリープ中の分は復帰後に実行）
        "RunAtLoad": True,                            # ログイン時にも実行
        "ProcessType": "Background",
        "StandardOutPath": str(LOG_FILE.with_name("launchd.log")),
        "StandardErrorPath": str(LOG_FILE.with_name("launchd.log")),
    }
    with MAC_PLIST.open("wb") as f:
        plistlib.dump(plist, f)
    domain = f"gui/{os.getuid()}"
    _launchctl("bootout", f"{domain}/{MAC_LABEL}")  # 登録済みなら一度外す（未登録ならエラーになるが無視）
    r = _launchctl("bootstrap", domain, str(MAC_PLIST))
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "自動同期の登録に失敗しました")


def _mac_unregister() -> None:
    _launchctl("bootout", f"gui/{os.getuid()}/{MAC_LABEL}")
    MAC_PLIST.unlink(missing_ok=True)


def _mac_next_run() -> str | None:
    if not MAC_PLIST.exists():
        return None
    try:
        interval = plistlib.loads(MAC_PLIST.read_bytes())["StartInterval"]
    except Exception:
        return None
    # launchd は次回時刻を教えてくれないので、最後の同期時刻から見積もる
    last = LOG_FILE.stat().st_mtime if LOG_FILE.exists() else None
    if last is None:
        return f"{interval // 60}分ごと"
    nxt = datetime.fromtimestamp(last) + timedelta(seconds=interval)
    return f"{nxt:%Y/%m/%d %H:%M} ごろ（{interval // 60}分ごと）"


# ---------------- 共通の入口 ----------------

def register(interval_minutes: int) -> None:
    """ログオン時と、指定した間隔ごとに同期するよう登録する（既存は上書き）。"""
    if IS_WINDOWS:
        _win_register(interval_minutes)
    elif IS_MAC:
        _mac_register(interval_minutes)
    else:
        raise RuntimeError("この OS では自動同期に対応していません")


def unregister() -> None:
    if IS_WINDOWS:
        _win_unregister()
    elif IS_MAC:
        _mac_unregister()


def next_run() -> str | None:
    """次回の実行予定（未登録なら None）。"""
    if IS_WINDOWS:
        return _win_next_run()
    if IS_MAC:
        return _mac_next_run()
    return None
