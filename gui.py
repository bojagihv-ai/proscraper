"""
gui.py  —  메인 GUI (customtkinter 기반)
─────────────────────────────────────────
pip install customtkinter
"""

import json
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

# customtkinter가 없으면 표준 tkinter로 폴백
try:
    import customtkinter as ctk
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("blue")
    USE_CTK = True
except ImportError:
    USE_CTK = False
    import tkinter as ctk  # noqa: F811 — fallback

# 프로젝트 루트를 path에 추가
sys.path.insert(0, str(Path(__file__).parent))

from job_queue import JobQueue
from monitor import monitor
from proxy_manager import ProxyManager


# ─── 색상 상수 ──────────────────────────────────────────
C_BG        = "#1a1a2e"
C_PANEL     = "#16213e"
C_ACCENT    = "#0f3460"
C_BLUE      = "#4361ee"
C_GREEN     = "#2ec4b6"
C_RED       = "#e94560"
C_YELLOW    = "#f9c74f"
C_TEXT      = "#e0e0e0"
C_SUBTEXT   = "#a0a0b0"
C_BORDER    = "#2a2a4a"


# ─── 유틸 위젯 ──────────────────────────────────────────

def _label(parent, text, fg=C_TEXT, font_size=11, bold=False, **kw):
    font = ("Segoe UI", font_size, "bold" if bold else "normal")
    if USE_CTK:
        return ctk.CTkLabel(parent, text=text, text_color=fg, font=font, **kw)
    lbl = tk.Label(parent, text=text, fg=fg, bg=C_PANEL,
                   font=font, **kw)
    return lbl


def _btn(parent, text, command, width=120, color=C_BLUE, **kw):
    if USE_CTK:
        return ctk.CTkButton(parent, text=text, command=command,
                             width=width, fg_color=color,
                             hover_color=C_ACCENT, font=("Segoe UI", 11), **kw)
    return tk.Button(parent, text=text, command=command, bg=color,
                     fg="white", relief="flat", padx=8, pady=4, **kw)


def _entry(parent, width=300, **kw):
    if USE_CTK:
        return ctk.CTkEntry(parent, width=width,
                            fg_color=C_ACCENT, text_color=C_TEXT,
                            border_color=C_BORDER, **kw)
    return tk.Entry(parent, width=width//8, bg=C_ACCENT,
                    fg=C_TEXT, insertbackground=C_TEXT, **kw)


def _frame(parent, **kw):
    if USE_CTK:
        return ctk.CTkFrame(parent, fg_color=C_PANEL,
                            corner_radius=8, **kw)
    f = tk.Frame(parent, bg=C_PANEL, **kw)
    return f


# ─── 메인 앱 ────────────────────────────────────────────

