import sys
import os
import subprocess
import tkinter as tk
from tkinter import ttk, messagebox

import ttkbootstrap as tb
from ttkbootstrap.constants import *

# Shared font config (must be imported before other tools)
import shared_config           # noqa: F401
from shared_config import FONT  # noqa: E402

# Embedded tools (use FigureCanvasTkAgg — compatible with notebook tabs)
from eis_tool import ImpedanceAnalyzerApp
from it_interval_average_tool import IntervalAverageApp
from it_decay_tool import ITDecayApp
from it_interference_tool import InterferenceAnnotationApp

# ── Theme ──────────────────────────────────────────────────────────────────
# cosmo: clean academic blue accent. Also good: flatly, litera, lumen
THEME = "cosmo"
COLS = tb.Style(THEME).colors


class ToolFrameAdapter(tb.Frame):
    # 工具调用root.title()/geometry()等 — 我们空操作
    # 这样可以嵌入Notebook标签页

    def title(self, *args, **kwargs):
        pass

    def geometry(self, *args, **kwargs):
        pass

    def iconbitmap(self, *args, **kwargs):
        pass

    def minsize(self, *args, **kwargs):
        pass

    def maxsize(self, *args, **kwargs):
        pass

    def protocol(self, *args, **kwargs):
        pass

    def resizable(self, *args, **kwargs):
        pass


