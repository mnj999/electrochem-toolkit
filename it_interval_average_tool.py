import os
import glob
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib
import numpy as np
from scipy import stats as scipy_stats
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import traceback
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.widgets import SpanSelector

from shared_config import setup_fonts, FONT
from pub_style import (apply_pub_style, style_legend, finalize_figure,
                        save_for_publication, get_cb_cycle)


def _fmt_sci(value):
    # LaTeX科学计数法轴标签
    if value == 0:
        return '0'
    exp = int(np.floor(np.log10(abs(value))))
    mantissa = value / (10 ** exp)
    return f'${mantissa:.2f}\\!\\times\\!10^{{{exp}}}$'


def read_it_data(file_path):
    # IT数据解析 — 同样的编码回退
    encodings = ['utf-8-sig', 'utf-8', 'gbk', 'gb2312', 'gb18030', 'latin-1', 'cp1252']

    for encoding in encodings:
        try:
            with open(file_path, 'r', encoding=encoding) as f:
                lines = f.readlines()

            data_start = -1
            for idx, line in enumerate(lines):
                line_lower = line.lower()
                if 'time' in line_lower and 'current' in line_lower:
                    data_start = idx
                    break
                elif idx > 5 and line.strip():
                    parts = [p.strip() for p in line.replace('\t', ',').split(',')]
                    if len(parts) >= 2:
                        try:
                            float(parts[0])
                            float(parts[1])
                            data_start = idx
                            break
                        except ValueError:
                            continue

            if data_start == -1:
                for idx, line in enumerate(lines):
                    if line.strip() and (line.strip()[0].isdigit() or line.strip()[0] == '-'):
                        data_start = idx
                        break
            if data_start == -1:
                data_start = 0

            time_vals, current_vals = [], []
            for line in lines[data_start:]:
                line = line.strip()
                if not line or line.startswith('#') or line.startswith('//'):
                    continue
                for sep in [',', ';', '\t', ' ']:
                    parts = [p.strip() for p in line.split(sep) if p.strip()]
                    if len(parts) >= 2:
                        try:
                            time_vals.append(float(parts[0]))
                            current_vals.append(float(parts[1]))
                            break
                        except ValueError:
                            continue

            if time_vals:
                return pd.DataFrame({'Time/sec': time_vals, 'Current/A': current_vals})

        except (UnicodeDecodeError, Exception):
            continue

    return None


def calculate_interval_stats(df, t_start, t_end):
    # full stats for selected interval — mean, std, SEM, 95% CI, IQR, CV%
    mask = (df['Time/sec'] >= t_start) & (df['Time/sec'] <= t_end)
    data = df.loc[mask, 'Current/A'].values

    n = len(data)
    if n < 2:
        return None

    mean = float(np.mean(data))
    std = float(np.std(data, ddof=1))
    sem = std / np.sqrt(n)
    ci95 = 1.96 * sem  # 95% confidence interval half-width
    q1 = float(np.percentile(data, 25))
    q3 = float(np.percentile(data, 75))
    iqr = q3 - q1

    return {
        'n_points': n,
        'mean': mean,
        'std': std,
        'sem': sem,
        'ci95_half': ci95,
        'ci95_low': mean - ci95,
        'ci95_high': mean + ci95,
        'min': float(np.min(data)),
        'max': float(np.max(data)),
        'median': float(np.median(data)),
        'q1': q1,
        'q3': q3,
        'iqr': iqr,
        'cv_pct': (std / abs(mean) * 100) if mean != 0 else 0,
        '_raw': data.tolist(),  # for scatter overlay
    }


