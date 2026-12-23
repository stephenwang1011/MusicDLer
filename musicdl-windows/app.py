"""Portable Windows GUI for musicdl."""

import argparse
import contextlib
import ctypes
import io
import json
import multiprocessing as mp
import os
from pathlib import Path
import queue
import shutil
import sys
import tempfile
import time
import traceback
import wave

from backend import MAX_SEARCH_PAGES, SOURCES, QUALITIES, run_job
from quality_options import available_levels, fallback_levels, quality_choices, quality_label
from desktop_theme import COLORS, Icons, Tooltip, apply_theme
from download_tasks import DownloadLimitError, DownloadTasks, MAX_DOWNLOADS, song_key
from audio_preview import PreviewPlayer

APP_VERSION = "1.5.0"
PAGE_SIZE = 10


def app_folder():
    return Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent


def data_folder():
    candidates = [app_folder() / "data", Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "MusicDL"]
    for folder in candidates:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=folder):
                pass
            return folder
        except OSError:
            continue
    raise OSError("无法创建设置目录")


class MusicDLApp:
    def __init__(self, root):
        import tkinter as tk
        from tkinter import ttk

        self.root, self.tk, self.ttk = root, tk, ttk
        self.data = data_folder()
        self.rows, self.checked, self.download_paths = [], set(), {}
        self.pages, self.page_more, self.failed = {}, {}, set()
        self.current_page, self.result_total, self.result_limited, self.search_query = 1, None, False, None
        self.process = self.events = self.job_dir = None
        self.job_kind, self.job_started, self.job_finished = "", 0, False
        self.preview_player = PreviewPlayer()
        self.preview_process_key = None
        self.preview_key = None
        self.preview_loading = None
        self.preview_path = None
        self.preview_dir = None
        self.download_completed, self.download_total = 0, 0
        self.download_succeeded, self.download_failed = 0, 0
        self.downloads = DownloadTasks(self.data / "jobs")
        self.active_phase = None
        self.settings = self._load_settings()
        self.keyword = tk.StringVar(value=self.settings.get("keyword", ""))
        source = self.settings.get("source", "网易云音乐")
        self.source = tk.StringVar(value=source if source in SOURCES else "网易云音乐")
        self.output = tk.StringVar(value=self.settings.get("output", str(app_folder() / "Downloads")))
        quality = "lossless"
        self.quality_options = {quality_label(quality): quality}
        self.quality = tk.StringVar(value=quality_label(quality))
        self.status = tk.StringVar(value="就绪")
        self.status_kind = "success"
        self.selection = tk.StringVar(value="0 首歌曲 / 已选 0 首")
        root.title("MusicDLer 音乐下载器")
        root.geometry("1200x820")
        root.minsize(1000, 700)
        root.configure(background=COLORS["background"])
        root.columnconfigure(0, weight=1)
        root.rowconfigure(3, weight=1)
        icon = Path(getattr(sys, "_MEIPASS", app_folder())) / "assets" / "musicdl.ico"
        self.icon_sizes = {}
        if icon.is_file():
            root.iconbitmap(default=str(icon))
            self._icon_after = root.after_idle(lambda: self._set_window_icons(icon))
        self._style()
        self._build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.update_idletasks()
        self._poll_after = root.after(150, self._poll)
        root.bind("<Destroy>", self._on_destroy, add=True)

    def _on_destroy(self, event):
        if event.widget is self.root:
            for name in ("_poll_after", "_icon_after"):
                callback = getattr(self, name, None)
                if callback:
                    with contextlib.suppress(self.tk.TclError):
                        self.root.after_cancel(callback)

    def _set_window_icons(self, path):
        from window_icons import install_window_icons

        with contextlib.suppress(OSError, AttributeError):
            self.icon_sizes = install_window_icons(self.root, path)

    def _load_settings(self):
        try:
            settings = json.loads((self.data / "settings.json").read_text(encoding="utf-8"))
            return settings if isinstance(settings, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save_settings(self):
        settings = {"keyword": self.keyword.get(), "source": self.source.get(), "output": self.output.get(), "quality": self.quality.get(), "quality_id": self.quality_options.get(self.quality.get())}
        temp = self.data / "settings.tmp"
        temp.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")
        temp.replace(self.data / "settings.json")

    def _style(self):
        self.ui_scale = apply_theme(self.root)
        assets = Path(getattr(sys, "_MEIPASS", app_folder())) / "assets"
        self.icons = Icons(assets, self.ui_scale)

    def _build(self):
        tk, ttk, root = self.tk, self.ttk, self.root
        p = lambda value: round(value * self.ui_scale)
        header = ttk.Frame(root, style="Surface.TFrame", padding=(p(28), p(16), p(28), p(10)))
        header.grid(row=0, column=0, sticky="ew")
        ttk.Label(header, image=self.icons.brand(), style="Surface.TLabel").pack(side="left", padx=(0, p(12)))
        brand = ttk.Frame(header, style="Surface.TFrame")
        brand.pack(side="left")
        ttk.Label(brand, text="MusicDLer", font=("Segoe UI", 19, "bold"), style="Surface.TLabel").pack(anchor="w")
        ttk.Label(brand, text="音乐下载器", style="Meta.TLabel").pack(anchor="w", pady=(p(1), 0))
        ttk.Label(header, text=f"v{APP_VERSION}", style="SurfaceMuted.TLabel", font=("Segoe UI", 10)).pack(side="right")

        search = ttk.Frame(root, style="Surface.TFrame", padding=(p(28), 0, p(28), p(12)))
        search.grid(row=1, column=0, sticky="ew")
        search.columnconfigure(0, weight=1)
        ttk.Label(search, text="歌曲 / 歌手", style="Meta.TLabel").grid(row=0, column=0, sticky="w", pady=(0, p(8)))
        ttk.Label(search, text="音乐源", style="Meta.TLabel").grid(row=0, column=1, sticky="w", padx=(p(16), 0), pady=(0, p(8)))
        self.keyword_entry = ttk.Entry(search, textvariable=self.keyword)
        self.keyword_entry.grid(row=1, column=0, sticky="ew")
        self.keyword_entry.bind("<Return>", lambda event: self.search())
        self.source_combo = ttk.Combobox(search, textvariable=self.source, values=list(SOURCES), state="readonly", width=15)
        self.source_combo.grid(row=1, column=1, padx=(p(16), 0))
        self.source_combo.bind("<<ComboboxSelected>>", self.source_changed)
        self.search_button = ttk.Button(search, text="  搜索", image=self.icons.get("search", "white"), compound="left", style="Accent.TButton", command=self.search, width=8)
        self.search_button.grid(row=1, column=2, padx=(p(16), 0))

        toolbar = ttk.Frame(root, padding=(p(28), p(10), p(28), p(8)))
        toolbar.grid(row=2, column=0, sticky="ew")
        ttk.Label(toolbar, text="歌曲列表", font=("Microsoft YaHei UI", 11, "bold")).pack(side="left")
        ttk.Label(toolbar, textvariable=self.selection, style="Muted.TLabel", font=("Microsoft YaHei UI", 9)).pack(side="left", padx=p(18))
        self.select_button = ttk.Button(toolbar, text="  全选本页", image=self.icons.get("check-check"), compound="left", style="Ghost.TButton", command=self.select_all)
        self.select_button.pack(side="right")
        self.clear_button = ttk.Button(toolbar, text="  取消选择", image=self.icons.get("list-x"), compound="left", style="Ghost.TButton", command=self.clear_selection)
        self.clear_button.pack(side="right", padx=(0, p(8)))

        table_frame = ttk.Frame(root, padding=(p(28), 0, p(28), p(12)))
        table_frame.grid(row=3, column=0, sticky="nsew")
        table_frame.rowconfigure(0, weight=1)
        table_frame.columnconfigure(0, weight=1)
        columns = ("checked", "play", "name", "singer", "album")
        self.table = ttk.Treeview(table_frame, columns=columns, displaycolumns=("play", "name", "singer", "album"), show="tree headings", selectmode="extended")
        self.table.heading("#0", text="选择", anchor="center")
        self.table.column("#0", width=p(56), minwidth=p(56), stretch=False, anchor="center")
        self.check_icons = {False: self.icons.get("square", size=18), True: self.icons.get("square-check", "accent", size=18)}
        definitions = [("checked", "选择", p(56), False), ("play", "播放", p(58), False), ("name", "歌曲", p(410), True), ("singer", "歌手", p(240), True), ("album", "专辑", p(360), True)]
        for name, label, width, stretch in definitions:
            self.table.heading(name, text=label, anchor="center" if not stretch else "w")
            self.table.column(name, width=width, minwidth=p(64) if not stretch else p(100), stretch=stretch, anchor="center" if not stretch else "w")
        self.table.grid(row=0, column=0, sticky="nsew")
        vertical = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        vertical.grid(row=0, column=1, sticky="ns")
        horizontal = ttk.Scrollbar(table_frame, orient="horizontal", command=self.table.xview)
        horizontal.grid(row=1, column=0, sticky="ew")
        def horizontal_scroll(first, last):
            horizontal.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                horizontal.grid_remove()
            else:
                horizontal.grid()

        def vertical_scroll(first, last):
            vertical.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                vertical.grid_remove()
            else:
                vertical.grid()

        self.table.configure(yscrollcommand=vertical_scroll, xscrollcommand=horizontal_scroll)
        self.table.bind("<Button-1>", self.toggle_click)
        self.table.bind("<space>", self.toggle_highlighted)
        self.table.tag_configure("checked", background=COLORS["selection"])
        self.table.tag_configure("even", background=COLORS["stripe"])
        self.table.tag_configure("failed", foreground=COLORS["error"])
        self.empty_state = ttk.Frame(table_frame, style="Surface.TFrame")
        ttk.Label(self.empty_state, image=self.icons.get("disc-3", size=56), style="Surface.TLabel").pack(pady=(0, p(14)))
        self.empty_title = ttk.Label(self.empty_state, text="暂无歌曲", style="SurfaceMuted.TLabel", font=("Microsoft YaHei UI", 11))
        self.empty_title.pack()
        self._update_empty_state()

        pager = ttk.Frame(table_frame, padding=(0, p(10), 0, 0))
        pager.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.page_range = tk.StringVar(value="")
        ttk.Label(pager, textvariable=self.page_range, style="Muted.TLabel", font=("Microsoft YaHei UI", 9)).pack(side="left")
        self.next_button = ttk.Button(pager, image=self.icons.get("chevron-right"), style="Ghost.TButton", width=2, command=lambda: self.change_page(1), state="disabled")
        self.next_button.pack(side="right")
        Tooltip(self.next_button, "下一页")
        self.page_label = ttk.Label(pager, text="第 1 页", style="Muted.TLabel", anchor="center", width=16)
        self.page_label.pack(side="right", padx=p(8))
        self.previous_button = ttk.Button(pager, image=self.icons.get("chevron-left"), style="Ghost.TButton", width=2, command=lambda: self.change_page(-1), state="disabled")
        self.previous_button.pack(side="right")
        Tooltip(self.previous_button, "上一页")

        self.footer = ttk.Frame(root, style="Surface.TFrame")
        self.footer.grid(row=4, column=0, sticky="ew")
        self.footer.columnconfigure(0, weight=1)
        ttk.Separator(self.footer).grid(row=0, column=0, sticky="ew")
        folder = ttk.Frame(self.footer, style="Surface.TFrame", padding=(p(28), p(14), p(28), p(10)))
        folder.grid(row=1, column=0, sticky="ew")
        folder.columnconfigure(1, weight=1)
        ttk.Label(folder, text="保存位置", style="SurfaceMuted.TLabel").grid(row=0, column=0, padx=(0, p(16)))
        self.folder_entry = ttk.Entry(folder, textvariable=self.output, style="Path.TEntry")
        self.folder_entry.grid(row=0, column=1, sticky="ew")
        self.browse_button = ttk.Button(folder, image=self.icons.get("folder"), command=self.browse, width=2)
        self.browse_button.grid(row=0, column=2, padx=(p(10), 0))
        Tooltip(self.browse_button, "选择保存目录")
        self.open_folder_button = ttk.Button(folder, text="  打开目录", image=self.icons.get("folder-open"), compound="left", command=self.open_folder, style="SurfaceGhost.TButton")
        self.open_folder_button.grid(row=0, column=3, padx=(p(8), 0))

        actions = ttk.Frame(self.footer, style="Surface.TFrame", padding=(p(28), 0, p(28), p(8)))
        actions.grid(row=2, column=0, sticky="ew")
        self.download_button = ttk.Button(actions, text="  下载选中歌曲", image=self.icons.get("download", "white"), compound="left", style="Download.TButton", command=self.download, state="disabled", width=17)
        self.download_button.pack(side="right")
        self.stop_button = ttk.Button(actions, text="  停止任务", image=(self.icons.get("square", "white"), "disabled", self.icons.get("square")), compound="left", style="Danger.TButton", command=self.stop, state="disabled", width=8)
        self.stop_button.pack(side="right", padx=(0, p(10)))
        Tooltip(self.stop_button, "停止搜索和全部下载")
        ttk.Label(actions, text="下载音质", style="SurfaceMuted.TLabel").pack(side="left", padx=(0, p(16)))
        self.quality_combo = ttk.Combobox(actions, textvariable=self.quality, state="readonly", width=32)
        self.quality_combo.pack(side="left")
        status_row = ttk.Frame(self.footer, style="Surface.TFrame", padding=(p(28), 0, p(20), p(4)))
        status_row.grid(row=3, column=0, sticky="ew")
        self.status_label = ttk.Label(status_row, textvariable=self.status, image=self.icons.get("circle-check", "success", 15), compound="left", style="SurfaceMuted.TLabel", font=("Microsoft YaHei UI", 9), width=1)
        self.status_label.pack(side="left", fill="x", expand=True)
        self.log_visible, self.log_count = False, 0
        self.log_toggle = ttk.Button(status_row, text="任务记录  ", image=self.icons.get("chevron-down", size=15), compound="right", style="SurfaceGhost.TButton", command=self.toggle_log)
        self.log_toggle.pack(side="right")
        self.download_activity = tk.StringVar(value="")
        ttk.Label(status_row, textvariable=self.download_activity, style="SurfaceMuted.TLabel", font=("Microsoft YaHei UI", 9), width=14, anchor="e").pack(side="right", padx=(0, p(12)))
        self.clear_log_button = ttk.Button(status_row, image=self.icons.get("trash-2", size=16), style="SurfaceGhost.TButton", command=self.clear_log)
        Tooltip(self.clear_log_button, "清空任务记录")
        self.progress = ttk.Progressbar(self.footer, mode="determinate", maximum=100)
        self.progress.grid(row=4, column=0, sticky="ew", padx=p(28), pady=(0, p(14)))
        self.log_panel = ttk.Frame(self.footer, style="Surface.TFrame", padding=(p(28), 0, p(28), p(16)))
        self.log_panel.grid(row=5, column=0, sticky="ew")
        self.log_panel.columnconfigure(0, weight=1)
        self.log_text = tk.Text(self.log_panel, height=3, wrap="word", state="disabled", font=("Microsoft YaHei UI", 9), background="#f7f9fc", foreground="#6f7e90", relief="flat", borderwidth=0, padx=p(12), pady=p(10), insertwidth=0)
        self.log_text.grid(row=0, column=0, sticky="ew")
        log_scroll = ttk.Scrollbar(self.log_panel, orient="vertical", command=self.log_text.yview)
        log_scroll.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=log_scroll.set)
        self.log_panel.grid_remove()
        self.status.trace_add("write", self._status_changed)
        self.keyword_entry.focus_set()
        self.sync_quality()

    def _update_empty_state(self, title="暂无歌曲"):
        self.empty_title.configure(text=title)
        if self.rows:
            self.empty_state.place_forget()
        else:
            self.empty_state.place(in_=self.table, relx=0.5, rely=0.50, anchor="center")

    def _set_status(self, message, kind="success"):
        self.status_kind = kind
        self.status.set(message)

    def _status_changed(self, *args):
        name, color = {"success": ("circle-check", "success"), "error": ("circle-alert", "error"), "busy": ("search", "muted")}[self.status_kind]
        self.status_label.configure(image=self.icons.get(name, color, 15))

    def toggle_log(self, visible=None):
        self.log_visible = not self.log_visible if visible is None else visible
        if self.log_visible:
            self.log_panel.grid()
            self.clear_log_button.pack(side="right", padx=(0, 4))
        else:
            self.log_panel.grid_remove()
            self.clear_log_button.pack_forget()
        self.log_toggle.configure(image=self.icons.get("chevron-up" if self.log_visible else "chevron-down", size=15))

    def clear_log(self):
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")
        self.log_count = 0
        self.log_toggle.configure(text="任务记录  ")

    def sync_quality(self, event=None):
        source = self.rows[0].get("source") if self.rows else SOURCES[self.source.get()]
        previous = getattr(self, "quality_options", {}).get(self.quality.get()) or QUALITIES.get(self.quality.get())
        self.quality_options = quality_choices(source)
        selected = next((label for label, level in self.quality_options.items() if level == previous), None)
        if selected is None:
            selected = next((label for label, level in self.quality_options.items() if level == "lossless"), next(iter(self.quality_options), ""))
        self.quality.set(selected)
        self.quality_combo.configure(values=list(self.quality_options), state="readonly" if self.quality_options else "disabled")

    def source_changed(self, event=None):
        self.stop_preview()
        self._reset_results()
        self.quality_options = {quality_label("lossless"): "lossless"}
        self.quality.set(quality_label("lossless"))
        if self.downloads.jobs:
            self._refresh_download_progress()
        else:
            self._set_status("就绪")
        self.refresh_selection()

    def _reset_results(self):
        self.rows, self.checked, self.download_paths = [], set(), {}
        self.pages, self.page_more, self.failed = {}, {}, set()
        self.current_page, self.result_total, self.result_limited, self.search_query = 1, None, False, None
        self._render_page()

    def _row_tags(self, index):
        return (("even",) if index % 2 else ()) + (("checked",) if index in self.checked else ()) + (("failed",) if index in self.failed else ())

    def _render_page(self):
        self.table.delete(*self.table.get_children())
        for index in self.pages.get(self.current_page, []):
            song = self.rows[index]
            self.table.insert("", "end", iid=str(index), image=self.check_icons[index in self.checked], values=("☑" if index in self.checked else "☐", self._play_label(index), song.get("song_name", ""), song.get("singers", ""), song.get("album", "")), tags=self._row_tags(index))
        self.table.yview_moveto(0)
        self._update_empty_state("暂无匹配歌曲")
        self.refresh_selection()

    def _refresh_pager(self):
        indices = self.pages.get(self.current_page, [])
        total_pages = min(MAX_SEARCH_PAGES, max(1, (self.result_total + PAGE_SIZE - 1) // PAGE_SIZE)) if self.result_total is not None else None
        self.page_label.configure(text=f"第 {self.current_page} / {total_pages} 页" if total_pages else f"第 {self.current_page} 页")
        start = (self.current_page - 1) * PAGE_SIZE + 1
        self.page_range.set(f"{start}-{start + len(indices) - 1} 首" if indices else "")
        self.previous_button.configure(state="normal" if not self.process and self.current_page > 1 else "disabled")
        self.next_button.configure(state="normal" if not self.process and self.page_more.get(self.current_page, False) else "disabled")

    def change_page(self, direction):
        if self.process or not self.search_query:
            return
        target = self.current_page + direction
        if target < 1 or target > MAX_SEARCH_PAGES or (direction > 0 and not self.page_more.get(self.current_page, False)):
            return
        if target in self.pages:
            self.current_page = target
            self._render_page()
            self._set_status(f"第 {target} 页，{len(self.pages[target])} 首歌曲")
        else:
            self._set_status(f"正在读取第 {target} 页...", "busy")
            self._start({**self.search_query, "page": target})

    def log(self, message):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", time.strftime("%H:%M:%S") + "  " + str(message).replace("\n", " ") + "\n")
        if int(self.log_text.index("end-1c").split(".")[0]) > 120:
            self.log_text.delete("1.0", "20.0")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")
        self.log_count += 1
        self.log_toggle.configure(text=f"任务记录 {self.log_count}  ")

    def refresh_selection(self):
        self.sync_quality()
        count = self.result_total if self.result_total is not None else len(self.rows)
        prefix = "最多展示 " if self.result_limited else ""
        self.selection.set(f"{prefix}{count} 首歌曲 / 已选 {len(self.checked)} 首")
        self._refresh_pager()
        self.download_button.configure(state="normal" if self.checked and self.quality_options else "disabled")
        if self.checked and not self.quality_options:
            self._set_status("所选歌曲没有共同可用的音质", "error")
        elif self.status.get() == "所选歌曲没有共同可用的音质":
            self._set_status("就绪")

    def set_checked(self, index, checked):
        self.checked.add(index) if checked else self.checked.discard(index)
        if self.table.exists(str(index)):
            self.table.set(str(index), "checked", "☑" if checked else "☐")
            self.table.item(str(index), image=self.check_icons[checked], tags=self._row_tags(index))

    def _play_label(self, index):
        return "❚❚" if self.preview_key == song_key(self.rows[index]) else "▶"

    def _refresh_play_cells(self):
        for index in self.pages.get(self.current_page, []):
            if self.table.exists(str(index)):
                self.table.set(str(index), "play", self._play_label(index))

    def toggle_click(self, event):
        row = self.table.identify_row(event.y)
        column = self.table.identify_column(event.x)
        if row and column == "#2":
            self.toggle_preview(int(row))
            return "break"
        if row and column == "#0":
            index = int(row)
            self.set_checked(index, index not in self.checked)
            self.refresh_selection()
            return "break"

    def toggle_highlighted(self, event=None):
        for row in self.table.selection():
            self.set_checked(int(row), int(row) not in self.checked)
        self.refresh_selection()
        return "break"

    def select_all(self):
        for index in self.pages.get(self.current_page, []):
            self.set_checked(index, True)
        self.refresh_selection()

    def clear_selection(self):
        for index in list(self.checked):
            self.set_checked(index, False)
        self.refresh_selection()

    def browse(self):
        from tkinter import filedialog
        folder = filedialog.askdirectory(title="选择音乐保存目录", initialdir=self.output.get() if Path(self.output.get()).is_dir() else str(app_folder()))
        if folder:
            self.output.set(folder)

    def open_folder(self):
        from tkinter import messagebox
        try:
            folder = Path(self.output.get()).expanduser().resolve()
            folder.mkdir(parents=True, exist_ok=True)
            os.startfile(str(folder))
        except OSError as exc:
            messagebox.showerror("无法打开目录", str(exc), parent=self.root)

    def toggle_preview(self, index):
        if index < 0 or index >= len(self.rows) or self.downloads.jobs:
            return
        song = self.rows[index]
        key = song_key(song)
        if self.preview_key == key or self.preview_loading == key:
            self.stop_preview()
            return
        if self.process:
            return
        self.stop_preview()
        preview_dir = self.data / "previews" / str(time.time_ns())
        self.preview_loading = key
        self.preview_dir = preview_dir
        self._refresh_play_cells()
        self._start({
            "kind": "preview", "index": index, "song": song, "quality": self.quality_options.get(self.quality.get(), "lossless"),
            "preview_dir": str(preview_dir), "cache_dir": str(self.data / "cache"),
        })

    def _stop_preview_player(self):
        self.preview_player.stop()
        preview_dir = self.preview_dir or (self.preview_path.parent if self.preview_path else None)
        if preview_dir:
            shutil.rmtree(preview_dir, ignore_errors=True)
        self.preview_path = None
        self.preview_dir = None
        self.preview_key = None
        self.preview_loading = None
        self._refresh_play_cells()

    def stop_preview(self):
        self._stop_preview_player()
        if self.process and self.job_kind == "preview":
            self.process.terminate()
            self.process.join(2)
            if self.process.is_alive():
                self.process.kill()
                self.process.join()
            self.job_finished = True
            self._cleanup()

    def search(self):
        if self.process:
            return
        self.stop_preview()
        keyword = self.keyword.get().strip()
        if not keyword:
            self.keyword_entry.focus_set()
            return
        self._reset_results()
        self.search_query = {"kind": "search", "keyword": keyword, "count": PAGE_SIZE, "source": SOURCES[self.source.get()], "cache_dir": str(self.data / "cache")}
        self._set_status("正在搜索...", "busy")
        self.log(f"搜索 {self.source.get()}：{keyword}")
        self._start({**self.search_query, "page": 1})

    def download(self):
        from tkinter import messagebox
        self.stop_preview()
        if not self.checked or not self.quality_options:
            return
        items = self.downloads.pending([{"index": index, "song": self.rows[index]} for index in sorted(self.checked)])
        if not items:
            messagebox.showinfo("歌曲正在下载", "所选歌曲已经在下载中，无需重复提交。", parent=self.root)
            return
        try:
            self.downloads.check_capacity(len(items))
        except DownloadLimitError as exc:
            messagebox.showwarning("下载任务数量超限", str(exc), parent=self.root)
            return
        try:
            output = Path(self.output.get()).expanduser().resolve()
            output.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=output):
                pass
        except OSError as exc:
            messagebox.showerror("保存目录不可用", str(exc), parent=self.root)
            return
        for item in items:
            self.failed.discard(item["index"])
            if self.table.exists(str(item["index"])):
                self.table.item(str(item["index"]), tags=self._row_tags(item["index"]))
        self._start({"kind": "download", "songs": items, "output_dir": str(output), "quality": self.quality_options[self.quality.get()]})

    def _start_downloads(self, request):
        from tkinter import messagebox

        was_empty = not self.downloads.jobs
        try:
            self._save_settings()
            added = self.downloads.submit(request["songs"], request["output_dir"], request["quality"])
        except DownloadLimitError as exc:
            messagebox.showwarning("下载任务数量超限", str(exc), parent=self.root)
            return
        except Exception as exc:
            self._refresh_download_progress()
            messagebox.showerror("无法启动下载", str(exc), parent=self.root)
            return
        if not added:
            return
        if was_empty:
            self.download_completed = self.download_total = 0
            self.download_succeeded = self.download_failed = 0
        self.download_total += len(added)
        for task in added:
            self.log(f"添加下载：{task.song.get('song_name', '')} · {quality_label(request['quality'], task.song['source'])}")
        self.stop_button.configure(state="normal")
        self._refresh_download_progress()
        self.refresh_selection()

    def _refresh_download_progress(self):
        count = len(self.downloads.jobs)
        self.download_activity.set(f"下载中 {count}/{MAX_DOWNLOADS}" if count else "")
        if self.process and not self.job_finished:
            return
        if count:
            task = next((job for job in self.downloads.jobs.values() if job.result is None), next(iter(self.downloads.jobs.values())))
            elapsed = max(0, int(time.monotonic() - (task.phase_started or task.started)))
            detail = task.song.get("song_name", "")
            if task.quality:
                detail += " · " + quality_label(task.quality, task.song["source"])
            self.active_phase = None
            if str(self.progress["mode"]) != "indeterminate":
                self.progress.stop()
                self.progress.configure(mode="indeterminate", maximum=200, value=0)
                self.progress.start(16)
            self._set_status(f"{task.phase} · 已用 {elapsed} 秒：{detail}", "busy")

    def _task_row(self, task):
        return next((index for index, song in enumerate(self.rows) if song_key(song) == task.key), None)

    def _start(self, request):
        from tkinter import messagebox
        if request["kind"] == "download":
            self._start_downloads(request)
            return
        if request["kind"] == "preview":
            self._start_preview(request)
            return
        try:
            self._save_settings()
            context = mp.get_context("spawn")
            self.events = context.Queue()
            self.process = context.Process(target=run_job, args=(request, self.events), daemon=True)
            self.job_kind, self.job_started, self.job_finished = request["kind"], time.monotonic(), False
            self.process.start()
        except Exception as exc:
            if self.process and self.process.pid:
                self.process.terminate()
                self.process.join(2)
            self._cleanup()
            messagebox.showerror("无法启动任务", str(exc), parent=self.root)
            return
        for control in (self.keyword_entry, self.source_combo, self.search_button, self.previous_button, self.next_button):
            control.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self._update_empty_state("正在搜索...")
        self._begin_phase("正在搜索歌曲")

    def _start_preview(self, request):
        from tkinter import messagebox
        try:
            context = mp.get_context("spawn")
            self.events = context.Queue()
            self.process = context.Process(target=run_job, args=(request, self.events), daemon=True)
            self.job_kind, self.job_started, self.job_finished = "preview", time.monotonic(), False
            self.preview_process_key = song_key(request["song"])
            self.process.start()
            self._begin_phase("正在准备试听", request["song"].get("song_name", ""))
        except Exception as exc:
            self._cleanup()
            self.preview_loading = None
            self._refresh_play_cells()
            messagebox.showerror("无法播放歌曲", str(exc), parent=self.root)

    def _begin_phase(self, label, detail=""):
        self.active_phase = {"label": label, "detail": detail, "started": time.monotonic()}
        self.progress.stop()
        self.progress.configure(mode="indeterminate", maximum=200, value=0)
        self.progress.start(16)
        self._refresh_phase()

    def _refresh_phase(self):
        if self.active_phase:
            phase = self.active_phase
            elapsed = max(0, int(time.monotonic() - phase["started"]))
            detail = f"：{phase['detail']}" if phase["detail"] else ""
            message = f"{phase['label']} · 已用 {elapsed} 秒{detail}"
            if self.status.get() != message:
                self._set_status(message, "busy")

    def _finish_phase(self):
        self.active_phase = None
        self.progress.stop()
        searching = self.job_kind == "search"
        self.progress.configure(mode="determinate", maximum=100 if searching else max(1, self.download_total), value=0 if searching else self.download_completed)

    def _event(self, event, task=None):
        kind = event["type"]
        index = self._task_row(task) if task else event.get("index")
        row = task.song if task else self.rows[index] if index is not None else None
        if kind == "preview_ready":
            self._finish_phase()
            self.preview_loading = None
            self.preview_path = Path(event["path"])
            self.preview_dir = self.preview_path.parent
            try:
                self.preview_player.play(self.preview_path)
                self.preview_key = self.preview_process_key
                self._set_status(f"正在播放：{self.rows[index].get('song_name', '')}" if index is not None else "正在播放", "success")
                self.log(f"开始试听：{self.preview_path.name} · {quality_label(event['quality'], self.rows[index]['source']) if index is not None else event.get('quality', '')}")
            except Exception as exc:
                self._stop_preview_player()
                self._set_status("播放失败", "error")
                self.log(f"试听失败：{exc}")
                self.toggle_log(True)
            self.job_finished = True
            self._refresh_play_cells()
        elif kind == "search_done":
            self._finish_phase()
            page, songs = event.get("page", 1), event["songs"][:PAGE_SIZE]
            if not songs and page > 1:
                self.page_more[self.current_page] = False
                self._set_status("已到最后一页")
                self.job_finished = True
                self.refresh_selection()
                return
            known = {(song.get("source"), song["identifier"]): index for index, song in enumerate(self.rows) if song.get("identifier")}
            indices = []
            for song in songs:
                key = (song.get("source"), song.get("identifier"))
                index = known.get(key) if key[1] else None
                if index is None:
                    index = len(self.rows)
                    self.rows.append(song)
                    if key[1]:
                        known[key] = index
                if index not in indices:
                    indices.append(index)
            self.pages[page] = indices
            raw_total = event.get("total")
            try:
                raw_total = int(raw_total) if raw_total is not None else None
            except (TypeError, ValueError):
                raw_total = None
            self.result_limited = raw_total is not None and raw_total > PAGE_SIZE * MAX_SEARCH_PAGES
            self.result_total = min(raw_total, PAGE_SIZE * MAX_SEARCH_PAGES) if raw_total is not None else None
            self.page_more[page] = bool(event.get("has_more", False)) and page < MAX_SEARCH_PAGES
            self.current_page = page
            self._render_page()
            elapsed = time.monotonic() - self.job_started if self.job_started else event.get("elapsed_seconds", 0)
            self._set_status(f"第 {page} 页，{len(indices)} 首歌曲，耗时 {elapsed:.1f} 秒")
            self.log(self.status.get() if self.rows else "没有可用结果，可尝试更换关键词或音乐源")
            self.job_finished = True
            self.refresh_selection()
        elif kind == "item_start":
            phase = {"resolve": "解析中", "download": "下载中", "tags": "写标签"}.get(event.get("phase"), "准备中")
            if task:
                task.phase, task.phase_started = phase, time.monotonic()
                task.quality = event.get("quality", task.quality)
                self._refresh_download_progress()
                return
            detail = row["song_name"]
            if event.get("quality"):
                detail += " · " + quality_label(event["quality"], row["source"])
            self.download_total = event["total"]
            self._begin_phase(f"{phase} {event['position']}/{event['total']}", detail)
        elif kind == "quality_fallback":
            message = f"{row['song_name']}：{quality_label(event['from'], row['source'])}不可用，自动尝试{quality_label(event['to'], row['source'])}；{event['reason']}"
            self.log(message)
        elif kind == "item_resolved":
            song = event["song"]
            if task:
                song = {**song, "source": task.song["source"], "identifier": task.song.get("identifier")}
                task.song = song
            if index is not None:
                self.rows[index] = song
        elif kind == "item_done":
            if task:
                if task.counted:
                    return
                task.result, task.counted = event, True
                if event["ok"]:
                    self.download_succeeded += 1
                else:
                    self.download_failed += 1
            if event["ok"]:
                if index is not None:
                    self.failed.discard(index)
                    if self.table.exists(str(index)):
                        self.table.item(str(index), tags=self._row_tags(index))
                    self.download_paths[index] = event["path"]
                path = Path(event["path"])
                details = [quality_label(event["quality"], row["source"])] if event.get("quality") else []
                details.extend(value for value in (path.suffix.lstrip(".").upper(), row.get("file_size")) if value)
                info = "；" + "，".join(details) if details else ""
                self.log(f"已保存：{path.name}{info}{event.get('message', '')}")
            else:
                if index is not None:
                    self.failed.add(index)
                    if self.table.exists(str(index)):
                        self.table.item(str(index), tags=self._row_tags(index))
                    self.rows[index]["needs_resolution"] = True
                self.log(f"下载失败：{row['song_name']}，{event['message']}")
                self.toggle_log(True)
            self.download_completed += 1
            if task:
                self._refresh_download_progress()
            else:
                self._finish_phase()
        elif kind == "download_done":
            if task:
                return
            self._finish_phase()
            self._set_status(f"下载结束：成功 {event['succeeded']} 首，失败 {event['failed']} 首", "error" if event["failed"] > 0 else "success")
            self.log(self.status.get())
            self.job_finished = True
        elif kind == "error":
            if task:
                self._event({"type": "item_done", "ok": False, "message": event["message"]}, task)
                return
            if self.job_kind == "preview":
                self._stop_preview_player()
                self._finish_phase()
                self._set_status("播放失败", "error")
                self.log(f"试听失败：{event['message']}")
                self.toggle_log(True)
                self.job_finished = True
                return
            self._finish_phase()
            self._set_status("任务失败", "error")
            self.log(event["message"])
            self.toggle_log(True)
            self._update_empty_state("搜索未完成" if self.job_kind == "search" else "暂无歌曲")
            (self.data / "last-error.log").write_text(event.get("details", event["message"]), encoding="utf-8")
            self.job_finished = True
        elif kind == "task_exited":
            self.download_activity.set(f"下载中 {len(self.downloads.jobs)}/{MAX_DOWNLOADS}" if self.downloads.jobs else "")
            if not self.downloads.jobs:
                if not self.process:
                    self._finish_phase()
                    self.progress.configure(maximum=max(1, self.download_total), value=self.download_completed)
                    self._set_status(f"下载结束：成功 {self.download_succeeded} 首，失败 {self.download_failed} 首", "error" if self.download_failed else "success")
                    self.stop_button.configure(state="disabled")
                self.log(f"下载结束：成功 {self.download_succeeded} 首，失败 {self.download_failed} 首")
            else:
                self._refresh_download_progress()

    def _poll(self):
        for task, event in self.downloads.poll():
            self._event(event, task)
        if self.events:
            try:
                while True:
                    self._event(self.events.get_nowait())
            except queue.Empty:
                pass
            if self.process and not self.process.is_alive():
                self.process.join()
                try:
                    while True:
                        self._event(self.events.get_nowait())
                except queue.Empty:
                    pass
                if not self.job_finished:
                    self._set_status("任务意外结束", "error")
                    self.log("任务未完成，请重新搜索或重试")
                self._cleanup()
            elif not self.job_finished:
                self._refresh_phase()
        if self.downloads.jobs:
            self._refresh_download_progress()
        self._poll_after = self.root.after(150, self._poll)

    def _cleanup(self):
        self._finish_phase()
        if self.events:
            self.events.close()
            self.events = None
        if self.process:
            self.process.close()
            self.process = None
        if self.job_dir:
            shutil.rmtree(self.job_dir, ignore_errors=True)
            self.job_dir = None
        for control in (self.keyword_entry, self.folder_entry, self.browse_button, self.search_button, self.select_button, self.clear_button):
            control.configure(state="normal")
        self.source_combo.configure(state="readonly")
        self.sync_quality()
        self.stop_button.configure(state="normal" if self.downloads.jobs else "disabled")
        self.refresh_selection()
        self._refresh_download_progress()

    def stop(self):
        self._stop_preview_player()
        had_downloads = bool(self.downloads.jobs)
        if had_downloads:
            self.downloads.stop_all()
            self.download_activity.set("")
        if self.process:
            self.process.terminate()
            self.process.join(3)
            if self.process.is_alive():
                self.process.kill()
                self.process.join()
            self._set_status("任务已停止")
            self._update_empty_state()
            self.log("任务已停止，已完成的音频已保留")
            self._cleanup()
        elif had_downloads:
            self._finish_phase()
            self.progress.configure(maximum=max(1, self.download_total), value=self.download_completed)
            self._set_status("任务已停止")
            self.log("全部下载已停止，已完成的音频已保留")
            self.stop_button.configure(state="disabled")
            self.refresh_selection()

    def close(self):
        from tkinter import messagebox
        if (self.process or self.downloads.jobs) and not messagebox.askyesno("退出", "搜索或下载任务正在运行，停止全部任务并退出？", parent=self.root):
            return
        self.stop()
        try:
            self._save_settings()
        except (ValueError, OSError):
            pass
        self.root.destroy()


class CollectedEvents:
    def __init__(self):
        self.items = []

    def put(self, event):
        self.items.append(event)


def smoke_test():
    import tkinter as tk
    from backend import _client, _publish_lock
    from musicdl import __version__
    from musicdl.modules import SongInfo
    import ssl

    ssl.create_default_context()

    root = tk.Tk()
    root.withdraw()
    app = MusicDLApp(root)
    root.update()
    assert root.winfo_exists()
    assert PAGE_SIZE == 10
    assert not hasattr(app, "count_spin")
    assert app.quality_options[app.quality.get()] == "lossless"
    assert tuple(app.table["columns"]) == ("checked", "play", "name", "singer", "album")
    for page in (1, 2):
        rows = [{"source": "NeteaseMusicClient", "identifier": str(index), "song_name": f"离线测试 {index}"} for index in range((page - 1) * PAGE_SIZE, page * PAGE_SIZE)]
        app._event({"type": "search_done", "songs": rows, "page": page, "total": 20, "has_more": page == 1})
        app.set_checked((page - 1) * PAGE_SIZE, True)
    app.current_page = 1
    app._render_page()
    assert len(app.table.get_children()) == 10
    assert app.checked == {0, 10}
    assert app.table.set("0", "checked") == "☑"
    assert app.page_label["text"] == "第 1 / 2 页"
    app._event({"type": "item_start", "index": 0, "position": 1, "total": 1, "phase": "resolve", "quality": "lossless"})
    root.update()
    assert str(app.progress["mode"]) == "indeterminate"
    value = float(app.progress["value"])
    time.sleep(0.05)
    root.update()
    assert float(app.progress["value"]) > value
    assert "已用" in app.status.get()
    app._finish_phase()
    assert str(app.progress["mode"]) == "determinate"
    for succeeded, failed in ((1, 0), (0, 1), (1, 0)):
        app._event({"type": "download_done", "succeeded": succeeded, "failed": failed})
        name, color = ("circle-alert", "error") if failed else ("circle-check", "success")
        assert str(app.status_label["image"][0]) == str(app.icons.get(name, color, 15))
    app.source.set("咪咕音乐")
    app.source_changed()
    assert "migu_zq32" in app.quality_options.values()
    app.source.set("千千音乐")
    app.source_changed()
    assert "hires" not in app.quality_options.values()
    assert fallback_levels({"source": "NeteaseMusicClient"}, "lossless") == ["lossless", "exhigh", "higher", "standard"]
    assert app.icon_sizes.get("small", 0) > 0
    assert app.icon_sizes.get("large", 0) > app.icon_sizes["small"]
    with tempfile.TemporaryDirectory(prefix="musicdl-smoke-") as temp:
        directory = Path(temp)
        client = _client(list(SOURCES.values()), 20, directory / "cache")
        assert set(client.music_clients) == set(SOURCES.values())
        pages = client.music_clients["NeteaseMusicClient"]._constructsearchurls("test")
        assert [page["data"]["offset"] for page in pages] == [0, 10]
        content = io.BytesIO()
        with wave.open(content, "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(8000)
            audio.writeframes(b"\x00\x00" * 8000)
        song = SongInfo(source="NeteaseMusicClient", song_name="本地测试音频", singers="MusicDL", album="测试专辑", raw_data={"search": {"year": "2000"}}, lyric="[00:00.00]测试歌词", identifier="smoke", ext="wav", download_url="https://example.invalid/local-test.wav", download_url_status={"ok": True}, downloaded_contents=content.getvalue())
        events = CollectedEvents()
        request = {"kind": "download", "songs": [{"index": 0, "song": song.todict()}], "output_dir": str(directory / "音乐"), "stage_dir": str(directory / "stage")}
        run_job(request, events)
        assert events.items[-1].get("succeeded") == 1, str(events.items)
        saved = Path(next(event["path"] for event in events.items if event["type"] == "item_done"))
        assert saved.name == "本地测试音频-MusicDL.wav"
        with wave.open(str(saved)) as audio:
            assert audio.getnframes() == 8000
        from mutagen import File
        tags = File(saved).tags
        assert str(tags["TIT2"]) == "本地测试音频"
        assert tags["TDRC"].text[0].year == 2000
        assert tags.getall("USLT")[0].text == song.lyric
        run_job(request, events)
        assert len(list(saved.parent.glob("*.wav"))) == 2
        app.downloads = DownloadTasks(directory / "jobs")
        local_rows = [{**song.todict(), "identifier": str(index), "resolved_quality": "lossless"} for index in range(MAX_DOWNLOADS)]
        app.downloads.directory.mkdir(parents=True, exist_ok=True)
        with _publish_lock(app.downloads.directory / "publish.lock"):
            tasks = app.downloads.submit([{"index": index, "song": row} for index, row in enumerate(local_rows)], directory / "并发音乐", "lossless")
            assert len(app.downloads.jobs) == MAX_DOWNLOADS
            assert all(task.process.is_alive() for task in tasks)
        app.download_total = MAX_DOWNLOADS
        app.download_completed = app.download_succeeded = app.download_failed = 0
        try:
            try:
                app.downloads.check_capacity(1)
            except DownloadLimitError:
                pass
            else:
                raise AssertionError("The eleventh download must be rejected")
            app._reset_results()
            app._event({"type": "search_done", "songs": [{"source": "QQMusicClient", "identifier": "new-search", "song_name": "另一次搜索"}]})
            app._refresh_download_progress()
            assert str(app.search_button["state"]) == "normal"
            assert str(app.source_combo["state"]) == "readonly"
            deadline = time.monotonic() + 40
            while app.downloads.jobs and time.monotonic() < deadline:
                for task, event in app.downloads.poll():
                    app._event(event, task)
                root.update()
                time.sleep(0.01)
            assert not app.downloads.jobs, "Concurrent local downloads timed out"
            assert app.download_succeeded == MAX_DOWNLOADS and app.download_failed == 0
            assert app.rows[0]["song_name"] == "另一次搜索"
            assert not app.download_paths
            paths = list((directory / "并发音乐").glob("*.wav"))
            assert len(paths) == MAX_DOWNLOADS
            assert len(list((directory / "并发音乐").glob("*.lrc"))) == MAX_DOWNLOADS
            assert all(str(File(path).tags["TIT2"]) == "本地测试音频" for path in paths)
        finally:
            app.downloads.stop_all()
    root.destroy()
    return {"ok": True, "app_version": APP_VERSION, "musicdl_version": __version__, "icons": app.icon_sizes, "checks": ["gui_offline_start", "compact_song_columns", "source_quality_menus", "lossless_default", "ten_song_pages", "cross_page_selection", "phase_progress_animation", "phase_elapsed_time", "download_result_status_icons", "dpi_aware_window_icons", "ssl_context", "five_source_initialization", "download_local_audio", "song_artist_filename", "embedded_tags_roundtrip", "chinese_paths", "keep_existing_files", "ten_concurrent_local_downloads", "eleventh_download_rejected", "search_controls_available_during_download", "new_search_rows_unchanged", "concurrent_same_name_files_and_lyrics"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--search-test")
    parser.add_argument("--network-test", action="store_true")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--page", type=int)
    parser.add_argument("--source", choices=list(SOURCES.values()), default="NeteaseMusicClient")
    parser.add_argument("--report")
    args = parser.parse_args()
    result = None
    if args.network_test:
        import requests
        import certifi
        try:
            response = requests.post("https://music.163.com/api/cloudsearch/pc", data={"s": "谢霆锋", "type": 1, "limit": 1, "offset": 0}, timeout=20)
            response.raise_for_status()
            result = {"ok": True, "http_status": response.status_code, "song_count": len(response.json().get("result", {}).get("songs", []))}
        except Exception:
            result = {"ok": False, "error": traceback.format_exc(), "certifi_exists": Path(certifi.where()).is_file()}
    elif args.self_test:
        result = smoke_test()
    elif args.search_test:
        events = CollectedEvents()
        started = time.perf_counter()
        run_job({"kind": "search", "keyword": args.search_test, "count": args.count, "page": args.page, "source": args.source, "cache_dir": str(data_folder() / "cache")}, events)
        event = events.items[-1]
        fields = ("song_name", "singers", "album", "duration", "ext", "file_size")
        rows = event.get("songs", [])
        result = {"ok": event["type"] == "search_done", "count": len(rows), "elapsed_seconds": round(time.perf_counter() - started, 3), "quality_options": list(quality_choices(args.source)), "songs": [{**{key: song.get(key) for key in fields}, "available_quality_options": [quality_label(level, args.source) for level in available_levels(song) if level in quality_choices(args.source).values()]} for song in rows], "error": event.get("message")}
    else:
        import tkinter as tk
        with contextlib.suppress(Exception):
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        root = tk.Tk()
        MusicDLApp(root)
        root.mainloop()
    if result is not None:
        report = json.dumps(result, ensure_ascii=False, indent=2)
        if args.report:
            Path(args.report).write_text(report, encoding="utf-8")
        elif sys.stdout:
            print(report)
        return 0 if result["ok"] else 1
    return 0


if __name__ == "__main__":
    mp.freeze_support()
    try:
        raise SystemExit(main())
    except Exception:
        details = traceback.format_exc()
        path = data_folder() / "startup-error.log"
        path.write_text(details, encoding="utf-8")
        if "--report" in sys.argv:
            Path(sys.argv[sys.argv.index("--report") + 1]).write_text(json.dumps({"ok": False, "error": details}), encoding="utf-8")
        else:
            ctypes.windll.user32.MessageBoxW(0, f"启动失败，详情已保存到：\n{path}", "MusicDLer", 16)
        raise SystemExit(1)