class ElectrochemToolkit:
    # 主窗口 — 每个工具一个标签页，可滚动嵌入

    def __init__(self):
        self.root = tb.Window(themename=THEME)
        self.root.title("电化学工具箱")
        self.root.geometry("1200x850")
        self.root.minsize(1000, 700)
        self.root.position_center()

        try:
            self.root.iconbitmap(default='')
        except Exception:
            pass

        self._tool_instances = {}  # tab_label → app instance

        self._build_header()
        self._build_body()
        self._build_statusbar()
        self._build_menubar()

    def _build_header(self):
        header = tb.Frame(self.root, padding=(16, 12, 16, 8))
        header.pack(fill=tk.X)

        tb.Label(
            header, text="电化学工具箱",
            font=("Microsoft YaHei", 18, "bold"),
            bootstyle="primary",
        ).pack(side=tk.LEFT)

        tb.Label(
            header, text="v1.0  |  CV · EIS · IT",
            font=("Microsoft YaHei", 9),
            bootstyle="secondary",
        ).pack(side=tk.LEFT, padx=(12, 0), pady=(4, 0))

        # Global font size control
        font_ctrl = tb.Frame(header)
        font_ctrl.pack(side=tk.RIGHT)

        tb.Label(font_ctrl, text="字体:", font=("Microsoft YaHei", 9),
                 bootstyle="secondary").pack(side=tk.LEFT, padx=(0, 4))

        self._font_size_var = tk.IntVar(value=FONT['axis_label'])
        self._font_scale = tb.Scale(
            font_ctrl, from_=8, to=24,
            variable=self._font_size_var,
            command=self._on_global_font_change,
            bootstyle="primary",
        )
        self._font_scale.pack(side=tk.LEFT, padx=(0, 6))
        self._font_size_label = tb.Label(
            font_ctrl, text=str(FONT['axis_label']),
            font=("Microsoft YaHei", 10, "bold"),
            bootstyle="primary",
        )
        self._font_size_label.pack(side=tk.LEFT)

        tb.Separator(self.root, bootstyle="secondary").pack(fill=tk.X)

    def _build_body(self):
        body = tb.Frame(self.root, padding=(12, 8, 12, 8))
        body.pack(fill=tk.BOTH, expand=True)

        self.notebook = tb.Notebook(body, bootstyle="primary")
        self.notebook.pack(fill=tk.BOTH, expand=True)

        # 嵌入式工具 — 使用FigureCanvasTkAgg
        tabs = [
            ("EIS", ImpedanceAnalyzerApp),
            ("IT", IntervalAverageApp),
            ("IT Decay", ITDecayApp),
            ("Interference", InterferenceAnnotationApp),
        ]

        for label, AppClass in tabs:
            tab_frame = tb.Frame(self.notebook)
            self.notebook.add(tab_frame, text=f"  {label}  ")

            # Scrollable wrapper
            canvas = tk.Canvas(tab_frame, highlightthickness=0)
            scroll = ttk.Scrollbar(tab_frame, orient=tk.VERTICAL, command=canvas.yview)
            inner = tb.Frame(canvas)

            canvas.configure(yscrollcommand=scroll.set)
            win_id = canvas.create_window((0, 0), window=inner, anchor=tk.NW)

            inner.bind("<Configure>",
                lambda e, c=canvas: c.configure(scrollregion=c.bbox("all")))
            canvas.bind("<Configure>",
                lambda e, c=canvas, w=win_id: c.itemconfig(w, width=e.width) if e.width > 0 else None)
            canvas.bind("<MouseWheel>",
                lambda e, c=canvas: c.yview_scroll(int(-e.delta / 60), "units"))

            canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            scroll.pack(side=tk.RIGHT, fill=tk.Y)

            adapter = ToolFrameAdapter(inner)
            adapter.pack(fill=tk.BOTH, expand=True)

            try:
                app = AppClass(adapter)
                self._tool_instances[label] = app
            except Exception as e:
                tb.Label(
                    adapter,
                    text=f"Failed to load tool:\n{e}",
                    bootstyle="danger",
                    font=("Microsoft YaHei", 10),
                ).pack(pady=60)

        # 独立工具 — 在独立窗口启动
        standalone_tabs = [
            ("CV Basic", "Cyclic Voltammetry — Basic Plotter",
             "Load CV data files and plot overlaid curves.",
             self._launch_cv_simple),
            ("CV Advanced", "CV Advanced — Peak Detection & Fitting",
             "Peak detection, scan-rate linear fitting, and export.",
             self._launch_cv_advanced),
            ("Glucose", "Glucose Calibration",
             "Amperometric calibration curve with multi-step analysis.",
             self._launch_glucose),
        ]

        for label, title, subtitle, cmd in standalone_tabs:
            tab_frame = tb.Frame(self.notebook)
            self.notebook.add(tab_frame, text=f"  {label}  ")
            self._build_launcher_tab(tab_frame, title, subtitle, cmd)

        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_change)

    def _build_statusbar(self):
        tb.Separator(self.root, bootstyle="secondary").pack(fill=tk.X)

        bar = tb.Frame(self.root, padding=(16, 5))
        bar.pack(fill=tk.X, side=tk.BOTTOM)

        self.status_label = tb.Label(
            bar, text=" Ready",
            font=("Microsoft YaHei", 8),
            bootstyle="secondary",
        )
        self.status_label.pack(side=tk.LEFT)

    # ── Menu bar ──────────────────────────────────────────────────────
    def _build_menubar(self):
        menubar = tk.Menu(self.root, font=("Microsoft YaHei", 9),
                         bg=COLS.bg, fg=COLS.fg,
                         activebackground=COLS.primary,
                         activeforeground=COLS.selectfg)

        tools_menu = tk.Menu(menubar, tearoff=0, font=("Microsoft YaHei", 9),
                            bg=COLS.bg, fg=COLS.fg)
        tools_menu.add_command(label="CV Basic (standalone)",
                              command=self._launch_cv_simple)
        tools_menu.add_command(label="CV Advanced (standalone)",
                              command=self._launch_cv_advanced)
        tools_menu.add_command(label="EIS (standalone)",
                              command=self._launch_eis)
        tools_menu.add_command(label="IT (standalone)",
                              command=self._launch_it)
        tools_menu.add_command(label="IT Decay (standalone)",
                              command=self._launch_it_decay)
        tools_menu.add_command(label="Glucose Calibration (standalone)",
                              command=self._launch_glucose)
        tools_menu.add_command(label="Interference (standalone)",
                              command=self._launch_interference)
        tools_menu.add_separator()
        tools_menu.add_command(label="退出", command=self.root.quit)
        menubar.add_cascade(label="Tools", menu=tools_menu)

        help_menu = tk.Menu(menubar, tearoff=0, font=("Microsoft YaHei", 9),
                           bg=COLS.bg, fg=COLS.fg)
        help_menu.add_command(label="About", command=self._show_about)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.root.config(menu=menubar)

    # ── Launcher tab for standalone-only tools ─────────────────────────
    def _build_launcher_tab(self, parent, title, subtitle, launch_command):
        container = tb.Frame(parent, padding=40)
        container.pack(fill=tk.BOTH, expand=True)

        tb.Label(
            container, text=title,
            font=("Microsoft YaHei", 18, "bold"),
            bootstyle="primary",
        ).pack(pady=(60, 8))

        tb.Label(
            container, text=subtitle,
            font=("Microsoft YaHei", 10),
            bootstyle="secondary",
        ).pack(pady=(0, 24))

        tb.Button(
            container, text="Launch Standalone Window",
            command=launch_command,
            bootstyle="primary",
            padding=(24, 10),
        ).pack()

        tb.Label(
            container,
            text="This module runs in its own window to avoid display conflicts.",
            font=("Microsoft YaHei", 8),
            foreground="gray",
        ).pack(pady=(16, 0))

    # ── Events ─────────────────────────────────────────────────────────
    def _on_tab_change(self, event=None):
        tab_id = self.notebook.select()
        if tab_id:
            name = self.notebook.tab(tab_id, "text").strip()
            self.status_label.config(text=f" {name}  |  Select directory → click analyze")

    # ── Standalone launchers ───────────────────────────────────────────
    def _launch_standalone(self, script_name):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), script_name)
        try:
            subprocess.Popen(
                [sys.executable, path],
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0,
            )
        except Exception as e:
            messagebox.showerror("Error", f"Failed to launch {script_name}:\n{e}")

    def _launch_cv_simple(self):
        self._launch_standalone("cv_data_organizer.py")

    def _launch_cv_advanced(self):
        self._launch_standalone("cv_tool.py")

    def _launch_eis(self):
        self._launch_standalone("eis_tool.py")

    def _launch_it(self):
        self._launch_standalone("it_interval_average_tool.py")

    def _launch_it_decay(self):
        self._launch_standalone("it_decay_tool.py")

    def _launch_glucose(self):
        self._launch_standalone("glucose_calibration_tool.py")

    def _launch_interference(self):
        self._launch_standalone("it_interference_tool.py")

    def _show_about(self):
        messagebox.showinfo(
            "About",
            "Electrochemical Tool Kit\n\n"
            "Integrated analysis tools:\n"
            "  • CV Basic — Cyclic voltammetry plotter\n"
            "  • CV Advanced — Peak detection + scan-rate fitting\n"
            "  • EIS — Nyquist and Bode impedance plots\n"
            "  • IT — Chronoamperometry interval averaging\n"
            "  • IT Decay — Multi-day stability / decay fitting\n"
            "  • Glucose — Amperometric calibration curve\n"
            "  • Interference — IT anti-interference annotation\n\n"
            "Each tool can also be launched independently."
        )

    def _on_global_font_change(self, value=None):
        """Global font size slider — updates FONT dict and rcParams."""
        size = int(float(value)) if value else self._font_size_var.get()
        self._font_size_var.set(size)
        self._font_size_label.config(text=str(size))

        # Update shared FONT dict → all tools read from here
        FONT['axis_label'] = size
        FONT['tick_label'] = max(6, size - 4)
        FONT['title'] = size
        FONT['legend'] = max(5, size - 6)
        FONT['annotation'] = size
        FONT['heading'] = max(10, size - 2)
        FONT['ui_small'] = max(7, size - 7)
        FONT['ui_normal'] = max(8, size - 6)

        # Update matplotlib rcParams for new plots
        import matplotlib
        matplotlib.rcParams.update({
            'font.size': FONT['ui_normal'],
            'axes.titlesize': FONT['title'],
            'axes.labelsize': FONT['axis_label'],
            'xtick.labelsize': FONT['tick_label'],
            'ytick.labelsize': FONT['tick_label'],
            'legend.fontsize': FONT['legend'],
        })

        # Notify all tools to refresh
        for label, tool in self._tool_instances.items():
            if hasattr(tool, 'refresh_fonts'):
                try:
                    tool.refresh_fonts()
                except Exception:
                    pass

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    ElectrochemToolkit().run()