class ScraperApp:
    def __init__(self) -> None:
        if USE_CTK:
            self.root = ctk.CTk()
        else:
            self.root = tk.Tk()

        self.root.title("ProScraper — 전문 크롤링 도구")
        self.root.geometry("1100x780")
        self.root.configure(bg=C_BG)
        self.root.resizable(True, True)

        self._log_queue: queue.Queue = queue.Queue()
        self._running = False
        self._thread: threading.Thread | None = None
        self._job_queue = JobQueue()

        self._build_ui()
        self._start_log_poller()
        self._start_stats_poller()

        # 모니터 콜백 등록
        monitor.add_listener(self._on_stats_update)

    # ─── UI 구성 ────────────────────────────────────────

    def _build_ui(self) -> None:
        # 헤더
        header = tk.Frame(self.root, bg=C_ACCENT, height=50)
        header.pack(fill="x")
        tk.Label(header, text="  ProScraper", bg=C_ACCENT, fg="white",
                 font=("Segoe UI", 16, "bold")).pack(side="left", pady=8)
        tk.Label(header, text="전문 안티봇 우회 크롤러 v2.0",
                 bg=C_ACCENT, fg=C_SUBTEXT,
                 font=("Segoe UI", 10)).pack(side="left", padx=10, pady=8)

        # 탭 컨테이너
        notebook = ttk.Notebook(self.root)
        notebook.pack(fill="both", expand=True, padx=10, pady=(5, 0))

        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TNotebook", background=C_BG, borderwidth=0)
        style.configure("TNotebook.Tab", background=C_PANEL, foreground=C_TEXT,
                        padding=[12, 6], font=("Segoe UI", 10))
        style.map("TNotebook.Tab",
                  background=[("selected", C_BLUE)],
                  foreground=[("selected", "white")])

        # 탭 생성
        tab_crawl    = tk.Frame(notebook, bg=C_BG)
        tab_proxy    = tk.Frame(notebook, bg=C_BG)
        tab_settings = tk.Frame(notebook, bg=C_BG)
        tab_monitor  = tk.Frame(notebook, bg=C_BG)
        tab_results  = tk.Frame(notebook, bg=C_BG)
        tab_dist     = tk.Frame(notebook, bg=C_BG)
        tab_db       = tk.Frame(notebook, bg=C_BG)
        tab_bypass   = tk.Frame(notebook, bg=C_BG)   # 11~24: 고급 우회 기능
        tab_tools    = tk.Frame(notebook, bg=C_BG)   # 보조 도구 모음

        notebook.add(tab_crawl,    text="  크롤링  ")
        notebook.add(tab_proxy,    text="  프록시  ")
        notebook.add(tab_bypass,   text="  우회 엔진  ")
        notebook.add(tab_settings, text="  설정  ")
        notebook.add(tab_monitor,  text="  모니터링  ")
        notebook.add(tab_results,  text="  결과  ")
        notebook.add(tab_dist,     text="  분산 크롤링  ")
        notebook.add(tab_db,       text="  데이터베이스  ")
        notebook.add(tab_tools,    text="  도구  ")

        self._build_crawl_tab(tab_crawl)
        self._build_proxy_tab(tab_proxy)
        self._build_bypass_tab(tab_bypass)
        self._build_settings_tab(tab_settings)
        self._build_monitor_tab(tab_monitor)
        self._build_results_tab(tab_results)
        self._build_dist_tab(tab_dist)
        self._build_db_tab(tab_db)
        self._build_tools_tab(tab_tools)

        # 하단 상태바
        self._build_statusbar()

    # ─── 크롤링 탭 ──────────────────────────────────────

    def _build_crawl_tab(self, parent) -> None:
        left = tk.Frame(parent, bg=C_BG, width=420)
        left.pack(side="left", fill="both", padx=(10, 5), pady=10)
        left.pack_propagate(False)

        right = tk.Frame(parent, bg=C_BG)
        right.pack(side="right", fill="both", expand=True, padx=(5, 10), pady=10)

        # ── URL 입력 영역 ──
        pnl = tk.LabelFrame(left, text=" URL 목록 ", bg=C_PANEL,
                            fg=C_SUBTEXT, font=("Segoe UI", 10), bd=1, relief="solid")
        pnl.pack(fill="both", expand=True)

        btn_row = tk.Frame(pnl, bg=C_PANEL)
        btn_row.pack(fill="x", padx=8, pady=(8, 4))

        tk.Button(btn_row, text="파일 불러오기", command=self._load_url_file,
                  bg=C_ACCENT, fg=C_TEXT, relief="flat", padx=8, pady=3,
                  font=("Segoe UI", 9)).pack(side="left", padx=(0, 4))
        tk.Button(btn_row, text="전체 삭제", command=self._clear_urls,
                  bg="#3a1a1a", fg=C_RED, relief="flat", padx=8, pady=3,
                  font=("Segoe UI", 9)).pack(side="left")

        self._url_count_lbl = tk.Label(btn_row, text="0개",
                                       bg=C_PANEL, fg=C_SUBTEXT,
                                       font=("Segoe UI", 9))
        self._url_count_lbl.pack(side="right")

        self._url_text = scrolledtext.ScrolledText(
            pnl, bg=C_ACCENT, fg=C_TEXT, insertbackground=C_TEXT,
            font=("Consolas", 10), relief="flat", height=14,
        )
        self._url_text.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._url_text.bind("<KeyRelease>", self._on_url_changed)

        # ── 기능 옵션 ──
        opt_pnl = tk.LabelFrame(left, text=" 크롤링 옵션 ",
                                 bg=C_PANEL, fg=C_SUBTEXT,
                                 font=("Segoe UI", 10), bd=1, relief="solid")
        opt_pnl.pack(fill="x", pady=(8, 0))

        self._opt_vars = {}
        options = [
            ("tls",        "TLS 지문 위장 (우선순위 1)",   True),
            ("async_mode", "비동기 크롤링 (우선순위 2)",   True),
            ("playwright", "Playwright JS 렌더링 (폴백)",  False),
            ("captcha",    "CAPTCHA 자동 해결",            False),
            ("link_track", "링크 자동 추적 (BFS)",         False),
            ("ai_selector","AI CSS 셀렉터 자동 생성",      False),
        ]
        for i, (key, label, default) in enumerate(options):
            var = tk.BooleanVar(value=default)
            self._opt_vars[key] = var
            row = tk.Frame(opt_pnl, bg=C_PANEL)
            row.pack(fill="x", padx=10, pady=1)
            cb = tk.Checkbutton(row, text=label, variable=var,
                                bg=C_PANEL, fg=C_TEXT, selectcolor=C_ACCENT,
                                activebackground=C_PANEL, activeforeground=C_TEXT,
                                font=("Segoe UI", 9))
            cb.pack(side="left")

        # 동시성 설정
        conc_row = tk.Frame(opt_pnl, bg=C_PANEL)
        conc_row.pack(fill="x", padx=10, pady=(4, 8))
        tk.Label(conc_row, text="동시 요청 수:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left")
        self._concurrency_var = tk.IntVar(value=10)
        tk.Spinbox(conc_row, from_=1, to=50, textvariable=self._concurrency_var,
                   width=5, bg=C_ACCENT, fg=C_TEXT, buttonbackground=C_ACCENT,
                   font=("Segoe UI", 9)).pack(side="left", padx=6)

        # ── 실행 버튼 ──
        ctrl_row = tk.Frame(left, bg=C_BG)
        ctrl_row.pack(fill="x", pady=8)

        self._start_btn = tk.Button(
            ctrl_row, text="▶  크롤링 시작",
            command=self._start_crawl,
            bg=C_GREEN, fg="white", relief="flat",
            font=("Segoe UI", 12, "bold"), padx=20, pady=8,
        )
        self._start_btn.pack(side="left", fill="x", expand=True, padx=(0, 4))

        self._stop_btn = tk.Button(
            ctrl_row, text="■  중지",
            command=self._stop_crawl,
            bg=C_RED, fg="white", relief="flat",
            font=("Segoe UI", 12, "bold"), padx=12, pady=8,
            state="disabled",
        )
        self._stop_btn.pack(side="left")

        # ── 로그 출력 ──
        log_pnl = tk.LabelFrame(right, text=" 실시간 로그 ",
                                 bg=C_PANEL, fg=C_SUBTEXT,
                                 font=("Segoe UI", 10), bd=1, relief="solid")
        log_pnl.pack(fill="both", expand=True)

        self._log_text = scrolledtext.ScrolledText(
            log_pnl, bg="#0d1117", fg="#58a6ff",
            font=("Consolas", 9), relief="flat", state="disabled",
        )
        self._log_text.pack(fill="both", expand=True, padx=6, pady=6)

        # 태그 색상
        self._log_text.tag_configure("ok",      foreground="#2ec4b6")
        self._log_text.tag_configure("fail",    foreground="#e94560")
        self._log_text.tag_configure("warn",    foreground="#f9c74f")
        self._log_text.tag_configure("info",    foreground="#58a6ff")
        self._log_text.tag_configure("blocked", foreground="#ff6b6b")

        log_btn_row = tk.Frame(right, bg=C_BG)
        log_btn_row.pack(fill="x", pady=(4, 0))
        tk.Button(log_btn_row, text="로그 지우기", command=self._clear_log,
                  bg=C_ACCENT, fg=C_TEXT, relief="flat", padx=8, pady=2,
                  font=("Segoe UI", 9)).pack(side="right")

        # ── 진행 바 ──
        self._progress_var = tk.DoubleVar(value=0)
        self._progress = ttk.Progressbar(
            right, variable=self._progress_var, maximum=100,
        )
        self._progress.pack(fill="x", pady=(4, 0))

    # ─── 프록시 탭 ──────────────────────────────────────

    def _build_proxy_tab(self, parent) -> None:
        top = tk.Frame(parent, bg=C_BG)
        top.pack(fill="x", padx=10, pady=10)

        tk.Label(top, text="프록시 목록 (한 줄에 하나 — http://user:pass@host:port)",
                 bg=C_BG, fg=C_SUBTEXT, font=("Segoe UI", 10)).pack(anchor="w")

        self._proxy_text = scrolledtext.ScrolledText(
            parent, bg=C_ACCENT, fg=C_TEXT, insertbackground=C_TEXT,
            font=("Consolas", 10), relief="flat", height=20,
        )
        self._proxy_text.pack(fill="both", expand=True, padx=10, pady=(0, 8))

        btn_row = tk.Frame(parent, bg=C_BG)
        btn_row.pack(fill="x", padx=10, pady=(0, 10))

        tk.Button(btn_row, text="파일에서 불러오기", command=self._load_proxy_file,
                  bg=C_ACCENT, fg=C_TEXT, relief="flat", padx=10, pady=4,
                  font=("Segoe UI", 9)).pack(side="left", padx=(0, 6))
        tk.Button(btn_row, text="저장", command=self._save_proxies,
                  bg=C_BLUE, fg="white", relief="flat", padx=10, pady=4,
                  font=("Segoe UI", 9)).pack(side="left")

        # 프록시 상태 표
        info_pnl = tk.LabelFrame(parent, text=" 프록시 상태 ",
                                  bg=C_PANEL, fg=C_SUBTEXT,
                                  font=("Segoe UI", 10), bd=1, relief="solid")
        info_pnl.pack(fill="x", padx=10, pady=(0, 10))

        cols = ("proxy", "status", "fail_count")
        self._proxy_tree = ttk.Treeview(info_pnl, columns=cols,
                                         show="headings", height=6)
        self._proxy_tree.heading("proxy",      text="프록시")
        self._proxy_tree.heading("status",     text="상태")
        self._proxy_tree.heading("fail_count", text="실패 수")
        self._proxy_tree.column("proxy",      width=360)
        self._proxy_tree.column("status",     width=80)
        self._proxy_tree.column("fail_count", width=80)
        self._proxy_tree.pack(fill="x", padx=6, pady=6)

    # ─── 설정 탭 ────────────────────────────────────────

    def _build_settings_tab(self, parent) -> None:
        canvas = tk.Canvas(parent, bg=C_BG, highlightthickness=0)
        canvas.pack(fill="both", expand=True)
        frame = tk.Frame(canvas, bg=C_BG)
        canvas.create_window((0, 0), window=frame, anchor="nw")

        def _section(title):
            f = tk.LabelFrame(frame, text=f" {title} ",
                              bg=C_PANEL, fg=C_SUBTEXT,
                              font=("Segoe UI", 10), bd=1, relief="solid")
            f.pack(fill="x", padx=15, pady=(10, 0))
            return f

        def _row(parent, label, widget_fn, default=""):
            r = tk.Frame(parent, bg=C_PANEL)
            r.pack(fill="x", padx=10, pady=4)
            tk.Label(r, text=label, bg=C_PANEL, fg=C_TEXT,
                     font=("Segoe UI", 9), width=26, anchor="w").pack(side="left")
            w = widget_fn(r)
            w.pack(side="left", padx=6)
            return w

        # 요청 설정
        s1 = _section("요청 설정")
        self._delay_min  = _row(s1, "최소 지연 (초):",
                                 lambda p: tk.Entry(p, width=8, bg=C_ACCENT, fg=C_TEXT,
                                                    insertbackground=C_TEXT))
        self._delay_min.insert(0, "2.0")
        self._delay_max  = _row(s1, "최대 지연 (초):",
                                 lambda p: tk.Entry(p, width=8, bg=C_ACCENT, fg=C_TEXT,
                                                    insertbackground=C_TEXT))
        self._delay_max.insert(0, "8.0")
        self._max_retry  = _row(s1, "최대 재시도 횟수:",
                                 lambda p: tk.Entry(p, width=8, bg=C_ACCENT, fg=C_TEXT,
                                                    insertbackground=C_TEXT))
        self._max_retry.insert(0, "3")
        self._timeout    = _row(s1, "타임아웃 (초):",
                                 lambda p: tk.Entry(p, width=8, bg=C_ACCENT, fg=C_TEXT,
                                                    insertbackground=C_TEXT))
        self._timeout.insert(0, "30")

        # CAPTCHA 설정
        s2 = _section("CAPTCHA 설정")
        self._captcha_key = _row(s2, "2Captcha API 키:",
                                  lambda p: tk.Entry(p, width=36, bg=C_ACCENT, fg=C_TEXT,
                                                     insertbackground=C_TEXT, show="*"))

        # 출력 설정
        s3 = _section("출력 설정")
        self._output_dir_var = tk.StringVar(value="output")
        _row(s3, "출력 디렉터리:",
             lambda p: tk.Entry(p, textvariable=self._output_dir_var,
                                width=30, bg=C_ACCENT, fg=C_TEXT, insertbackground=C_TEXT))

        self._output_fmt_var = tk.StringVar(value="json")
        fmt_row = tk.Frame(s3, bg=C_PANEL)
        fmt_row.pack(fill="x", padx=10, pady=4)
        tk.Label(fmt_row, text="출력 형식:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9), width=26, anchor="w").pack(side="left")
        for fmt in ("json", "csv"):
            tk.Radiobutton(fmt_row, text=fmt.upper(), variable=self._output_fmt_var,
                           value=fmt, bg=C_PANEL, fg=C_TEXT,
                           selectcolor=C_ACCENT, activebackground=C_PANEL).pack(side="left", padx=4)

        # AI 설정
        s4 = _section("AI 셀렉터 설정 (선택)")
        self._ai_key = _row(s4, "Anthropic API 키:",
                             lambda p: tk.Entry(p, width=36, bg=C_ACCENT, fg=C_TEXT,
                                                insertbackground=C_TEXT, show="*"))

        # 저장 버튼
        tk.Button(frame, text="설정 저장", command=self._save_settings,
                  bg=C_GREEN, fg="white", relief="flat",
                  font=("Segoe UI", 11, "bold"), padx=20, pady=6).pack(pady=15)

    # ─── 모니터링 탭 ────────────────────────────────────

    def _build_monitor_tab(self, parent) -> None:
        # 통계 카드
        card_frame = tk.Frame(parent, bg=C_BG)
        card_frame.pack(fill="x", padx=10, pady=10)

        self._stat_labels = {}
        stats_def = [
            ("total",        "전체",       C_TEXT),
            ("success",      "성공",       C_GREEN),
            ("failed",       "실패",       C_RED),
            ("blocked",      "차단",       C_YELLOW),
            ("rps",          "RPS",        C_BLUE),
            ("success_rate", "성공률 %",   C_GREEN),
            ("elapsed_sec",  "경과 (초)",  C_SUBTEXT),
            ("mb_downloaded","다운 (MB)",  C_SUBTEXT),
        ]
        for i, (key, label, color) in enumerate(stats_def):
            card = tk.Frame(card_frame, bg=C_PANEL, bd=1, relief="solid", width=110, height=70)
            card.grid(row=i // 4, column=i % 4, padx=5, pady=5, sticky="nsew")
            card.pack_propagate(False)
            card_frame.grid_columnconfigure(i % 4, weight=1)

            tk.Label(card, text=label, bg=C_PANEL, fg=C_SUBTEXT,
                     font=("Segoe UI", 8)).pack(pady=(8, 0))
            lbl = tk.Label(card, text="0", bg=C_PANEL, fg=color,
                           font=("Segoe UI", 18, "bold"))
            lbl.pack()
            self._stat_labels[key] = lbl

        # 속도 게이지
        gauge_frame = tk.Frame(parent, bg=C_BG)
        gauge_frame.pack(fill="x", padx=10)
        tk.Label(gauge_frame, text="적응형 속도 제한 — 현재 delay:",
                 bg=C_BG, fg=C_SUBTEXT, font=("Segoe UI", 9)).pack(side="left")
        self._delay_lbl = tk.Label(gauge_frame, text="—", bg=C_BG, fg=C_YELLOW,
                                    font=("Segoe UI", 9, "bold"))
        self._delay_lbl.pack(side="left", padx=4)

        # 실시간 로그
        log_pnl = tk.LabelFrame(parent, text=" 이벤트 로그 ",
                                  bg=C_PANEL, fg=C_SUBTEXT,
                                  font=("Segoe UI", 10), bd=1, relief="solid")
        log_pnl.pack(fill="both", expand=True, padx=10, pady=10)

        self._monitor_log = scrolledtext.ScrolledText(
            log_pnl, bg="#0d1117", fg=C_TEXT,
            font=("Consolas", 9), relief="flat", state="disabled",
        )
        self._monitor_log.pack(fill="both", expand=True, padx=6, pady=6)

    # ─── 결과 탭 ────────────────────────────────────────

    def _build_results_tab(self, parent) -> None:
        ctrl = tk.Frame(parent, bg=C_BG)
        ctrl.pack(fill="x", padx=10, pady=10)

        tk.Button(ctrl, text="결과 파일 열기", command=self._open_results,
                  bg=C_BLUE, fg="white", relief="flat", padx=10, pady=4,
                  font=("Segoe UI", 9)).pack(side="left", padx=(0, 6))
        tk.Button(ctrl, text="폴더 열기", command=self._open_output_folder,
                  bg=C_ACCENT, fg=C_TEXT, relief="flat", padx=10, pady=4,
                  font=("Segoe UI", 9)).pack(side="left")

        self._result_count_lbl = tk.Label(ctrl, text="결과 없음",
                                           bg=C_BG, fg=C_SUBTEXT,
                                           font=("Segoe UI", 9))
        self._result_count_lbl.pack(side="right")

        cols = ("url", "status", "title", "http_code")
        self._result_tree = ttk.Treeview(parent, columns=cols,
                                          show="headings", height=25)
        self._result_tree.heading("url",       text="URL")
        self._result_tree.heading("status",    text="상태")
        self._result_tree.heading("title",     text="제목")
        self._result_tree.heading("http_code", text="HTTP")
        self._result_tree.column("url",       width=400)
        self._result_tree.column("status",    width=80)
        self._result_tree.column("title",     width=300)
        self._result_tree.column("http_code", width=60)

        scrollbar = ttk.Scrollbar(parent, orient="vertical",
                                   command=self._result_tree.yview)
        self._result_tree.configure(yscrollcommand=scrollbar.set)
        self._result_tree.pack(fill="both", expand=True,
                                padx=(10, 0), pady=(0, 10), side="left")
        scrollbar.pack(side="right", fill="y", pady=(0, 10), padx=(0, 10))

        # 태그 색상
        style = ttk.Style()
        self._result_tree.tag_configure("ok",      foreground="#2ec4b6")
        self._result_tree.tag_configure("failed",  foreground="#e94560")
        self._result_tree.tag_configure("blocked", foreground="#f9c74f")

    # ─── 상태바 ─────────────────────────────────────────

    def _build_statusbar(self) -> None:
        bar = tk.Frame(self.root, bg=C_ACCENT, height=24)
        bar.pack(fill="x", side="bottom")

        self._status_lbl = tk.Label(bar, text="준비됨",
                                     bg=C_ACCENT, fg=C_TEXT,
                                     font=("Segoe UI", 9))
        self._status_lbl.pack(side="left", padx=10)

        self._queue_lbl = tk.Label(bar, text="큐: 0",
                                    bg=C_ACCENT, fg=C_SUBTEXT,
                                    font=("Segoe UI", 9))
        self._queue_lbl.pack(side="right", padx=10)

    # ─── 크롤링 제어 ────────────────────────────────────

    def _start_crawl(self) -> None:
        urls = self._get_urls()
        if not urls:
            messagebox.showwarning("경고", "URL을 입력하세요.")
            return

        self._running = True
        self._start_btn.config(state="disabled")
        self._stop_btn.config(state="normal")
        self._progress_var.set(0)
        monitor.reset()
        self._log("크롤링 시작 — %d개 URL" % len(urls), "info")

        options = {k: v.get() for k, v in self._opt_vars.items()}
        options["concurrency"] = self._concurrency_var.get()

        bypass = self._get_bypass_config()

        self._thread = threading.Thread(
            target=self._crawl_worker, args=(urls, options, bypass), daemon=True
        )
        self._thread.start()

    def _stop_crawl(self) -> None:
        self._running = False
        self._log("중지 요청됨...", "warn")

    def _crawl_worker(self, urls: list, options: dict, bypass: dict = None) -> None:
        """별도 스레드에서 실행되는 크롤링 로직."""
        bypass = bypass or {}
        doh = None
        try:
            proxies_raw = self._get_proxies()

            # ── DoH 활성화 ──
            if bypass.get("use_doh"):
                try:
                    from doh_resolver import DoHResolver
                    doh = DoHResolver()
                    doh.patch_socket()
                    self._log("DoH 활성화 (Cloudflare DNS over HTTPS)", "ok")
                except Exception as e:
                    self._log(f"DoH 초기화 실패: {e}", "warn")

            # ── 프록시 품질 검증 ──
            if bypass.get("socks5_validate") and proxies_raw:
                proxies_raw = self._run_proxy_validation_sync(proxies_raw)

            pm = ProxyManager(proxy_list=proxies_raw) if proxies_raw else ProxyManager()

            # ── 상용 봇 방어 쿠키 사전 획득 ──
            bypass_cookies: dict = {}
            if urls and any(bypass.get(k) for k in ("akamai", "datadome", "perimeterx")):
                bypass_cookies = self._acquire_bypass_cookies_sync(urls[0], bypass, pm)

            # ── 세션 워밍업 ──
            if bypass.get("session_warmup") and urls:
                self._do_session_warmup(urls[0], bypass)

            if options.get("async_mode"):
                self._run_async_mode(urls, pm, options, bypass, bypass_cookies)
            else:
                self._run_sync_mode(urls, pm, options, bypass, bypass_cookies)

        except Exception as e:
            self._log(f"크롤링 오류: {e}", "fail")
        finally:
            if doh:
                try:
                    doh.unpatch_socket()
                except Exception:
                    pass
            self.root.after(0, self._on_crawl_done)

    def _run_async_mode(self, urls, pm, options,
                         bypass: dict = None, bypass_cookies: dict = None) -> None:
        from async_crawler import run_async_crawl
        from bs4 import BeautifulSoup
        bypass = bypass or {}
        bypass_cookies = bypass_cookies or {}

        # 고급 지문 스크립트 준비 알림
        if any(bypass.get(k) for k in ("audio_fingerprint", "font_fingerprint",
                                        "battery_spoof", "math_noise")):
            try:
                from advanced_fingerprint import get_advanced_stealth_script
                get_advanced_stealth_script()  # 미리 로드 (Playwright 주입 시 사용)
                self._log("고급 지문 위장 스크립트 준비됨", "ok")
            except Exception:
                pass

        if bypass.get("hpack_fingerprint"):
            self._log("HTTP/2 HPACK Chrome 지문 위장 활성화됨", "ok")

        # Honeypot 감지기
        detector = None
        if bypass.get("honeypot_detect"):
            try:
                from honeypot_detector import HoneypotDetector
                detector = HoneypotDetector()
                self._log("Honeypot 감지기 활성화", "ok")
            except Exception:
                pass

        if bypass_cookies:
            self._log(f"우회 쿠키 {len(bypass_cookies)}개 적용됨", "ok")

        results_data = []

        def on_result(r):
            if not self._running:
                return

            # Honeypot 감지 (응답 HTML 분석)
            if detector and r.html:
                try:
                    report = detector.analyze(r.html, r.url)
                    if not report.is_safe:
                        self._log(
                            f"[Honeypot 위험] {report.summary()} — {r.url[:60]}", "warn")
                    elif report.suspicious_links:
                        self._log(
                            f"[Honeypot 의심] 숨김 링크 {len(report.suspicious_links)}개"
                            f" — {r.url[:60]}", "warn")
                except Exception:
                    pass

            tag = "ok" if r.status == "ok" else "fail" if r.status == "failed" else "blocked"
            self._log(f"[{r.http_code}] {r.status.upper()} — {r.url[:70]}", tag)
            monitor.record(r.url, r.status, r.http_code, r.elapsed)

            title = ""
            if r.html:
                soup = BeautifulSoup(r.html, "lxml")
                title = soup.title.get_text(strip=True)[:60] if soup.title else ""
            self.root.after(0, self._add_result_row,
                            r.url, r.status, title, r.http_code)
            results_data.append({"url": r.url, "status": r.status,
                                  "title": title, "http_code": r.http_code})

            done = monitor.snapshot()["total"]
            pct = done / len(urls) * 100
            self.root.after(0, self._progress_var.set, pct)

        run_async_crawl(urls, pm, options.get("concurrency", 10), on_result)
        self._save_results_json(results_data)

    def _run_sync_mode(self, urls, pm, options,
                        bypass: dict = None, bypass_cookies: dict = None) -> None:
        from crawler import Crawler
        bypass = bypass or {}
        bypass_cookies = bypass_cookies or {}

        # Honeypot 감지기
        detector = None
        if bypass.get("honeypot_detect"):
            try:
                from honeypot_detector import HoneypotDetector
                detector = HoneypotDetector()
                self._log("Honeypot 감지기 활성화", "ok")
            except Exception:
                pass

        if bypass_cookies:
            self._log(f"우회 쿠키 {len(bypass_cookies)}개 적용됨", "ok")

        crawler = Crawler(proxy_manager=pm)
        results_data = []

        for i, url in enumerate(urls):
            if not self._running:
                break
            result = crawler._crawl_one(url)

            # Honeypot 감지
            if detector and getattr(result, "html", None):
                try:
                    report = detector.analyze(result.html, url)
                    if not report.is_safe:
                        self._log(
                            f"[Honeypot 위험] {report.summary()} — {url[:60]}", "warn")
                except Exception:
                    pass

            tag = "ok" if result.status == "ok" else "fail"
            self._log(f"[{result.http_code}] {result.status.upper()} — {url[:70]}", tag)
            monitor.record(url, result.status, result.http_code)

            self.root.after(0, self._add_result_row,
                            url, result.status, result.title[:60], result.http_code)
            results_data.append({"url": url, "status": result.status,
                                  "title": result.title, "http_code": result.http_code})
            pct = (i + 1) / len(urls) * 100
            self.root.after(0, self._progress_var.set, pct)

        self._save_results_json(results_data)

    # ─── 우회 헬퍼 ─────────────────────────────────────────

    def _get_bypass_config(self) -> dict:
        """우회 엔진 탭의 현재 설정을 dict로 반환한다."""
        cfg = {k: v.get() for k, v in self._bypass_vars.items()}
        cfg["stt_engine"]         = self._stt_engine_var.get()
        cfg["turnstile_provider"] = self._turnstile_provider_var.get()
        cfg["warmup_pages_count"] = self._warmup_pages_var.get()
        cfg["tor_password"]       = self._tor_pass_var.get()
        return cfg

    def _run_proxy_validation_sync(self, proxies: list) -> list:
        """크롤링 전 프록시를 검증하고 사용 가능한 것만 반환한다."""
        try:
            from proxy_validator import ProxyValidator
            self._log(f"프록시 품질 검증 중 ({len(proxies)}개)...", "info")
            validator = ProxyValidator(workers=min(20, len(proxies)))
            results = validator.validate_all(proxies)
            usable = [r.url for r in results if r.is_usable()]
            self._log(f"검증 완료: {len(usable)}/{len(proxies)}개 사용 가능", "ok")
            return usable if usable else proxies
        except Exception as e:
            self._log(f"프록시 검증 실패 (원본 사용): {e}", "warn")
            return proxies

    def _acquire_bypass_cookies_sync(self, url: str, bypass: dict, pm) -> dict:
        """Akamai/DataDome/PerimeterX 쿠키를 Playwright로 사전 획득한다."""
        import asyncio
        proxy_dict = pm.get() if pm else None
        proxy_url = proxy_dict.get("https") if proxy_dict else None

        async def _collect() -> dict:
            result: dict = {}

            if bypass.get("akamai"):
                try:
                    from akamai_bypass import AkamaiBypass
                    c = await AkamaiBypass().get_cookies(url, proxy=proxy_url)
                    if c:
                        result.update(c)
                        self._log(f"Akamai 쿠키 획득 ({len(c)}개)", "ok")
                except Exception as e:
                    self._log(f"Akamai 우회 실패: {e}", "warn")

            if bypass.get("datadome"):
                try:
                    from datadome_bypass import DataDomeBypass
                    dd_val = await DataDomeBypass().solve(url, proxy=proxy_url)
                    if dd_val:
                        result["datadome"] = dd_val
                        self._log("DataDome 쿠키 획득", "ok")
                except Exception as e:
                    self._log(f"DataDome 우회 실패: {e}", "warn")

            if bypass.get("perimeterx"):
                try:
                    from perimeterx_bypass import PerimeterXBypass
                    px = await PerimeterXBypass().get_px_cookies(url, proxy=proxy_url)
                    if px:
                        result.update(px)
                        self._log(f"PerimeterX 쿠키 획득 ({len(px)}개)", "ok")
                except Exception as e:
                    self._log(f"PerimeterX 우회 실패: {e}", "warn")

            return result

        try:
            self._log("상용 봇 방어 쿠키 사전 획득 중...", "info")
            return asyncio.run(_collect())
        except Exception as e:
            self._log(f"쿠키 사전 획득 실패: {e}", "warn")
            return {}

    def _do_session_warmup(self, url: str, bypass: dict) -> None:
        """Playwright 세션 워밍업을 실행한다."""
        import asyncio
        try:
            from session_warmup import SessionWarmup
            pages = bypass.get("warmup_pages_count", 3)
            self._log(f"세션 워밍업 시작 (탐색 {pages}페이지)...", "info")
            warmer = SessionWarmup(
                nav_pages=pages,
                warmup_duration=pages * 10.0,
            )
            asyncio.run(warmer.warmup(url))
            self._log("세션 워밍업 완료", "ok")
        except Exception as e:
            self._log(f"세션 워밍업 실패 (계속 진행): {e}", "warn")

    def _on_crawl_done(self) -> None:
        self._running = False
        self._start_btn.config(state="normal")
        self._stop_btn.config(state="disabled")
        snap = monitor.snapshot()
        self._log(
            f"완료 — 성공 {snap['success']} / 실패 {snap['failed']} / "
            f"차단 {snap['blocked']} | {snap['elapsed_sec']}초",
            "ok"
        )
        self._progress_var.set(100)
        self._status_lbl.config(text="완료")

    # ─── 결과 저장 ──────────────────────────────────────

    def _save_results_json(self, data: list) -> None:
        out_dir = Path(self._output_dir_var.get() if hasattr(self, "_output_dir_var") else "output")
        out_dir.mkdir(exist_ok=True)
        path = out_dir / "results.json"
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        count = len(data)
        self.root.after(0, self._result_count_lbl.config,
                        {"text": f"총 {count}건 저장됨"})

    # ─── 로그 유틸 ──────────────────────────────────────

    def _log(self, message: str, tag: str = "info") -> None:
        self._log_queue.put((message, tag))

    def _start_log_poller(self) -> None:
        def poll():
            try:
                while True:
                    msg, tag = self._log_queue.get_nowait()
                    for widget in (self._log_text, self._monitor_log):
                        widget.config(state="normal")
                        widget.insert("end", msg + "\n", tag)
                        widget.see("end")
                        widget.config(state="disabled")
            except queue.Empty:
                pass
            self.root.after(80, poll)
        self.root.after(80, poll)

    def _start_stats_poller(self) -> None:
        def poll():
            snap = monitor.snapshot()
            for key, lbl in self._stat_labels.items():
                val = snap.get(key, 0)
                lbl.config(text=str(val))
            self._queue_lbl.config(text=f"큐: {self._job_queue.stats()['pending']}")
            self.root.after(1000, poll)
        self.root.after(1000, poll)

    def _on_stats_update(self, snap: dict) -> None:
        pass  # _start_stats_poller가 주기적으로 처리

    # ─── 헬퍼 ───────────────────────────────────────────

    def _get_urls(self) -> list[str]:
        raw = self._url_text.get("1.0", "end").strip()
        return [line.strip() for line in raw.splitlines()
                if line.strip() and line.strip().startswith("http")]

    def _get_proxies(self) -> list[str]:
        if not hasattr(self, "_proxy_text"):
            return []
        raw = self._proxy_text.get("1.0", "end").strip()
        return [line.strip() for line in raw.splitlines() if line.strip()]

    def _on_url_changed(self, _event=None) -> None:
        count = len(self._get_urls())
        self._url_count_lbl.config(text=f"{count}개")

    def _load_url_file(self) -> None:
        path = filedialog.askopenfilename(
            title="URL 파일 선택",
            filetypes=[("텍스트 파일", "*.txt"), ("모든 파일", "*.*")]
        )
        if not path:
            return
        with open(path, encoding="utf-8") as f:
            content = f.read()
        self._url_text.delete("1.0", "end")
        self._url_text.insert("1.0", content)
        self._on_url_changed()

    def _clear_urls(self) -> None:
        self._url_text.delete("1.0", "end")
        self._url_count_lbl.config(text="0개")

    def _clear_log(self) -> None:
        self._log_text.config(state="normal")
        self._log_text.delete("1.0", "end")
        self._log_text.config(state="disabled")

    def _load_proxy_file(self) -> None:
        path = filedialog.askopenfilename(
            title="프록시 파일 선택",
            filetypes=[("텍스트 파일", "*.txt"), ("모든 파일", "*.*")]
        )
        if not path:
            return
        with open(path, encoding="utf-8") as f:
            content = f.read()
        self._proxy_text.delete("1.0", "end")
        self._proxy_text.insert("1.0", content)

    def _save_proxies(self) -> None:
        proxies = self._get_proxies()
        messagebox.showinfo("저장 완료", f"{len(proxies)}개 프록시가 적용됩니다.")

    def _save_settings(self) -> None:
        settings = {
            "delay_min": self._delay_min.get(),
            "delay_max": self._delay_max.get(),
            "max_retry": self._max_retry.get(),
            "timeout":   self._timeout.get(),
            "output_dir": self._output_dir_var.get(),
            "output_format": self._output_fmt_var.get(),
        }
        with open(".env", "w", encoding="utf-8") as f:
            for k, v in settings.items():
                f.write(f"{k.upper()}={v}\n")
        captcha = self._captcha_key.get()
        if captcha:
            os.environ["CAPTCHA_API_KEY"] = captcha
            with open(".env", "a", encoding="utf-8") as f:
                f.write(f"CAPTCHA_API_KEY={captcha}\n")
        ai_key = self._ai_key.get()
        if ai_key:
            os.environ["ANTHROPIC_API_KEY"] = ai_key
        messagebox.showinfo("저장 완료", "설정이 저장되었습니다.")

    def _add_result_row(self, url, status, title, http_code) -> None:
        tag = "ok" if status == "ok" else "failed" if status == "failed" else "blocked"
        self._result_tree.insert("", "end",
                                  values=(url, status, title, http_code),
                                  tags=(tag,))

    def _open_results(self) -> None:
        path = filedialog.askopenfilename(
            title="결과 파일 선택", initialdir="output",
            filetypes=[("JSON", "*.json"), ("CSV", "*.csv"), ("모든 파일", "*.*")]
        )
        if path:
            os.startfile(path)

    def _open_output_folder(self) -> None:
        out = Path(self._output_dir_var.get() if hasattr(self, "_output_dir_var") else "output")
        out.mkdir(exist_ok=True)
        os.startfile(str(out))

    # ─── 우회 엔진 탭 (11~24번) ────────────────────────────────

    def _build_bypass_tab(self, parent) -> None:
        canvas = tk.Canvas(parent, bg=C_BG, highlightthickness=0)
        sb = ttk.Scrollbar(parent, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        frame = tk.Frame(canvas, bg=C_BG)
        canvas.create_window((0, 0), window=frame, anchor="nw")
        frame.bind("<Configure>", lambda e: canvas.configure(
            scrollregion=canvas.bbox("all")))

        # ── 섹션 헬퍼 ──
        def section(title, color=C_BLUE):
            f = tk.LabelFrame(frame, text=f" {title} ",
                              bg=C_PANEL, fg=color,
                              font=("Segoe UI", 10, "bold"), bd=1, relief="solid")
            f.pack(fill="x", padx=12, pady=(8, 0))
            return f

        def toggle_row(parent, key, label, default, desc=""):
            var = tk.BooleanVar(value=default)
            self._bypass_vars[key] = var
            r = tk.Frame(parent, bg=C_PANEL)
            r.pack(fill="x", padx=10, pady=2)
            cb = tk.Checkbutton(r, text=label, variable=var,
                                bg=C_PANEL, fg=C_TEXT, selectcolor=C_ACCENT,
                                activebackground=C_PANEL, activeforeground=C_TEXT,
                                font=("Segoe UI", 10, "bold"))
            cb.pack(side="left")
            if desc:
                tk.Label(r, text=desc, bg=C_PANEL, fg=C_SUBTEXT,
                         font=("Segoe UI", 8)).pack(side="left", padx=6)
            return var

        self._bypass_vars = {}

        # ── 브라우저 행동 시뮬레이션 ──
        s1 = section("브라우저 행동 시뮬레이션 (11~13번)", C_GREEN)
        toggle_row(s1, "human_mouse",   "인간형 마우스 이동 (Bezier 곡선)", True,
                   "DataDome·PX 탐지 우회")
        toggle_row(s1, "human_scroll",  "자연스러운 스크롤 시뮬레이션", True,
                   "관성 스크롤 모방")
        toggle_row(s1, "human_typing",  "인간형 타이핑 (오타+수정)", True,
                   "WPM 60, 오타율 4%")
        toggle_row(s1, "profile_persist","브라우저 프로파일 영속화", True,
                   "쿠키·localStorage 재사용")
        toggle_row(s1, "session_warmup", "세션 워밍업", True,
                   "홈→카테고리→목표 순서로 방문")

        # 워밍업 설정
        wu_row = tk.Frame(s1, bg=C_PANEL)
        wu_row.pack(fill="x", padx=10, pady=(0, 6))
        tk.Label(wu_row, text="워밍업 탐색 페이지 수:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left")
        self._warmup_pages_var = tk.IntVar(value=3)
        tk.Spinbox(wu_row, from_=1, to=10, textvariable=self._warmup_pages_var,
                   width=4, bg=C_ACCENT, fg=C_TEXT,
                   buttonbackground=C_ACCENT).pack(side="left", padx=6)

        # ── 네트워크 우회 ──
        s2 = section("네트워크 수준 우회 (14~16번)", C_YELLOW)
        toggle_row(s2, "use_tor", "Tor 네트워크 + 자동 회로 갱신", False,
                   "차단 시 새 Exit Node IP 발급")
        toggle_row(s2, "use_doh", "DNS over HTTPS (Cloudflare)", True,
                   "ISP DNS 차단 우회")
        toggle_row(s2, "socks5_validate", "프록시 자동 품질 검증", True,
                   "익명성·속도·블랙리스트 확인")

        # Tor 설정
        tor_row = tk.Frame(s2, bg=C_PANEL)
        tor_row.pack(fill="x", padx=10, pady=(0, 4))
        tk.Label(tor_row, text="Tor Control 암호:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left")
        self._tor_pass_var = tk.StringVar()
        tk.Entry(tor_row, textvariable=self._tor_pass_var, width=20,
                 bg=C_ACCENT, fg=C_TEXT, show="*",
                 insertbackground=C_TEXT).pack(side="left", padx=6)
        tk.Button(tor_row, text="Tor 회로 갱신",
                  command=self._renew_tor_circuit,
                  bg=C_ACCENT, fg=C_TEXT, relief="flat",
                  padx=8, pady=2, font=("Segoe UI", 9)).pack(side="left")
        self._tor_ip_lbl = tk.Label(tor_row, text="IP: —",
                                     bg=C_PANEL, fg=C_SUBTEXT,
                                     font=("Segoe UI", 9))
        self._tor_ip_lbl.pack(side="left", padx=8)

        # ── 상용 봇 방어 우회 ──
        s3 = section("상용 봇 방어 특화 우회 (17~20번)", C_RED)
        toggle_row(s3, "akamai",    "Akamai Bot Manager 우회", True,
                   "_abck·bm_sz 쿠키 자동 획득")
        toggle_row(s3, "datadome",  "DataDome 우회", True,
                   "dd 쿠키 자동 획득")
        toggle_row(s3, "perimeterx","PerimeterX / HUMAN 우회", True,
                   "_px3 쿠키 + 슬라이더 CAPTCHA")
        toggle_row(s3, "turnstile", "Cloudflare Turnstile 해결", True,
                   "2Captcha / CapSolver / Playwright")

        # Turnstile 설정
        ts_row = tk.Frame(s3, bg=C_PANEL)
        ts_row.pack(fill="x", padx=10, pady=(0, 6))
        tk.Label(ts_row, text="Turnstile 제공자:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left")
        self._turnstile_provider_var = tk.StringVar(value="playwright")
        for p in ("2captcha", "capsolver", "playwright"):
            tk.Radiobutton(ts_row, text=p, variable=self._turnstile_provider_var,
                           value=p, bg=C_PANEL, fg=C_TEXT, selectcolor=C_ACCENT,
                           activebackground=C_PANEL,
                           font=("Segoe UI", 9)).pack(side="left", padx=4)

        # ── 지문 완전 위장 ──
        s4 = section("지문 완전 위장 (21~22번)", C_BLUE)
        toggle_row(s4, "audio_fingerprint", "AudioContext 지문 노이즈", True,
                   "주파수 응답 미세 변조")
        toggle_row(s4, "font_fingerprint",  "Font 목록 위장 (Windows 폰트)", True,
                   "실제 설치 폰트처럼 위장")
        toggle_row(s4, "battery_spoof",     "Battery/Hardware 위장", True,
                   "배터리·CPU·메모리·네트워크")
        toggle_row(s4, "math_noise",        "Math 지문 노이즈", True,
                   "sin/cos/tan 미세 변동")
        toggle_row(s4, "hpack_fingerprint", "HTTP/2 HPACK 지문 위장", True,
                   "Chrome과 동일한 SETTINGS")

        # ── CAPTCHA 고도화 ──
        s5 = section("CAPTCHA 고도화 (23번)", C_GREEN)
        toggle_row(s5, "audio_captcha", "오디오 CAPTCHA 자동 해결", True,
                   "Whisper STT → 텍스트 변환")
        audio_row = tk.Frame(s5, bg=C_PANEL)
        audio_row.pack(fill="x", padx=10, pady=(0, 6))
        tk.Label(audio_row, text="STT 엔진:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left")
        self._stt_engine_var = tk.StringVar(value="whisper")
        for e in ("whisper", "google", "2captcha"):
            tk.Radiobutton(audio_row, text=e, variable=self._stt_engine_var,
                           value=e, bg=C_PANEL, fg=C_TEXT, selectcolor=C_ACCENT,
                           activebackground=C_PANEL,
                           font=("Segoe UI", 9)).pack(side="left", padx=4)

        # ── Honeypot 감지 ──
        s6 = section("Honeypot 자동 감지 (24번)", C_YELLOW)
        toggle_row(s6, "honeypot_detect", "Honeypot 함정 자동 감지·회피", True,
                   "숨김 필드·함정 링크·타이밍 트랩")
        toggle_row(s6, "honeypot_filter_links", "크롤링 중 함정 링크 필터링", True,
                   "/admin·/trap 등 자동 제외")

        tk.Label(frame, text="", bg=C_BG).pack(pady=10)

    def _renew_tor_circuit(self) -> None:
        def worker():
            try:
                from tor_manager import TorManager
                tor = TorManager(control_password=self._tor_pass_var.get())
                if not tor.is_running():
                    self._log("Tor가 실행 중이 아닙니다.", "fail")
                    return
                tor.connect()
                tor.new_circuit(force=True)
                ip = tor.current_ip()
                self.root.after(0, self._tor_ip_lbl.config,
                                {"text": f"IP: {ip or '확인 불가'}"})
                self._log(f"Tor 회로 갱신 완료 — 새 IP: {ip}", "ok")
            except Exception as e:
                self._log(f"Tor 회로 갱신 실패: {e}", "fail")
        threading.Thread(target=worker, daemon=True).start()

    # ─── 도구 탭 ────────────────────────────────────────────

    def _build_tools_tab(self, parent) -> None:
        # 프록시 검증 도구
        pv_pnl = tk.LabelFrame(parent, text=" 프록시 자동 품질 검증 (15번) ",
                                bg=C_PANEL, fg=C_SUBTEXT,
                                font=("Segoe UI", 10), bd=1, relief="solid")
        pv_pnl.pack(fill="x", padx=10, pady=10)

        tk.Label(pv_pnl, text="검증할 프록시 목록 (프록시 탭에서 자동 로드):",
                 bg=C_PANEL, fg=C_TEXT, font=("Segoe UI", 9)).pack(anchor="w", padx=8, pady=4)

        ctrl = tk.Frame(pv_pnl, bg=C_PANEL)
        ctrl.pack(fill="x", padx=8, pady=(0, 8))
        tk.Button(ctrl, text="▶  프록시 검증 시작",
                  command=self._run_proxy_validation,
                  bg=C_GREEN, fg="white", relief="flat",
                  font=("Segoe UI", 10, "bold"), padx=12, pady=5).pack(side="left")
        self._proxy_val_lbl = tk.Label(ctrl, text="",
                                        bg=C_PANEL, fg=C_SUBTEXT,
                                        font=("Segoe UI", 9))
        self._proxy_val_lbl.pack(side="left", padx=10)

        # 검증 결과 테이블
        cols = ("proxy", "alive", "latency", "anonymity", "country", "score")
        self._pv_tree = ttk.Treeview(pv_pnl, columns=cols, show="headings", height=8)
        hdrs = {"proxy":("프록시",260), "alive":("생존",55),
                "latency":("지연ms",70), "anonymity":("익명성",85),
                "country":("국가",60), "score":("점수",55)}
        for col,(lbl,w) in hdrs.items():
            self._pv_tree.heading(col, text=lbl)
            self._pv_tree.column(col, width=w)
        self._pv_tree.pack(fill="x", padx=8, pady=(0,8))
        self._pv_tree.tag_configure("elite", foreground=C_GREEN)
        self._pv_tree.tag_configure("anon",  foreground=C_YELLOW)
        self._pv_tree.tag_configure("dead",  foreground=C_RED)

        # DoH 테스트 도구
        doh_pnl = tk.LabelFrame(parent, text=" DNS over HTTPS 테스트 (16번) ",
                                  bg=C_PANEL, fg=C_SUBTEXT,
                                  font=("Segoe UI", 10), bd=1, relief="solid")
        doh_pnl.pack(fill="x", padx=10, pady=(0, 10))

        doh_row = tk.Frame(doh_pnl, bg=C_PANEL)
        doh_row.pack(fill="x", padx=8, pady=8)
        tk.Label(doh_row, text="도메인:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left")
        self._doh_domain_var = tk.StringVar(value="example.com")
        tk.Entry(doh_row, textvariable=self._doh_domain_var,
                 width=25, bg=C_ACCENT, fg=C_TEXT,
                 insertbackground=C_TEXT).pack(side="left", padx=6)
        tk.Button(doh_row, text="DoH 조회",
                  command=self._run_doh_lookup,
                  bg=C_BLUE, fg="white", relief="flat",
                  padx=8, pady=2, font=("Segoe UI", 9)).pack(side="left")
        self._doh_result_lbl = tk.Label(doh_row, text="",
                                         bg=C_PANEL, fg=C_GREEN,
                                         font=("Segoe UI", 9, "bold"))
        self._doh_result_lbl.pack(side="left", padx=10)

        # Honeypot 스캔 도구
        hp_pnl = tk.LabelFrame(parent, text=" Honeypot 스캔 (24번) ",
                                 bg=C_PANEL, fg=C_SUBTEXT,
                                 font=("Segoe UI", 10), bd=1, relief="solid")
        hp_pnl.pack(fill="x", padx=10, pady=(0, 10))

        hp_row = tk.Frame(hp_pnl, bg=C_PANEL)
        hp_row.pack(fill="x", padx=8, pady=8)
        tk.Label(hp_row, text="URL:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left")
        self._hp_url_var = tk.StringVar()
        tk.Entry(hp_row, textvariable=self._hp_url_var,
                 width=40, bg=C_ACCENT, fg=C_TEXT,
                 insertbackground=C_TEXT).pack(side="left", padx=6)
        tk.Button(hp_row, text="스캔",
                  command=self._run_honeypot_scan,
                  bg=C_YELLOW, fg="black", relief="flat",
                  padx=8, pady=2, font=("Segoe UI", 9)).pack(side="left")
        self._hp_result_lbl = tk.Label(hp_pnl, text="",
                                        bg=C_PANEL, fg=C_TEXT,
                                        font=("Segoe UI", 9))
        self._hp_result_lbl.pack(anchor="w", padx=8, pady=(0, 8))

    def _run_proxy_validation(self) -> None:
        proxies = self._get_proxies()
        if not proxies:
            messagebox.showwarning("경고", "프록시 탭에 프록시를 입력하세요.")
            return
        self._proxy_val_lbl.config(text="검증 중...")
        for row in self._pv_tree.get_children():
            self._pv_tree.delete(row)

        def worker():
            from proxy_validator import ProxyValidator
            validator = ProxyValidator(workers=min(20, len(proxies)))
            results = validator.validate_all(proxies)
            for r in results:
                tag = "elite" if r.anonymity.value == "elite" \
                      else "anon" if r.alive else "dead"
                self.root.after(0, self._pv_tree.insert, "", "end",
                                values=(r.url[:35], "✓" if r.alive else "✗",
                                        f"{r.latency_ms:.0f}",
                                        r.anonymity.value, r.country, r.score),
                                tags=(tag,))
            usable = sum(1 for r in results if r.is_usable())
            self.root.after(0, self._proxy_val_lbl.config,
                            {"text": f"완료: {len(results)}개 중 {usable}개 사용 가능"})
        threading.Thread(target=worker, daemon=True).start()

    def _run_doh_lookup(self) -> None:
        domain = self._doh_domain_var.get().strip()
        if not domain:
            return
        def worker():
            from doh_resolver import DoHResolver
            resolver = DoHResolver()
            ip = resolver.resolve(domain)
            self.root.after(0, self._doh_result_lbl.config,
                            {"text": f"→ {ip or '조회 실패'}"})
        threading.Thread(target=worker, daemon=True).start()

    def _run_honeypot_scan(self) -> None:
        url = self._hp_url_var.get().strip()
        if not url:
            return
        def worker():
            try:
                import requests
                from honeypot_detector import HoneypotDetector
                resp = requests.get(url, timeout=15)
                detector = HoneypotDetector()
                report = detector.analyze(resp.text, url)
                icon = "✅ 안전" if report.is_safe else "⚠️ 위험"
                text = f"{icon} | {report.summary()}"
                self.root.after(0, self._hp_result_lbl.config, {"text": text})
            except Exception as e:
                self.root.after(0, self._hp_result_lbl.config,
                                {"text": f"오류: {e}"})
        threading.Thread(target=worker, daemon=True).start()

    # ─── 분산 크롤링 탭 (4번) ───────────────────────────────

    def _build_dist_tab(self, parent) -> None:
        # 상단: 워커 상태 카드
        top = tk.LabelFrame(parent, text=" Celery 워커 상태 ",
                             bg=C_PANEL, fg=C_SUBTEXT,
                             font=("Segoe UI", 10), bd=1, relief="solid")
        top.pack(fill="x", padx=10, pady=10)

        card_row = tk.Frame(top, bg=C_PANEL)
        card_row.pack(fill="x", padx=10, pady=8)

        self._dist_stat_labels = {}
        for i, (key, label, color) in enumerate([
            ("worker_count",  "활성 워커",   C_GREEN),
            ("active_tasks",  "처리 중 태스크", C_YELLOW),
            ("available",     "연결 상태",    C_BLUE),
        ]):
            card = tk.Frame(card_row, bg=C_ACCENT, width=140, height=65)
            card.grid(row=0, column=i, padx=6, sticky="nsew")
            card.pack_propagate(False)
            card_row.grid_columnconfigure(i, weight=1)
            tk.Label(card, text=label, bg=C_ACCENT, fg=C_SUBTEXT,
                     font=("Segoe UI", 8)).pack(pady=(6, 0))
            lbl = tk.Label(card, text="—", bg=C_ACCENT, fg=color,
                           font=("Segoe UI", 16, "bold"))
            lbl.pack()
            self._dist_stat_labels[key] = lbl

        btn_row = tk.Frame(top, bg=C_PANEL)
        btn_row.pack(fill="x", padx=10, pady=(0, 8))
        tk.Button(btn_row, text="워커 상태 새로고침",
                  command=self._refresh_worker_status,
                  bg=C_BLUE, fg="white", relief="flat",
                  padx=10, pady=4, font=("Segoe UI", 9)).pack(side="left")

        # Redis URL 입력
        redis_row = tk.Frame(top, bg=C_PANEL)
        redis_row.pack(fill="x", padx=10, pady=(0, 8))
        tk.Label(redis_row, text="Redis URL:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left")
        self._redis_url_var = tk.StringVar(value="redis://localhost:6379/0")
        tk.Entry(redis_row, textvariable=self._redis_url_var,
                 width=40, bg=C_ACCENT, fg=C_TEXT,
                 insertbackground=C_TEXT).pack(side="left", padx=6)

        # 중간: URL 발행
        mid = tk.LabelFrame(parent, text=" 분산 큐에 URL 발행 ",
                             bg=C_PANEL, fg=C_SUBTEXT,
                             font=("Segoe UI", 10), bd=1, relief="solid")
        mid.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        tk.Label(mid, text="발행할 URL (한 줄에 하나):",
                 bg=C_PANEL, fg=C_SUBTEXT, font=("Segoe UI", 9)).pack(anchor="w", padx=8, pady=(6, 2))

        self._dist_url_text = scrolledtext.ScrolledText(
            mid, bg=C_ACCENT, fg=C_TEXT, insertbackground=C_TEXT,
            font=("Consolas", 9), relief="flat", height=8,
        )
        self._dist_url_text.pack(fill="both", expand=True, padx=8, pady=(0, 6))

        ctrl = tk.Frame(mid, bg=C_PANEL)
        ctrl.pack(fill="x", padx=8, pady=(0, 8))

        tk.Button(ctrl, text="▶  큐에 발행 (Celery)",
                  command=self._submit_to_celery,
                  bg=C_GREEN, fg="white", relief="flat",
                  font=("Segoe UI", 10, "bold"), padx=14, pady=6).pack(side="left", padx=(0, 6))

        tk.Button(ctrl, text="로컬 실행 (Redis 없이)",
                  command=self._submit_local,
                  bg=C_ACCENT, fg=C_TEXT, relief="flat",
                  font=("Segoe UI", 10), padx=12, pady=6).pack(side="left")

        # 워커 실행 명령어 안내
        info = tk.LabelFrame(parent, text=" 워커 실행 명령어 ",
                              bg=C_PANEL, fg=C_SUBTEXT,
                              font=("Segoe UI", 10), bd=1, relief="solid")
        info.pack(fill="x", padx=10, pady=(0, 10))

        cmds = [
            "# Redis 실행 (Docker)",
            "docker run -d -p 6379:6379 redis:alpine",
            "",
            "# Celery 워커 실행 (concurrency=4 = 4개 병렬)",
            "celery -A distributed_crawler worker --loglevel=info --concurrency=4",
            "",
            "# 워커 모니터링 (Flower UI)",
            "pip install flower && celery -A distributed_crawler flower",
        ]
        cmd_text = scrolledtext.ScrolledText(
            info, bg="#0d1117", fg="#58a6ff",
            font=("Consolas", 9), relief="flat", height=8, state="normal",
        )
        cmd_text.insert("end", "\n".join(cmds))
        cmd_text.config(state="disabled")
        cmd_text.pack(fill="x", padx=6, pady=6)

    def _refresh_worker_status(self) -> None:
        try:
            import os
            os.environ["REDIS_URL"] = self._redis_url_var.get()
            from distributed_crawler import worker_status
            status = worker_status()
            self._dist_stat_labels["worker_count"].config(
                text=str(status.get("worker_count", 0)))
            self._dist_stat_labels["active_tasks"].config(
                text=str(status.get("active_tasks", 0)))
            avail = "연결됨" if status.get("available") else "미연결"
            color = C_GREEN if status.get("available") else C_RED
            self._dist_stat_labels["available"].config(text=avail, fg=color)
        except Exception as e:
            self._dist_stat_labels["available"].config(text="오류", fg=C_RED)
            self._log(f"워커 상태 조회 실패: {e}", "fail")

    def _submit_to_celery(self) -> None:
        urls = self._get_dist_urls()
        if not urls:
            messagebox.showwarning("경고", "URL을 입력하세요.")
            return
        try:
            import os
            os.environ["REDIS_URL"] = self._redis_url_var.get()
            from distributed_crawler import submit_urls
            tasks = submit_urls(urls, proxy_list=self._get_proxies() or None)
            self._log(f"Celery 큐에 {len(tasks)}개 발행 완료", "ok")
        except Exception as e:
            self._log(f"발행 실패: {e}", "fail")

    def _submit_local(self) -> None:
        urls = self._get_dist_urls()
        if not urls:
            messagebox.showwarning("경고", "URL을 입력하세요.")
            return
        def worker():
            from distributed_crawler import crawl_local
            from data_pipeline import pipeline
            self._log(f"로컬 분산 실행 시작 — {len(urls)}개", "info")
            results = crawl_local(urls, proxy_list=self._get_proxies() or None)
            pipeline.save_many(results)
            ok = sum(1 for r in results if r.get("status") == "ok")
            self._log(f"완료 — 성공 {ok}/{len(results)} | DB 저장됨", "ok")
            self.root.after(0, self._refresh_db_stats)
        threading.Thread(target=worker, daemon=True).start()

    def _get_dist_urls(self) -> list[str]:
        raw = self._dist_url_text.get("1.0", "end").strip()
        return [l.strip() for l in raw.splitlines()
                if l.strip().startswith("http")]

    # ─── 데이터베이스 탭 (7번) ──────────────────────────────

    def _build_db_tab(self, parent) -> None:
        # 상단: 통계 + 백엔드 선택
        top = tk.LabelFrame(parent, text=" 데이터 파이프라인 ",
                             bg=C_PANEL, fg=C_SUBTEXT,
                             font=("Segoe UI", 10), bd=1, relief="solid")
        top.pack(fill="x", padx=10, pady=10)

        stat_row = tk.Frame(top, bg=C_PANEL)
        stat_row.pack(fill="x", padx=10, pady=8)

        for i, (key, label, color) in enumerate([
            ("total",   "저장된 레코드",  C_GREEN),
            ("backend", "백엔드",        C_BLUE),
        ]):
            card = tk.Frame(stat_row, bg=C_ACCENT, width=160, height=65)
            card.grid(row=0, column=i, padx=6, sticky="nsew")
            card.pack_propagate(False)
            stat_row.grid_columnconfigure(i, weight=1)
            tk.Label(card, text=label, bg=C_ACCENT, fg=C_SUBTEXT,
                     font=("Segoe UI", 8)).pack(pady=(6, 0))
            lbl = tk.Label(card, text="—", bg=C_ACCENT, fg=color,
                           font=("Segoe UI", 15, "bold"))
            lbl.pack()
            setattr(self, f"_db_lbl_{key}", lbl)

        # 백엔드 설정 행
        be_row = tk.Frame(top, bg=C_PANEL)
        be_row.pack(fill="x", padx=10, pady=(0, 8))

        tk.Label(be_row, text="백엔드:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left")
        self._backend_var = tk.StringVar(value="sqlite")
        for be in ("sqlite", "postgresql", "mongodb"):
            tk.Radiobutton(be_row, text=be, variable=self._backend_var, value=be,
                           bg=C_PANEL, fg=C_TEXT, selectcolor=C_ACCENT,
                           activebackground=C_PANEL,
                           font=("Segoe UI", 9)).pack(side="left", padx=4)

        tk.Label(be_row, text="  연결 URL:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left", padx=(10, 0))
        self._db_url_var = tk.StringVar(value="")
        tk.Entry(be_row, textvariable=self._db_url_var,
                 width=32, bg=C_ACCENT, fg=C_TEXT,
                 insertbackground=C_TEXT).pack(side="left", padx=6)

        tk.Button(be_row, text="연결", command=self._connect_db,
                  bg=C_BLUE, fg="white", relief="flat",
                  padx=8, pady=2, font=("Segoe UI", 9)).pack(side="left")

        # 쿼리 영역
        query_pnl = tk.LabelFrame(parent, text=" 데이터 조회 ",
                                   bg=C_PANEL, fg=C_SUBTEXT,
                                   font=("Segoe UI", 10), bd=1, relief="solid")
        query_pnl.pack(fill="x", padx=10, pady=(0, 6))

        qrow = tk.Frame(query_pnl, bg=C_PANEL)
        qrow.pack(fill="x", padx=8, pady=6)

        tk.Label(qrow, text="상태 필터:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left")
        self._q_status_var = tk.StringVar(value="")
        status_cb = ttk.Combobox(qrow, textvariable=self._q_status_var,
                                  values=["", "ok", "failed", "blocked"], width=8)
        status_cb.pack(side="left", padx=4)

        tk.Label(qrow, text="도메인:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left", padx=(10, 0))
        self._q_domain_var = tk.StringVar()
        tk.Entry(qrow, textvariable=self._q_domain_var,
                 width=20, bg=C_ACCENT, fg=C_TEXT,
                 insertbackground=C_TEXT).pack(side="left", padx=4)

        tk.Label(qrow, text="최대:", bg=C_PANEL, fg=C_TEXT,
                 font=("Segoe UI", 9)).pack(side="left", padx=(10, 0))
        self._q_limit_var = tk.IntVar(value=100)
        tk.Spinbox(qrow, from_=10, to=10000, textvariable=self._q_limit_var,
                   width=6, bg=C_ACCENT, fg=C_TEXT,
                   buttonbackground=C_ACCENT).pack(side="left", padx=4)

        tk.Button(qrow, text="조회", command=self._query_db,
                  bg=C_BLUE, fg="white", relief="flat",
                  padx=10, pady=2, font=("Segoe UI", 9)).pack(side="left", padx=(10, 0))

        # 결과 테이블
        cols = ("id", "url", "status", "title", "http_code", "crawled_at")
        self._db_tree = ttk.Treeview(parent, columns=cols, show="headings", height=14)
        headers = {"id": ("ID", 45), "url": ("URL", 340),
                   "status": ("상태", 70), "title": ("제목", 250),
                   "http_code": ("HTTP", 55), "crawled_at": ("수집 시간", 145)}
        for col, (label, w) in headers.items():
            self._db_tree.heading(col, text=label)
            self._db_tree.column(col, width=w)

        sb = ttk.Scrollbar(parent, orient="vertical", command=self._db_tree.yview)
        self._db_tree.configure(yscrollcommand=sb.set)
        self._db_tree.pack(fill="both", expand=True,
                            padx=(10, 0), pady=(0, 4), side="left")
        sb.pack(side="right", fill="y", pady=(0, 4), padx=(0, 10))

        self._db_tree.tag_configure("ok",     foreground=C_GREEN)
        self._db_tree.tag_configure("failed", foreground=C_RED)
        self._db_tree.tag_configure("blocked",foreground=C_YELLOW)

        # 하단 버튼
        btn_row = tk.Frame(parent, bg=C_BG)
        btn_row.pack(fill="x", padx=10, pady=(0, 8))
        tk.Button(btn_row, text="JSON 내보내기",
                  command=lambda: self._export_db("json"),
                  bg=C_ACCENT, fg=C_TEXT, relief="flat",
                  padx=10, pady=4, font=("Segoe UI", 9)).pack(side="left", padx=(0, 6))
        tk.Button(btn_row, text="CSV 내보내기",
                  command=lambda: self._export_db("csv"),
                  bg=C_ACCENT, fg=C_TEXT, relief="flat",
                  padx=10, pady=4, font=("Segoe UI", 9)).pack(side="left")

        self._db_count_lbl = tk.Label(btn_row, text="",
                                       bg=C_BG, fg=C_SUBTEXT,
                                       font=("Segoe UI", 9))
        self._db_count_lbl.pack(side="right")

        self._refresh_db_stats()

    def _connect_db(self) -> None:
        import os
        be = self._backend_var.get()
        url = self._db_url_var.get().strip()
        os.environ["PIPELINE_BACKEND"] = be
        if url:
            if be == "postgresql":
                os.environ["DB_URL"] = url
            elif be == "mongodb":
                os.environ["MONGO_URL"] = url
        # 파이프라인 재초기화
        import importlib, data_pipeline as dp
        dp.BACKEND_TYPE = be
        dp.pipeline = dp.DataPipeline()
        self._refresh_db_stats()
        self._log(f"DB 백엔드 전환: {be}", "info")

    def _refresh_db_stats(self) -> None:
        try:
            from data_pipeline import pipeline
            count = pipeline.count()
            self._db_lbl_total.config(text=str(count))
            self._db_lbl_backend.config(
                text=type(pipeline._backends[0]).__name__.replace("Backend", ""))
            self._db_count_lbl.config(text=f"전체 {count}건")
        except Exception as e:
            self._db_lbl_total.config(text="오류")
            self._log(f"DB 통계 조회 실패: {e}", "fail")

    def _query_db(self) -> None:
        try:
            from data_pipeline import pipeline
            filters = {}
            if self._q_status_var.get():
                filters["status"] = self._q_status_var.get()
            if self._q_domain_var.get():
                filters["domain"] = self._q_domain_var.get()

            records = pipeline.query(filters=filters or None,
                                     limit=self._q_limit_var.get())
            # 테이블 초기화
            for row in self._db_tree.get_children():
                self._db_tree.delete(row)

            for r in records:
                tag = r.get("status", "")
                self._db_tree.insert("", "end", tags=(tag,), values=(
                    r.get("id", ""),
                    r.get("url", "")[:80],
                    r.get("status", ""),
                    str(r.get("title", ""))[:50],
                    r.get("http_code", ""),
                    str(r.get("crawled_at", ""))[:19],
                ))
            self._db_count_lbl.config(text=f"{len(records)}건 조회됨")
        except Exception as e:
            self._log(f"조회 실패: {e}", "fail")

    def _export_db(self, fmt: str) -> None:
        try:
            from data_pipeline import pipeline
            path = pipeline.export(fmt)
            messagebox.showinfo("내보내기 완료", f"저장됨:\n{path}")
            import os
            os.startfile(str(path.parent))
        except Exception as e:
            messagebox.showerror("오류", str(e))

    # ─── 실행 ────────────────────────────────────────────

    def run(self) -> None:
        self.root.mainloop()


# ─── 진입점 ──────────────────────────────────────────────

def main():
    app = ScraperApp()
    app.run()


if __name__ == "__main__":
    main()
