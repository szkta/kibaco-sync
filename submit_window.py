"""課題の提出と、テスト/アンケートを開く画面。"""
from __future__ import annotations

import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, font as tkfont, messagebox, ttk


def enable_drop(widget) -> bool:
    """ドラッグ＆ドロップを使えるようにする。使えない環境では False（ボタンからは選べる）。"""
    try:
        from tkinterdnd2 import TkinterDnD
        TkinterDnD._require(widget.winfo_toplevel())
        return True
    except Exception:
        return False


class SubmitWindow:
    def __init__(self, app):
        self.app = app
        self.items: dict[str, object] = {}
        self.files: list[Path] = []
        self.win = tk.Toplevel(app.root)
        self.win.title("課題・テスト")
        self.win.resizable(False, False)
        self._build()
        self.on_reload()

    # ---------- 画面の組み立て ----------
    def _build(self) -> None:
        f = ttk.Frame(self.win, padding=12)
        f.grid()
        ttk.Label(f, text="1. 課題・テストを選ぶ（受付中のもの）").grid(row=0, column=0, sticky="w")
        self.btn_reload = ttk.Button(f, text="一覧を更新", command=self.on_reload)
        self.btn_reload.grid(row=0, column=1, sticky="e")
        # 行の高さと列の幅は文字の大きさに合わせる（高 DPI の画面で文字が切れないように）
        font = tkfont.nametofont("TkDefaultFont")
        ttk.Style(self.win).configure("Submit.Treeview", rowheight=font.metrics("linespace") + 6)
        unit = font.measure("あ")
        cols = (("due", "締切", 7), ("course", "授業", 15), ("title", "課題・テスト", 22), ("status", "状態", 15))
        self.tree = ttk.Treeview(f, columns=[c[0] for c in cols], show="headings", height=8, selectmode="browse",
                                 style="Submit.Treeview")
        for key, text, width in cols:
            self.tree.heading(key, text=text, anchor="w")
            self.tree.column(key, width=width * unit, anchor="w")
        self.tree.grid(row=1, column=0, columnspan=2, sticky="ew", pady=4)
        self.tree.bind("<<TreeviewSelect>>", lambda e: self._refresh())

        self.can_drop = enable_drop(self.win)
        ttk.Label(f, text="2. 提出するファイルを選ぶ" + ("（ここにドラッグ＆ドロップもできます）" if self.can_drop else "")
                  ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.listbox = tk.Listbox(f, height=4)
        self.listbox.grid(row=3, column=0, columnspan=2, sticky="ew", pady=4)
        fb = ttk.Frame(f)
        fb.grid(row=4, column=0, columnspan=2, sticky="w")
        self.btn_add = ttk.Button(fb, text="ファイルを追加…", command=self.on_add)
        self.btn_add.pack(side="left")
        self.btn_remove = ttk.Button(fb, text="選んだファイルを外す", command=self.on_remove)
        self.btn_remove.pack(side="left", padx=6)

        ttk.Label(f, text="3. 本文を入力する（本文欄のある課題だけ）").grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(10, 0))
        tf = ttk.Frame(f)
        tf.grid(row=6, column=0, columnspan=2, sticky="ew", pady=4)
        self.text = tk.Text(tf, height=6, width=10, font=font, wrap="char", undo=True)
        self.text.pack(side="left", fill="x", expand=True)
        bar = ttk.Scrollbar(tf, command=self.text.yview)
        bar.pack(side="right", fill="y")
        self.text.configure(yscrollcommand=bar.set)
        self.text.bind("<KeyRelease>", lambda e: self._refresh())
        self.text.bind("<<Paste>>", lambda e: self.win.after_idle(self._refresh))

        if self.can_drop:
            # 少しずれて落としても受け取れるように、ウィンドウ全体を対象にする
            self.win.drop_target_register("DND_Files")
            self.win.dnd_bind("<<Drop>>", self.on_drop)

        self.message = ttk.Label(f, text="", wraplength=50 * unit)
        self.message.grid(row=7, column=0, columnspan=2, sticky="w", pady=(10, 4))
        bt = ttk.Frame(f)
        bt.grid(row=8, column=0, columnspan=2, sticky="ew")
        self.btn_submit = ttk.Button(bt, text="確認して提出…", command=self.on_submit)
        self.btn_submit.pack(side="right")
        self.btn_open = ttk.Button(bt, text="kibaco で開く", command=self.on_open)
        self.btn_open.pack(side="right", padx=6)

    def alive(self) -> bool:
        return bool(self.win.winfo_exists())

    def _selected(self):
        sel = self.tree.selection()
        return self.items.get(sel[0]) if sel else None

    def _refresh(self, message: str | None = None) -> None:
        """選択や処理中かどうかに合わせて、ボタンと案内文を更新する。"""
        if not self.alive():
            return
        item, busy = self._selected(), self.app.busy
        is_test = bool(item and item.is_test)
        usable = bool(item and not item.blocked_reason)
        files_ok = not item or item.max_files > 0 or not usable
        text_ok = bool(usable and item.has_text)
        content = bool(self.files or (text_ok and self._text().strip()))
        ready = usable and (is_test or content)
        # 入力した本文は、使えない課題を選んでも消さずに残す
        self.text.configure(state="normal" if text_ok and not busy else "disabled",
                            background="white" if text_ok else "#f0f0f0", foreground="black" if text_ok else "gray")
        self.btn_submit.configure(text="テストを開く…" if is_test else "確認して提出…")
        for button, on in ((self.btn_reload, True), (self.btn_add, files_ok), (self.btn_remove, bool(self.files)),
                           (self.btn_open, bool(item)), (self.btn_submit, ready)):
            button.configure(state="normal" if on and not busy else "disabled")
        self.tree.configure(selectmode="none" if busy else "browse")
        if message is None and not busy:
            if not self.items:
                message = "受付中の課題・テストはありません。"
            elif not item:
                message = "課題かテストを選んでください。"
            else:
                message = item.blocked_reason or self._hint(item)
        if message is not None:
            self.message.configure(text=message)

    @staticmethod
    def _hint(item) -> str:
        if item.is_test:
            return "専用のウィンドウで kibaco のテスト画面を開きます。「テストを開始」を押すまでは始まりません。"
        parts = [f"{item.max_files} ファイルまで添付できます。"] if item.max_files else []
        if item.has_text:
            parts.append("本文を入力できます。" if item.max_files else "本文だけを提出する課題です。")
        return " ".join(parts)

    def _text(self) -> str:
        return self.text.get("1.0", "end-1c")

    def _progress(self, msg: str) -> None:
        """別スレッドから途中経過を表示する。"""
        self.app.jobs.put(lambda: self._refresh(msg))

    def _set_items(self, items: list) -> None:
        if not self.alive():
            return
        from submit import format_time
        self.tree.delete(*self.tree.get_children())
        self.items = {i.id: i for i in items}
        for i in items:
            self.tree.insert("", "end", iid=i.id, values=(format_time(i.due), i.course, i.title, i.status))

    # ---------- ボタン ----------
    def on_reload(self) -> None:
        if self.app.busy:
            self._refresh("ほかの処理が終わってから「一覧を更新」を押してください。")
            return

        def work():
            from submit import list_items
            items = list_items(self.app.cfg, self._progress)
            self.app.jobs.put(lambda: self._set_items(items))
        self.app._run_bg(work)

    def _add_files(self, names) -> None:
        for name in names:
            path = Path(name)
            if path not in self.files:
                self.files.append(path)
                self.listbox.insert("end", str(path))
        self._refresh()

    def on_add(self) -> None:
        self._add_files(filedialog.askopenfilenames(parent=self.win, title="提出するファイル"))

    def on_drop(self, event) -> str:
        """エクスプローラーや Finder からファイルが落とされたとき。"""
        if self.app.busy:
            return "refuse_drop"
        names = self.win.tk.splitlist(event.data)
        self._add_files(n for n in names if Path(n).is_file())
        if any(not Path(n).is_file() for n in names):
            self._refresh("フォルダは追加できません。中のファイルを選んでください。")
        return "copy"

    def on_remove(self) -> None:
        for i in reversed(self.listbox.curselection()):
            self.listbox.delete(i)
            del self.files[i]
        self._refresh()

    def on_open(self) -> None:
        item = self._selected()
        if item:
            webbrowser.open(item.url)

    def _open_test(self, item) -> None:
        from submit import open_test
        if not messagebox.askyesno(
                "テストを開く", f"授業：{item.course}\nテスト：{item.title}\n\n"
                "専用のウィンドウで開きます。時間制限や受験回数は、開いた画面で確かめてから始めてください。\n"
                "終わったらウィンドウを閉じてください。\n\n開きますか？", parent=self.win):
            return

        def work():
            self.app.submitting = True
            try:
                items = open_test(item, self.app.cfg, self._progress)
                self.app.jobs.put(lambda: self._set_items(items))
            finally:
                self.app.submitting = False
        self.app._run_bg(work)

    def on_submit(self) -> None:
        from submit import SubmitError, SubmitUnknown, check_files, format_time, submit
        item, files = self._selected(), list(self.files)
        if not item or self.app.busy:
            return
        if item.is_test:
            self._open_test(item)
            return
        text = self._text() if item.has_text else ""
        try:
            check_files(item, files, text)
        except SubmitError as e:
            messagebox.showerror("提出できません", str(e), parent=self.win)
            return
        lines = [f"授業：{item.course}", f"課題：{item.title}", f"締切：{format_time(item.due)}", "", "ファイル："]
        lines += [f"・{f.name}（{max(1, round(f.stat().st_size / 1024)):,} KB）" for f in files] or ["・なし"]
        if item.has_text:
            body = text.strip()
            lines += ["", f"本文：{len(body)} 文字" if body else "本文：なし"]
            lines += [body[:120] + ("…" if len(body) > 120 else "")] if body else []
        if time.time() > item.due:
            lines += ["", "※締切を過ぎているため、遅れての提出になります。"]
        lines += ["", "この内容で提出しますか？"]
        if not messagebox.askyesno("提出の確認", "\n".join(lines), default="no", icon="warning", parent=self.win):
            return

        def done(status: str) -> None:
            item.status = status
            if self.alive():
                self.tree.set(item.id, "status", status)
                self.files.clear()
                self.listbox.delete(0, "end")
                self.text.configure(state="normal")
                self.text.delete("1.0", "end")
                self._refresh()
            messagebox.showinfo("提出しました", f"{item.title}\n\nkibaco の状態：{status}")

        def failed(title: str, text: str) -> None:
            if messagebox.askyesno(title, f"{text}\n\nkibaco の課題ページを開きますか？", icon="error"):
                webbrowser.open(item.url)

        def unknown(text: str) -> None:
            # 二重提出を防ぐため、一覧を読み直すまで提出できないようにする
            item.status = "要確認"
            if self.alive():
                self.tree.set(item.id, "status", item.status)
            failed("要確認", text)

        def work():
            self.app.submitting = True
            try:
                status = submit(item, files, self._progress, text)
                self.app.jobs.put(lambda: done(status))
            except SubmitUnknown as e:
                text = str(e)
                self.app.jobs.put(lambda: unknown(text))
            except Exception as e:
                text = "提出できませんでした。\n" + (str(e).splitlines() or [""])[0][:300]
                self.app.jobs.put(lambda: failed("提出できませんでした", text))
            finally:
                self.app.submitting = False
        self.app._run_bg(work)