class IntervalAverageApp:
    def __init__(self, root):
        self.root = root
        self.root.title("IT计时电流分析")
        self.root.geometry("1150x920")
        try:
            self.root.iconbitmap(default='')
        except Exception:
            pass

        self.directory_path = tk.StringVar()
        self.t_start_var = tk.StringVar(value="")
        self.t_end_var = tk.StringVar(value="")
        self.file_data = {}
        self.display_names = {}   # key → user-editable display name
        self.current_results = {}
        self.span_start = None
        self.span_end = None
        self.span_selector = None
        self.span_patch = None
        self._confirmed = False  # True after user clicks "Confirm"

        self.setup_ui()

    # ── UI ──────────────────────────────────────────────────────────────
    def setup_ui(self):
        main = ttk.Frame(self.root, padding="12")
        main.pack(fill=tk.BOTH, expand=True)

        # ── Row 0: Title ──
        ttk.Label(main, text="IT计时电流 — 区间平均分析",
                  font=("Microsoft YaHei", 14, "bold")).grid(
            row=0, column=0, columnspan=5, pady=(0, 8), sticky=tk.W)

        # ── Row 1: Directory ──
        ttk.Label(main, text="目录:").grid(row=1, column=0, sticky=tk.W, padx=(0, 5))
        ttk.Entry(main, textvariable=self.directory_path, width=60).grid(
            row=1, column=1, columnspan=2, sticky=tk.EW, padx=(0, 8))
        ttk.Button(main, text="浏览", command=self.browse_directory).grid(
            row=1, column=3, sticky=tk.W)
        self.file_count_label = ttk.Label(main, text="未加载文件", foreground="gray")
        self.file_count_label.grid(row=1, column=4, sticky=tk.W, padx=(10, 0))

        # ── Row 2: Separator ──
        ttk.Separator(main, orient=tk.HORIZONTAL).grid(
            row=2, column=0, columnspan=5, sticky=tk.EW, pady=10)

        # ── Row 3: Interval controls ──
        ttk.Label(main, text="区间:").grid(row=3, column=0, sticky=tk.W, padx=(0, 5))

        ctrl = ttk.Frame(main)
        ctrl.grid(row=3, column=1, columnspan=4, sticky=tk.W)

        ttk.Label(ctrl, text="起始").pack(side=tk.LEFT)
        ttk.Entry(ctrl, textvariable=self.t_start_var, width=10).pack(
            side=tk.LEFT, padx=(3, 12))
        ttk.Label(ctrl, text="~").pack(side=tk.LEFT)
        ttk.Label(ctrl, text="结束").pack(side=tk.LEFT, padx=(12, 0))
        ttk.Entry(ctrl, textvariable=self.t_end_var, width=10).pack(
            side=tk.LEFT, padx=(3, 12))
        ttk.Label(ctrl, text="s", foreground="gray").pack(side=tk.LEFT)

        self.confirm_btn = ttk.Button(
            ctrl, text="确认分析", command=self.confirm_and_analyze)
        self.confirm_btn.pack(side=tk.LEFT, padx=(16, 6))
        ttk.Button(
            ctrl, text="清除", command=self.clear_selection).pack(side=tk.LEFT, padx=(2, 0))

        # Status indicator
        self.interval_status = ttk.Label(
            ctrl, text="  No interval selected", foreground="gray", font=("Microsoft YaHei", 8))
        self.interval_status.pack(side=tk.LEFT, padx=(12, 0))

        # ── Row 4: Hint ──
        ttk.Label(main,
                  text="Drag on the plot to select an interval, then click 「Confirm & Analyze」",
                  foreground="gray", font=("Microsoft YaHei", 8)).grid(
            row=4, column=1, columnspan=3, sticky=tk.W, pady=(3, 6))

        # ── Row 5: Dual-panel plot (time-series + bar chart) ──
        self.fig, (self.ax_ts, self.ax_bar) = plt.subplots(
            2, 1, figsize=(9, 6.0), dpi=100,
            gridspec_kw={'height_ratios': [1.0, 0.85], 'hspace': 0.35})
        self.canvas = FigureCanvasTkAgg(self.fig, master=main)
        self.canvas.get_tk_widget().grid(
            row=5, column=0, columnspan=5, sticky=tk.NSEW, pady=(0, 8))

        toolbar_frame = ttk.Frame(main)
        toolbar_frame.grid(row=6, column=0, columnspan=5, sticky=tk.EW)
        self.toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame)
        self.toolbar.update()

        # ── Row 7: Separator ──
        ttk.Separator(main, orient=tk.HORIZONTAL).grid(
            row=7, column=0, columnspan=5, sticky=tk.EW, pady=10)

        # ── Row 8: Table header ──
        th = ttk.Frame(main)
        th.grid(row=8, column=0, columnspan=5, sticky=tk.EW)
        ttk.Label(th, text="Per-File Statistics", font=("Microsoft YaHei", 11, "bold")).pack(
            side=tk.LEFT)
        ttk.Label(th, text="  X-axis:", font=("Microsoft YaHei", 9)).pack(side=tk.LEFT, padx=(16, 4))
        self.xlabel_var = tk.StringVar(value="")
        self.xlabel_entry = ttk.Entry(th, textvariable=self.xlabel_var, width=18,
                                       font=("Microsoft YaHei", 9))
        self.xlabel_entry.pack(side=tk.LEFT, padx=(0, 4))
        self.xlabel_entry.bind('<Return>', lambda e: self._refresh_plots())
        self.xlabel_entry.bind('<FocusOut>', lambda e: self._refresh_plots())
        ttk.Button(th, text="导出CSV", command=self.export_csv).pack(
            side=tk.RIGHT, padx=(5, 0))
        ttk.Button(th, text="Export Bar Chart", command=self.export_bar_figure).pack(
            side=tk.RIGHT, padx=(5, 0))
        ttk.Button(th, text="Export Full Figure", command=self.export_figure).pack(
            side=tk.RIGHT, padx=(5, 0))

        # ── Row 9: Table ──
        columns = (
            "File", "Points",
            "Mean (A)", "SD (A)", "SEM (A)", "95% CI ±",
            "Median (A)", "Min (A)", "Max (A)", "CV%",
        )
        self.tree = ttk.Treeview(main, columns=columns, show="headings", height=8)
        widths = [170, 55, 100, 100, 100, 95, 100, 100, 100, 65]
        for col, w in zip(columns, widths):
            self.tree.heading(col, text=col)
            self.tree.column(col, width=w, anchor=tk.CENTER)
        self.tree.column("File", width=170, anchor=tk.W)
        self.tree.grid(row=9, column=0, columnspan=5, sticky=tk.NSEW, pady=(0, 8))

        tree_scroll = ttk.Scrollbar(main, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        tree_scroll.grid(row=9, column=5, sticky=tk.NS)

        self.tree.bind("<Double-1>", self._on_tree_double_click)

        # ── Row 10: Overall summary ──
        self.summary_frame = ttk.LabelFrame(main, text="Overall Summary", padding=10)
        self.summary_frame.grid(row=10, column=0, columnspan=5, sticky=tk.EW, pady=(0, 8))

        self.summary_text = tk.Text(
            self.summary_frame, height=4, width=90, font=("Consolas", 9),
            wrap=tk.NONE, bg="#f8f9fa", relief=tk.FLAT, padx=8, pady=6,
            state=tk.DISABLED,
        )
        self.summary_text.pack(fill=tk.X, expand=True)

        # ── Row 11: Exit ──
        ttk.Button(main, text="退出", command=self.root.quit).grid(
            row=11, column=0, columnspan=5, pady=(4, 0))

        # Grid weights
        main.columnconfigure(1, weight=1)
        main.rowconfigure(5, weight=1)
        main.rowconfigure(9, weight=1)

        # SpanSelector will be created in plot_all_curves() after first draw

    # ═══════════════════════════════════════════════════════════════════
    # Actions
    # ═══════════════════════════════════════════════════════════════════
    def browse_directory(self):
        directory = filedialog.askdirectory(title="Select IT Data Directory")
        if not directory:
            return
        self.directory_path.set(directory)
        self.load_files(directory)

    def load_files(self, directory):
        txt_files = glob.glob(os.path.join(directory, "*.txt"))
        csv_files = glob.glob(os.path.join(directory, "*.csv"))
        dat_files = glob.glob(os.path.join(directory, "*.dat"))
        all_files = txt_files + csv_files + dat_files

        self.file_data.clear()
        self.display_names.clear()
        self.current_results.clear()
        self._confirmed = False
        for item in self.tree.get_children():
            self.tree.delete(item)

        if not all_files:
            self.file_count_label.config(text="No data files found", foreground="red")
            return

        for file_path in all_files:
            df = read_it_data(file_path)
            if df is not None and len(df) > 0:
                key = os.path.splitext(os.path.basename(file_path))[0]
                self.file_data[key] = df
                self.display_names[key] = key

        count = len(self.file_data)
        self.file_count_label.config(
            text=f"{count} files loaded" if count > 0 else "No valid data",
            foreground="#16a34a" if count > 0 else "red",
        )
        self.clear_selection()
        self.plot_all_curves()

    def plot_all_curves(self):
        self.ax_ts.clear()
        self.ax_bar.clear()
        if not self.file_data:
            self.canvas.draw()
            return

        colors = get_cb_cycle(max(len(self.file_data), 1))
        all_times = []

        for i, (fname, df) in enumerate(self.file_data.items()):
            label = self.display_names.get(fname, fname)
            label = label if len(label) <= 28 else label[:25] + "..."
            self.ax_ts.plot(
                df['Time/sec'], df['Current/A'],
                color=colors[i], linewidth=0.8, label=label, alpha=0.9,
            )
            all_times.extend(df['Time/sec'].values)

        self.ax_ts.set_xlabel("Time (s)")
        self.ax_ts.set_ylabel("Current (A)")
        apply_pub_style(self.ax_ts)
        style_legend(self.ax_ts, loc='best')

        if all_times:
            x_pad = (max(all_times) - min(all_times)) * 0.03
            self.ax_ts.set_xlim(min(all_times) - x_pad, max(all_times) + x_pad)

        # Bar chart placeholder
        self.ax_bar.set_xlabel("File")
        self.ax_bar.set_ylabel("Mean current (A)")
        apply_pub_style(self.ax_bar)
        self.ax_bar.text(0.5, 0.5, "Select interval & confirm to see bar chart",
                        transform=self.ax_bar.transAxes, ha='center', va='center',
                        fontsize=FONT['legend'], color='gray', fontstyle='italic')
        self.ax_bar.set_xticks([])

        self.fig.tight_layout(pad=0.8)
        self.canvas.draw()

        # Re-create SpanSelector (ax.clear() disconnects previous one)
        if self.span_selector is not None:
            try:
                self.span_selector.disconnect()
            except Exception:
                pass
        self.span_selector = SpanSelector(
            self.ax_ts, self._on_span_select, 'horizontal',
            useblit=True, interactive=True,
            props=dict(alpha=0.22, facecolor='#f0c040'),
        )

    def _on_span_select(self, xmin, xmax):
        """Drag-select only highlights — does NOT auto-analyze."""
        self._confirmed = False
        self.span_start = xmin
        self.span_end = xmax
        self.t_start_var.set(f"{xmin:.4f}")
        self.t_end_var.set(f"{xmax:.4f}")

        if self.span_patch:
            self.span_patch.remove()
        self.span_patch = self.ax_ts.axvspan(xmin, xmax, alpha=0.2, color='#f0c040')
        self.canvas.draw()

        self.interval_status.config(
            text=f"  Selected: {xmin:.4f} – {xmax:.4f} s  |  Click 「Confirm」 to analyze",
            foreground="#d97706")

    def confirm_and_analyze(self):
        """User explicitly confirms the interval → run analysis."""
        t_start_str = self.t_start_var.get().strip()
        t_end_str = self.t_end_var.get().strip()

        if not t_start_str or not t_end_str:
            messagebox.showwarning("No Interval",
                                   "Please drag on the plot to select an interval first.")
            return

        try:
            t_start = float(t_start_str)
            t_end = float(t_end_str)
        except ValueError:
            messagebox.showwarning("Invalid Input", "Time values must be numeric.")
            return

        if t_start >= t_end:
            messagebox.showwarning("Invalid Input", "Start time must be less than end time.")
            return

        self.span_start = t_start
        self.span_end = t_end
        self._confirmed = True

        # Sync visual highlight
        if self.span_patch:
            self.span_patch.remove()
        self.span_patch = self.ax_ts.axvspan(t_start, t_end, alpha=0.22, color='#16a34a')
        self.canvas.draw()

        self.interval_status.config(
            text=f"  Confirmed: {t_start:.4f} – {t_end:.4f} s",
            foreground="#16a34a")

        self._compute_stats(t_start, t_end)
        self._plot_bar_chart()

    def clear_selection(self):
        self._confirmed = False
        self.span_start = None
        self.span_end = None
        self.t_start_var.set("")
        self.t_end_var.set("")
        if self.span_patch:
            self.span_patch.remove()
            self.span_patch = None
            self.canvas.draw()
        self.current_results.clear()
        for item in self.tree.get_children():
            self.tree.delete(item)
        self._set_summary_placeholder()
        self.interval_status.config(
            text="  No interval selected", foreground="gray")

    # ═══════════════════════════════════════════════════════════════════
    # Statistics
    # ═══════════════════════════════════════════════════════════════════
    def _compute_stats(self, t_start, t_end):
        self.current_results.clear()
        for item in self.tree.get_children():
            self.tree.delete(item)

        all_means = []

        for fname, df in self.file_data.items():
            stats = calculate_interval_stats(df, t_start, t_end)
            if stats is None:
                continue
            self.current_results[fname] = stats
            all_means.append(stats['mean'])

            self.tree.insert("", tk.END, iid=fname, values=(
                self.display_names.get(fname, fname),
                stats['n_points'],
                f"{stats['mean']:.4e}",
                f"{stats['std']:.4e}",
                f"{stats['sem']:.4e}",
                f"±{stats['ci95_half']:.3e}",
                f"{stats['median']:.4e}",
                f"{stats['min']:.4e}",
                f"{stats['max']:.4e}",
                f"{stats['cv_pct']:.2f}",
            ))

        if not all_means:
            self._set_summary("No data in selected interval.", "red")
            return

        n_files = len(all_means)
        grand_mean = np.mean(all_means)
        grand_std = np.std(all_means, ddof=1) if n_files > 1 else 0
        grand_sem = grand_std / np.sqrt(n_files) if n_files > 1 else 0
        ci95 = 1.96 * grand_sem
        cv = (grand_std / abs(grand_mean) * 100) if grand_mean != 0 else 0

        # Pooled stats from all data points across files
        all_values = []
        for stats in self.current_results.values():
            all_values.append(stats['mean'])
        pooled_n = sum(s['n_points'] for s in self.current_results.values())

        lines = [
            f"Interval:  {t_start:.4f} – {t_end:.4f} s",
            f"Files:     {n_files}",
            f"",
            f"Grand Mean:  {grand_mean:.4e} A",
            f"SD:          {grand_std:.4e} A",
            f"SEM:         {grand_sem:.4e} A",
            f"95% CI:      [{grand_mean - ci95:.4e}, {grand_mean + ci95:.4e}] A",
            f"CV:          {cv:.2f}%",
            f"Total points (pooled): {pooled_n}",
        ]

        if cv < 5:
            lines.append("  ✓  Good reproducibility (CV < 5%)")
        elif cv < 10:
            lines.append("  ~  Moderate reproducibility (CV < 10%)")
        else:
            lines.append("  ⚠  High variability (CV ≥ 10%)")

        self._set_summary("\n".join(lines), "#1a1a1a")

    def _plot_bar_chart(self):
        """Academic-style bar chart — clean, no scatter clutter."""
        self.ax_bar.clear()
        if not self.current_results:
            return

        colors = get_cb_cycle(max(len(self.current_results), 1))
        fnames = list(self.current_results.keys())
        short_names = self._get_bar_labels(fnames)
        means = [self.current_results[n]['mean'] for n in fnames]
        stds = [self.current_results[n]['std'] for n in fnames]

        x = np.arange(len(fnames))
        bar_width = 0.45

        self.ax_bar.bar(x, means, yerr=stds, color=colors[:len(fnames)],
                       edgecolor='black', linewidth=0.5,
                       error_kw={'elinewidth': 0.8, 'capsize': 4},
                       capsize=4, width=bar_width, alpha=0.85, zorder=2)

        # Grand mean dashed line
        grand_mean = np.mean(means)
        self.ax_bar.axhline(y=grand_mean, color='#dc2626', linewidth=0.8,
                           linestyle='--', alpha=0.7, zorder=3,
                           label=f'Mean = {_fmt_sci(grand_mean)}')

        # Y-axis range
        y_max = max(means) + max(stds)
        y_range = y_max * 0.20  # headroom for labels
        self.ax_bar.set_ylim(0, y_max + y_range)

        # Value labels on top of each bar
        for i, (xi, mean_val, std_val) in enumerate(zip(x, means, stds)):
            label_y = mean_val + std_val + y_range * 0.15
            self.ax_bar.text(xi, label_y, _fmt_sci(mean_val),
                            ha='center', va='bottom',
                            fontsize=FONT['tick_label'] - 1, color='#333333')

        self.ax_bar.set_xticks(x)
        self.ax_bar.set_xticklabels(short_names, rotation=0, ha='center',
                                    fontsize=FONT['tick_label'])
        xlabel = self.xlabel_var.get().strip()
        if xlabel:
            self.ax_bar.set_xlabel(xlabel, fontsize=FONT['axis_label'])
        self.ax_bar.set_ylabel("Mean current (A)", fontsize=FONT['axis_label'])
        apply_pub_style(self.ax_bar)

        # Legend for mean line
        legend = self.ax_bar.get_legend()
        if legend is None:
            from pub_style import style_legend
            style_legend(self.ax_bar, fontsize=FONT['legend'], loc='upper right')

        self.fig.tight_layout(pad=0.8)
        self.canvas.draw()

    def _get_bar_labels(self, fnames):
        """Get bar labels: display_names if customized, else No.1, No.2, ..."""
        labels = []
        for i, key in enumerate(fnames):
            name = self.display_names.get(key, '')
            if name and name != key:
                labels.append(name if len(name) <= 18 else name[:15] + '...')
            else:
                labels.append(f'No.{i + 1}')
        return labels

    # ═══════════════════════════════════════════════════════════════════
    # Standalone bar chart for export
    # ═══════════════════════════════════════════════════════════════════
    def _make_bar_figure(self):
        """Create a standalone publication-quality bar chart for export."""
        ui_width = self.fig.get_size_inches()[0]
        fig, ax = plt.subplots(figsize=(ui_width, ui_width * 0.75), dpi=self.fig.dpi)

        fnames = list(self.current_results.keys())
        labels = self._get_bar_labels(fnames)
        means = [self.current_results[n]['mean'] for n in fnames]
        stds = [self.current_results[n]['std'] for n in fnames]
        colors = get_cb_cycle(max(len(fnames), 1))
        x = np.arange(len(fnames))
        bar_width = 0.45

        ax.bar(x, means, yerr=stds, color=colors[:len(fnames)],
               edgecolor='black', linewidth=0.5,
               error_kw={'elinewidth': 1.0, 'capsize': 5},
               capsize=5, width=bar_width, alpha=0.85, zorder=2)

        # Grand mean dashed line
        grand_mean = np.mean(means)
        ax.axhline(y=grand_mean, color='#dc2626', linewidth=0.8,
                   linestyle='--', alpha=0.7, zorder=3,
                   label=f'Mean = {_fmt_sci(grand_mean)}')

        # Y-axis range with headroom for labels
        y_max = max(means) + max(stds)
        y_range = y_max * 0.20
        ax.set_ylim(0, y_max + y_range)

        # Value labels on top of each bar
        for xi, mean_val, std_val in zip(x, means, stds):
            label_y = mean_val + std_val + y_range * 0.15
            ax.text(xi, label_y, _fmt_sci(mean_val),
                   ha='center', va='bottom',
                   fontsize=FONT['tick_label'] - 1, color='#333333')

        ax.set_xticks(x)
        ax.set_xticklabels(labels, rotation=0, ha='center',
                          fontsize=FONT['tick_label'])
        xlabel = self.xlabel_var.get().strip()
        if xlabel:
            ax.set_xlabel(xlabel, fontsize=FONT['axis_label'])
        ax.set_ylabel("Mean current (A)", fontsize=FONT['axis_label'])

        apply_pub_style(ax)
        from pub_style import style_legend
        style_legend(ax, fontsize=FONT['legend'], loc='upper right')
        finalize_figure(fig, tight=True, pad=0.6)
        return fig

    def _set_summary(self, text, color):
        self.summary_text.config(state=tk.NORMAL)
        self.summary_text.delete("1.0", tk.END)
        self.summary_text.insert("1.0", text)
        self.summary_text.config(state=tk.DISABLED)

    def _set_summary_placeholder(self):
        self._set_summary(
            "Select a directory, drag on the plot to set an interval,\n"
            "then click 「Confirm & Analyze」.",
            "gray")

    # ═══════════════════════════════════════════════════════════════════
    # In-place label editing
    # ═══════════════════════════════════════════════════════════════════
    def _on_tree_double_click(self, event):
        region = self.tree.identify_region(event.x, event.y)
        if region != "cell":
            return
        col = self.tree.identify_column(event.x)
        if col != "#1":  # Only File column is editable
            return
        item = self.tree.identify_row(event.y)
        if not item:
            return
        col_bbox = self.tree.bbox(item, col)
        if not col_bbox:
            return

        x, y, w, h = col_bbox
        old_value = self.tree.item(item, "values")[0]

        edit = ttk.Entry(self.tree)
        edit.insert(0, old_value)
        edit.select_range(0, tk.END)
        edit.place(x=x, y=y, width=w, height=h)

        def save_edit(event=None):
            new_value = edit.get().strip()
            edit.destroy()
            if new_value and new_value != old_value:
                self.display_names[item] = new_value
                self.tree.set(item, "#1", new_value)
                self._refresh_plots()

        edit.bind("<Return>", save_edit)
        edit.bind("<FocusOut>", save_edit)
        edit.focus_set()

    def _refresh_plots(self):
        if self.file_data:
            self.plot_all_curves()
        if self.current_results:
            self._plot_bar_chart()

    # ═══════════════════════════════════════════════════════════════════
    # Export
    # ═══════════════════════════════════════════════════════════════════
    def export_csv(self):
        if not self.current_results:
            messagebox.showwarning("No Data", "Please confirm an interval first.")
            return

        directory = self.directory_path.get()
        file_path = filedialog.asksaveasfilename(
            initialdir=directory, defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")], title="Export Statistics",
        )
        if not file_path:
            return

        rows = []
        for fname, s in self.current_results.items():
            rows.append({
                'File': fname, 'N_Points': s['n_points'],
                'Mean_A': s['mean'], 'SD_A': s['std'], 'SEM_A': s['sem'],
                'CI95_half_A': s['ci95_half'], 'CI95_low_A': s['ci95_low'],
                'CI95_high_A': s['ci95_high'],
                'Median_A': s['median'], 'Min_A': s['min'], 'Max_A': s['max'],
                'Q1_A': s['q1'], 'Q3_A': s['q3'], 'IQR_A': s['iqr'],
                'CV_pct': s['cv_pct'],
            })

        means = [r['Mean_A'] for r in rows]
        grand_mean = np.mean(means) if means else 0
        grand_std = np.std(means, ddof=1) if len(means) > 1 else 0
        grand_sem = grand_std / np.sqrt(len(means)) if len(means) > 1 else 0

        with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
            f.write(f"# IT Interval Average Analysis\n")
            f.write(f"# Interval: {self.span_start:.4f} – {self.span_end:.4f} s\n")
            f.write(f"# Files: {len(rows)}\n")
            f.write(f"# Grand Mean: {grand_mean:.6e} A\n")
            f.write(f"# Grand SD: {grand_std:.6e} A\n")
            f.write(f"# Grand SEM: {grand_sem:.6e} A\n")
            f.write(f"# Grand 95% CI: [{grand_mean - 1.96*grand_sem:.6e}, {grand_mean + 1.96*grand_sem:.6e}] A\n")
            f.write(f"#\n")

        pd.DataFrame(rows).to_csv(file_path, mode='a', index=False, encoding='utf-8-sig')
        messagebox.showinfo("Export Done", f"Saved to:\n{file_path}")

    def export_figure(self):
        directory = self.directory_path.get()
        file_path = filedialog.asksaveasfilename(
            initialdir=directory, defaultextension=".pdf",
            filetypes=[("PDF + PNG (both)", "*.pdf")],
            title="Export Full Figure (Time Series + Bar Chart)",
        )
        if not file_path:
            return

        base = file_path.rsplit('.', 1)[0]
        paths = save_for_publication(self.fig, base)
        messagebox.showinfo("Export Done",
                           f"Figures saved:\n  {paths[0]}\n  {paths[1]}")

    def export_bar_figure(self):
        """Export ONLY the bar chart as a standalone publication-quality figure."""
        if not self.current_results:
            messagebox.showwarning("No Data", "Please confirm an interval first.")
            return

        directory = self.directory_path.get()
        file_path = filedialog.asksaveasfilename(
            initialdir=directory, defaultextension=".pdf",
            filetypes=[("PDF + PNG (both)", "*.pdf")],
            title="Export Bar Chart (Publication Style)",
        )
        if not file_path:
            return

        bar_fig = self._make_bar_figure()
        base = file_path.rsplit('.', 1)[0]
        paths = save_for_publication(bar_fig, base)
        plt.close(bar_fig)
        messagebox.showinfo("Export Done",
                           f"Figures saved:\n  {paths[0]}\n  {paths[1]}")

    def refresh_fonts(self):
        """Called by main toolkit when global font slider changes."""
        if self.file_data:
            self.plot_all_curves()
            if self.current_results:
                self._plot_bar_chart()


def main():
    try:
        import ttkbootstrap as _tb
        root = _tb.Window(themename="cosmo")
    except ImportError:
        root = tk.Tk()
    IntervalAverageApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
