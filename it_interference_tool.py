# IT抗干扰 — 标注 + 响应时间测量
# 在I-t曲线上标注注射点，测量两点间Δt
# 导出出版级图片 + CSV标注数据

import os
import glob
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import tkinter as tk
from tkinter import filedialog, messagebox, ttk, simpledialog

from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk

from shared_config import setup_fonts, FONT
from pub_style import (apply_pub_style, finalize_figure,
                        save_for_publication, get_cb_cycle, CB_COLORS)


def read_it_data(file_path):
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


class InterferenceAnnotationApp:
    def __init__(self, root):
        self.root = root
        self.root.title("IT抗干扰标注")
        self.root.geometry("1320x920")

        try:
            self.root.iconbitmap(default='')
        except Exception:
            pass

        self.directory_path = tk.StringVar()
        self.file_data = {}
        self.annotations = []           # list of annotation dicts
        self.dt_measurements = []       # list of {t1, t2, dt, label}
        self._next_annotation_id = 0
        self._color_idx = 0
        self._cid_click = None

        # Mode: None, 'add', 'measure'
        self._mode = None
        self._measure_pending = None    # first time point waiting for second

        # Drag state
        self._drag_ann = None
        self._drag_target = None
        self._drag_press = None
        self._drag_orig_tip = None
        self._drag_orig_text = None
        self._drag_cids = []

        self.setup_ui()

    # ── UI ──────────────────────────────────────────────────────────────
    def setup_ui(self):
        main = ttk.Frame(self.root, padding="12")
        main.pack(fill=tk.BOTH, expand=True)

        # Title
        ttk.Label(main, text="IT Anti-Interference Experiment — Annotation & Response Time",
                  font=("Microsoft YaHei", FONT['heading'], "bold")).grid(
            row=0, column=0, columnspan=3, pady=(0, 8), sticky=tk.W)

        # Directory
        ttk.Label(main, text="Directory:").grid(row=1, column=0, sticky=tk.W, padx=(0, 5))
        ttk.Entry(main, textvariable=self.directory_path, width=70).grid(
            row=1, column=1, sticky=tk.EW, padx=(0, 8))
        ttk.Button(main, text="浏览", command=self.browse_directory).grid(
            row=1, column=2, sticky=tk.W)

        self.file_info_label = ttk.Label(main, text="未加载文件", foreground="gray")
        self.file_info_label.grid(row=2, column=0, columnspan=3, sticky=tk.W,
                                   padx=(80, 0), pady=(2, 4))

        ttk.Separator(main, orient=tk.HORIZONTAL).grid(
            row=3, column=0, columnspan=3, sticky=tk.EW, pady=6)

        # Plot area (left)
        plot_frame = ttk.Frame(main)
        plot_frame.grid(row=4, column=0, columnspan=2, sticky=tk.NSEW)

        self.fig, self.ax = plt.subplots(figsize=(8.5, 6.0), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.fig, master=plot_frame)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        toolbar_frame = ttk.Frame(plot_frame)
        toolbar_frame.pack(fill=tk.X)
        self.toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame)
        self.toolbar.update()

        # Right panel — notebook with two tabs
        right = ttk.Frame(main)
        right.grid(row=4, column=2, sticky=tk.NSEW, padx=(8, 0))

        self.right_notebook = ttk.Notebook(right)
        self.right_notebook.pack(fill=tk.BOTH, expand=True)

        # annotation list — double-click to edit, Delete key to remove
        ann_tab = ttk.Frame(self.right_notebook, padding=8)
        self.right_notebook.add(ann_tab, text="  Annotations  ")

        btn_frame = ttk.Frame(ann_tab)
        btn_frame.pack(fill=tk.X, pady=(0, 6))

        self.add_btn = ttk.Button(btn_frame, text="添加标注",
                                   command=lambda: self._set_mode('add'))
        self.add_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))

        self.clear_ann_btn = ttk.Button(btn_frame, text="清除全部",
                                         command=self.clear_all_annotations)
        self.clear_ann_btn.pack(side=tk.LEFT, fill=tk.X, expand=True)

        columns = ("#", "Time (s)", "Label")
        self.annotation_tree = ttk.Treeview(ann_tab, columns=columns,
                                             show="headings", height=12)
        self.annotation_tree.heading("#", text="#")
        self.annotation_tree.heading("Time (s)", text="Time (s)")
        self.annotation_tree.heading("Label", text="物质")
        self.annotation_tree.column("#", width=28, anchor=tk.CENTER)
        self.annotation_tree.column("Time (s)", width=65, anchor=tk.CENTER)
        self.annotation_tree.column("Label", width=120, anchor=tk.W)
        self.annotation_tree.pack(fill=tk.BOTH, expand=True, pady=(0, 6))

        self.annotation_tree.bind("<Double-1>", self.on_annotation_double_click)
        self.annotation_tree.bind("<Delete>", self.on_annotation_delete)

        ann_act = ttk.Frame(ann_tab)
        ann_act.pack(fill=tk.X)
        ttk.Button(ann_act, text="编辑", command=self.edit_selected_annotation).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))
        ttk.Button(ann_act, text="删除", command=self.delete_selected_annotation).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=(3, 0))

        # Δt measurement — click two points on the curve
        dt_tab = ttk.Frame(self.right_notebook, padding=8)
        self.right_notebook.add(dt_tab, text="  Δt Response  ")

        dt_btn = ttk.Frame(dt_tab)
        dt_btn.pack(fill=tk.X, pady=(0, 6))

        self.measure_btn = ttk.Button(dt_btn, text="测量Δt",
                                       command=lambda: self._set_mode('measure'))
        self.measure_btn.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 3))

        self.clear_dt_btn = ttk.Button(dt_btn, text="清除全部",
                                        command=self.clear_all_measurements)
        self.clear_dt_btn.pack(side=tk.LEFT, fill=tk.X, expand=True)

        dt_cols = ("#", "t1 (s)", "t2 (s)", "Δt (s)")
        self.dt_tree = ttk.Treeview(dt_tab, columns=dt_cols, show="headings", height=12)
        self.dt_tree.heading("#", text="#")
        self.dt_tree.heading("t1 (s)", text="t1 (s)")
        self.dt_tree.heading("t2 (s)", text="t2 (s)")
        self.dt_tree.heading("Δt (s)", text="Δt (s)")
        self.dt_tree.column("#", width=28, anchor=tk.CENTER)
        self.dt_tree.column("t1 (s)", width=65, anchor=tk.CENTER)
        self.dt_tree.column("t2 (s)", width=65, anchor=tk.CENTER)
        self.dt_tree.column("Δt (s)", width=65, anchor=tk.CENTER)
        self.dt_tree.pack(fill=tk.BOTH, expand=True, pady=(0, 6))

        self.dt_tree.bind("<Delete>", self.delete_selected_measurement)

        dt_act = ttk.Frame(dt_tab)
        dt_act.pack(fill=tk.X)
        ttk.Button(dt_act, text="删除", command=self.delete_selected_measurement).pack(
            side=tk.LEFT, fill=tk.X, expand=True)

        # ── Font Size slider (below notebook) ──
        font_frame = ttk.LabelFrame(right, text="Font Size", padding=6)
        font_frame.pack(fill=tk.X, pady=(8, 0))

        self.font_size_var = tk.IntVar(value=FONT['annotation'])
        self.font_scale = ttk.Scale(
            font_frame, from_=8, to=24,
            variable=self.font_size_var,
            command=self._on_font_size_change,
        )
        self.font_scale.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        self.font_size_label = ttk.Label(
            font_frame, text=str(FONT['annotation']), width=3,
            font=("Microsoft YaHei", 10, "bold"))
        self.font_size_label.pack(side=tk.RIGHT)

        # Mode label
        self.mode_label = ttk.Label(right,
                                     text="Click a tab button to start",
                                     foreground="gray",
                                     font=("Microsoft YaHei", FONT['ui_small']))
        self.mode_label.pack(fill=tk.X, pady=(6, 0))

        # Bottom bar
        ttk.Separator(main, orient=tk.HORIZONTAL).grid(
            row=5, column=0, columnspan=3, sticky=tk.EW, pady=8)

        bottom = ttk.Frame(main)
        bottom.grid(row=6, column=0, columnspan=3, sticky=tk.EW)
        ttk.Button(bottom, text="导出图片", command=self.export_figure).pack(
            side=tk.LEFT, padx=(0, 8))
        ttk.Button(bottom, text="Export Annotations CSV",
                   command=self.export_annotations_csv).pack(side=tk.LEFT, padx=(0, 8))
        ttk.Button(bottom, text="Export Δt CSV",
                   command=self.export_dt_csv).pack(side=tk.LEFT)
        ttk.Button(bottom, text="Exit", command=self.root.quit).pack(side=tk.RIGHT)

        # Grid weights
        main.columnconfigure(0, weight=3)
        main.columnconfigure(1, weight=1)
        main.rowconfigure(4, weight=1)

        self._show_placeholder()
        self._connect_events()

    # ═══════════════════════════════════════════════════════════════════════
    # Mode management
    # ═══════════════════════════════════════════════════════════════════════
    def _set_mode(self, mode):
        """Set interaction mode: None, 'add', or 'measure'."""
        if self._mode == mode:
            # Toggle off
            self._mode = None
            self._measure_pending = None
            self._update_mode_ui()
            return

        self._mode = mode
        self._measure_pending = None
        if mode == 'measure':
            # Switch to Δt tab
            self.right_notebook.select(1)
        self._update_mode_ui()

    def _update_mode_ui(self):
        if self._mode == 'add':
            self.add_btn.config(text="Done")
            self.measure_btn.config(text="测量Δt")
            self.mode_label.config(text="CLICK on the curve to place a label",
                                    foreground="#d97706")
        elif self._mode == 'measure':
            self.add_btn.config(text="添加标注")
            self.measure_btn.config(text="Done")
            self.mode_label.config(text="CLICK first point → then second point",
                                    foreground="#2563eb")
        else:
            self.add_btn.config(text="添加标注")
            self.measure_btn.config(text="测量Δt")
            self.mode_label.config(text="Click & drag to adjust. Hover arrows to see cursor.",
                                    foreground="gray")

    # ═══════════════════════════════════════════════════════════════════════
    # Data loading
    # ═══════════════════════════════════════════════════════════════════════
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
        self._clear_all_annotations()
        self._clear_all_measurements()
        for item in self.annotation_tree.get_children():
            self.annotation_tree.delete(item)
        for item in self.dt_tree.get_children():
            self.dt_tree.delete(item)

        if not all_files:
            self.file_info_label.config(text="No data files found", foreground="red")
            return

        for file_path in all_files:
            df = read_it_data(file_path)
            if df is not None and len(df) > 0:
                self.file_data[os.path.splitext(os.path.basename(file_path))[0]] = df

        count = len(self.file_data)
        self.file_info_label.config(
            text=f"{count} files loaded" if count > 0 else "No valid data",
            foreground="#16a34a" if count > 0 else "red",
        )
        self.plot_curves()

    # ═══════════════════════════════════════════════════════════════════════
    # Plotting
    # ═══════════════════════════════════════════════════════════════════════
    def _show_placeholder(self):
        self.ax.clear()
        self.ax.text(0.5, 0.5, "Select a directory to load IT data",
                     transform=self.ax.transAxes, ha='center', va='center',
                     fontsize=FONT['axis_label'] - 2, color='gray', fontstyle='italic')
        self.ax.set_xlabel("Time (s)", fontsize=FONT['axis_label'])
        self.ax.set_ylabel("Current (A)", fontsize=FONT['axis_label'])
        apply_pub_style(self.ax, tick_size=FONT['tick_label'], label_size=FONT['axis_label'])
        self.canvas.draw()

    def plot_curves(self):
        self.ax.clear()
        if not self.file_data:
            self._show_placeholder()
            self._clear_all_annotations()
            self._clear_all_measurements()
            return

        colors = get_cb_cycle(max(len(self.file_data), 1))
        for i, (fname, df) in enumerate(self.file_data.items()):
            label = fname if len(fname) <= 30 else fname[:27] + "..."
            self.ax.plot(
                df['Time/sec'], df['Current/A'],
                color=colors[i], linewidth=0.9, label=label, alpha=0.85,
            )

        self.ax.set_xlabel("Time (s)", fontsize=FONT['axis_label'])
        self.ax.set_ylabel("Current (A)", fontsize=FONT['axis_label'])
        apply_pub_style(self.ax, tick_size=FONT['tick_label'], label_size=FONT['axis_label'])

        if len(self.file_data) <= 6:
            from pub_style import style_legend
            style_legend(self.ax, fontsize=FONT['legend'], loc='best')

        finalize_figure(self.fig)
        self._redraw_annotations()
        self._redraw_measurements()
        self.canvas.draw()

    # ═══════════════════════════════════════════════════════════════════════
    # Annotation artists
    # ═══════════════════════════════════════════════════════════════════════
    def _make_annotation_artist(self, ann_data):
        return self.ax.annotate(
            ann_data['label'],
            xy=(ann_data['time'], ann_data['current']),
            xytext=(ann_data['text_x'], ann_data['text_y']),
            fontsize=FONT['annotation'], fontweight='bold', color=ann_data['color'],
            ha='center', va='bottom',
            arrowprops=dict(
                arrowstyle='->', color=ann_data['color'], lw=1.8,
                connectionstyle='arc3,rad=0.1',
            ),
            bbox=dict(boxstyle='round,pad=0.4', facecolor='white',
                      edgecolor=ann_data['color'], alpha=0.85),
            zorder=10,
        )

    def _redraw_annotations(self):
        for ann_data in self.annotations:
            ann_data['arrow'] = self._make_annotation_artist(ann_data)

    # ═══════════════════════════════════════════════════════════════════════
    # Δt measurement artists
    # ═══════════════════════════════════════════════════════════════════════
    def _redraw_measurements(self):
        if not self.dt_measurements:
            return

        # Ensure y-axis has headroom for Δt annotations
        self._ensure_dt_headroom()

        for i, m in enumerate(self.dt_measurements):
            m['vline1'] = self.ax.axvline(x=m['t1'], color='#dc2626',
                                           linestyle='--', linewidth=1.5, alpha=0.8, zorder=5)
            m['vline2'] = self.ax.axvline(x=m['t2'], color='#dc2626',
                                           linestyle='--', linewidth=1.5, alpha=0.8, zorder=5)
            m['span'] = self.ax.axvspan(m['t1'], m['t2'], alpha=0.08,
                                         color='#2563eb', zorder=4)
            m['arrow'], m['label'] = self._make_dt_annotation(m, i)

    def _ensure_dt_headroom(self):
        """Expand y-axis to make room for Δt annotations above curves."""
        ylim = self.ax.get_ylim()
        expansion = (ylim[1] - ylim[0]) * 0.18
        self.ax.set_ylim(ylim[0], ylim[1] + expansion)

    def _make_dt_annotation(self, m, index):
        """Create double arrow + label between two vertical lines, inside the plot."""
        ylim = self.ax.get_ylim()
        # Place arrow near the top of the data, inside the plot area
        y_top = ylim[1] * 0.92  # 92% of y-axis height

        arrow = self.ax.annotate(
            '', xy=(m['t1'], y_top), xytext=(m['t2'], y_top),
            arrowprops=dict(arrowstyle='<->', color='#2563eb', lw=3.0,
                          shrinkA=2, shrinkB=2),
            zorder=8,
        )

        t_mid = (m['t1'] + m['t2']) / 2
        label = self.ax.annotate(
            f"Δt = {m['dt']:.2f} s",
            xy=(t_mid, y_top),
            fontsize=FONT['annotation'], fontweight='bold', color='#1e40af',
            ha='center', va='bottom',
            bbox=dict(boxstyle='round,pad=0.4', facecolor='white',
                      edgecolor='#2563eb', alpha=0.92),
            zorder=9,
        )

        return arrow, label

    # ═══════════════════════════════════════════════════════════════════════
    # Events
    # ═══════════════════════════════════════════════════════════════════════
    def _connect_events(self):
        self._cid_click = self.canvas.mpl_connect(
            'button_press_event', self._on_plot_click)
        self._drag_cids.append(
            self.canvas.mpl_connect('motion_notify_event', self._on_motion))
        self._drag_cids.append(
            self.canvas.mpl_connect('button_release_event', self._on_release))

    def _on_plot_click(self, event):
        if event.inaxes != self.ax:
            return
        if event.xdata is None or event.ydata is None:
            return

        mx, my = float(event.xdata), float(event.ydata)

        # ── Measure mode ──
        if self._mode == 'measure':
            self._handle_measure_click(mx, my)
            return

        # ── Add mode ──
        if self._mode == 'add':
            self._set_mode(None)
            label = simpledialog.askstring(
                "Annotation Label",
                f"Substance added at t = {mx:.2f} s:",
                parent=self.root,
            )
            if label and label.strip():
                self._add_annotation(mx, my, label.strip())
            return

        # ── Normal mode: try to start dragging an annotation ──
        hit = self._hit_test_annotation(mx, my)
        if hit:
            ann_data, target = hit
            self._drag_ann = ann_data
            self._drag_target = target
            self._drag_press = (mx, my)
            self._drag_orig_tip = (ann_data['time'], ann_data['current'])
            self._drag_orig_text = (ann_data['text_x'], ann_data['text_y'])
            self.canvas.get_tk_widget().config(cursor='fleur')

    def _handle_measure_click(self, mx, my):
        if self._measure_pending is None:
            # First click: place vertical line
            self._measure_pending = {
                't1': mx,
                'vline': self.ax.axvline(x=mx, color='#f59e0b', linestyle='--',
                                          linewidth=1.5, alpha=0.9, zorder=5),
            }
            self.mode_label.config(
                text=f"First point at t = {mx:.2f} s → CLICK second point",
                foreground="#f59e0b")
            self.canvas.draw_idle()
        else:
            # Second click: place second line, double arrow, and lock
            t1 = self._measure_pending['t1']
            t2 = mx
            if t2 < t1:
                t1, t2 = t2, t1  # ensure t1 < t2

            # Remove the temporary first vline
            self._measure_pending['vline'].remove()
            self._measure_pending = None

            dt = t2 - t1
            m = {'t1': t1, 't2': t2, 'dt': dt,
                 'vline1': None, 'vline2': None, 'span': None, 'arrow': None, 'label': None}

            self._ensure_dt_headroom()
            m['vline1'] = self.ax.axvline(x=t1, color='#dc2626', linestyle='--',
                                           linewidth=1.5, alpha=0.8, zorder=5)
            m['vline2'] = self.ax.axvline(x=t2, color='#dc2626', linestyle='--',
                                           linewidth=1.5, alpha=0.8, zorder=5)
            m['span'] = self.ax.axvspan(t1, t2, alpha=0.08, color='#2563eb', zorder=4)
            m['arrow'], m['label'] = self._make_dt_annotation(m, len(self.dt_measurements))

            self.dt_measurements.append(m)
            idx = len(self.dt_measurements)
            self.dt_tree.insert("", tk.END, iid=str(idx - 1), values=(
                idx, f"{t1:.4f}", f"{t2:.4f}", f"{dt:.4f}"))

            self.mode_label.config(
                text=f"Δt = {dt:.4f} s  |  Click again for next pair or 「Done」",
                foreground="#2563eb")
            self.canvas.draw_idle()

    # ═══════════════════════════════════════════════════════════════════════
    # Drag handling
    # ═══════════════════════════════════════════════════════════════════════
    def _hit_test_annotation(self, x, y):
        if not self.ax:
            return None
        x_range = self.ax.get_xlim()[1] - self.ax.get_xlim()[0]
        y_range = self.ax.get_ylim()[1] - self.ax.get_ylim()[0]
        radius = max(x_range, y_range) * 0.03

        best = None
        best_dist = float('inf')
        for ann_data in self.annotations:
            d_tip = (x - ann_data['time'])**2 + (y - ann_data['current'])**2
            if d_tip < radius**2 and d_tip < best_dist:
                best = (ann_data, 'tip')
                best_dist = d_tip
            d_text = (x - ann_data['text_x'])**2 + (y - ann_data['text_y'])**2
            if d_text < radius**2 and d_text < best_dist:
                best = (ann_data, 'text')
                best_dist = d_text
        return best

    def _on_motion(self, event):
        if self._drag_ann is None:
            if event.inaxes == self.ax and event.xdata and event.ydata:
                hit = self._hit_test_annotation(event.xdata, event.ydata)
                self.canvas.get_tk_widget().config(cursor='hand2' if hit else '')
            return

        if event.xdata is None or event.ydata is None:
            return

        dx = event.xdata - self._drag_press[0]
        dy = event.ydata - self._drag_press[1]
        arrow = self._drag_ann['arrow']

        if self._drag_target == 'tip':
            arrow.xy = (self._drag_orig_tip[0] + dx, self._drag_orig_tip[1] + dy)
            arrow.set_x(self._drag_orig_text[0] + dx)
            arrow.set_y(self._drag_orig_text[1] + dy)
        else:
            arrow.set_x(self._drag_orig_text[0] + dx)
            arrow.set_y(self._drag_orig_text[1] + dy)

        self.canvas.draw_idle()

    def _on_release(self, event):
        if self._drag_ann is None:
            return

        arrow = self._drag_ann['arrow']
        self._drag_ann['time'] = arrow.xy[0]
        self._drag_ann['current'] = arrow.xy[1]
        pos = arrow.get_position()
        self._drag_ann['text_x'] = pos[0]
        self._drag_ann['text_y'] = pos[1]

        self.annotation_tree.item(str(self._drag_ann['id']), values=(
            self._drag_ann['id'] + 1,
            f"{self._drag_ann['time']:.2f}",
            self._drag_ann['label'],
        ))

        self.canvas.get_tk_widget().config(cursor='')
        self._drag_ann = None
        self._drag_target = None
        self._drag_press = None
        self._drag_orig_tip = None
        self._drag_orig_text = None
        self.canvas.draw_idle()

    # ═══════════════════════════════════════════════════════════════════════
    # Add annotation
    # ═══════════════════════════════════════════════════════════════════════
    def _add_annotation(self, time_val, current_val, label):
        ann_id = self._next_annotation_id
        self._next_annotation_id += 1

        y_range = self.ax.get_ylim()
        y_offset = (y_range[1] - y_range[0]) * 0.18

        color = CB_COLORS[self._color_idx % len(CB_COLORS)]
        self._color_idx += 1

        ann_data = {
            'id': ann_id,
            'time': time_val, 'current': current_val,
            'text_x': time_val, 'text_y': current_val + y_offset,
            'label': label, 'color': color, 'arrow': None,
        }
        ann_data['arrow'] = self._make_annotation_artist(ann_data)
        self.annotations.append(ann_data)

        self.annotation_tree.insert("", tk.END, iid=str(ann_id), values=(
            ann_id + 1, f"{time_val:.2f}", label))

        self.canvas.draw()

    # ═══════════════════════════════════════════════════════════════════════
    # Annotation management
    # ═══════════════════════════════════════════════════════════════════════
    def on_annotation_double_click(self, event):
        self.edit_selected_annotation()

    def on_annotation_delete(self, event):
        self.delete_selected_annotation()

    def edit_selected_annotation(self):
        sel = self.annotation_tree.selection()
        if not sel:
            messagebox.showinfo("No Selection", "Select an annotation to edit.")
            return
        ann = self._find_annotation(int(sel[0]))
        if ann is None:
            return
        new_label = simpledialog.askstring(
            "Edit Label", f"New label for t = {ann['time']:.2f} s:",
            initialvalue=ann['label'], parent=self.root)
        if not new_label or not new_label.strip():
            return
        ann['label'] = new_label.strip()
        ann['arrow'].set_text(new_label.strip())
        self.annotation_tree.item(sel[0], values=(
            ann['id'] + 1, f"{ann['time']:.2f}", new_label.strip()))
        self.canvas.draw()

    def delete_selected_annotation(self):
        sel = self.annotation_tree.selection()
        if not sel:
            return
        ann = self._find_annotation(int(sel[0]))
        if ann is None:
            return
        ann['arrow'].remove()
        self.annotations.remove(ann)
        self.annotation_tree.delete(sel[0])
        self.canvas.draw()

    def clear_all_annotations(self):
        if not self.annotations:
            return
        if not messagebox.askyesno("Confirm", "Remove all annotation labels?"):
            return
        self._clear_all_annotations()
        for item in self.annotation_tree.get_children():
            self.annotation_tree.delete(item)
        self.canvas.draw()

    def _clear_all_annotations(self):
        for ann in self.annotations:
            ann['arrow'].remove()
        self.annotations.clear()

    def _find_annotation(self, ann_id):
        for ann in self.annotations:
            if ann['id'] == ann_id:
                return ann
        return None

    # ═══════════════════════════════════════════════════════════════════════
    # Δt measurement management
    # ═══════════════════════════════════════════════════════════════════════
    def delete_selected_measurement(self, event=None):
        sel = self.dt_tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if idx >= len(self.dt_measurements):
            return
        m = self.dt_measurements[idx]
        for key in ('vline1', 'vline2', 'span', 'arrow', 'label'):
            if m.get(key):
                m[key].remove()
        self.dt_measurements.pop(idx)
        # Refresh tree
        for item in self.dt_tree.get_children():
            self.dt_tree.delete(item)
        for i, m in enumerate(self.dt_measurements):
            self.dt_tree.insert("", tk.END, iid=str(i), values=(
                i + 1, f"{m['t1']:.4f}", f"{m['t2']:.4f}", f"{m['dt']:.4f}"))
        self.canvas.draw()

    def clear_all_measurements(self):
        if not self.dt_measurements:
            return
        if not messagebox.askyesno("Confirm", "Remove all Δt measurements?"):
            return
        self._clear_all_measurements()
        for item in self.dt_tree.get_children():
            self.dt_tree.delete(item)
        self.canvas.draw()

    def _clear_all_measurements(self):
        for m in self.dt_measurements:
            for key in ('vline1', 'vline2', 'span', 'arrow', 'label'):
                if m.get(key):
                    m[key].remove()
        self.dt_measurements.clear()

    # ═══════════════════════════════════════════════════════════════════════
    # Font size
    # ═══════════════════════════════════════════════════════════════════════
    def _on_font_size_change(self, value=None):
        size = int(float(value)) if value else self.font_size_var.get()
        self.font_size_var.set(size)
        self.font_size_label.config(text=str(size))

        FONT['annotation'] = size
        FONT['axis_label'] = size
        FONT['tick_label'] = max(6, size - 4)
        FONT['legend'] = max(5, size - 6)

        self._redraw_if_data()

    def refresh_fonts(self):
        self.font_size_var.set(FONT['annotation'])
        self.font_size_label.config(text=str(FONT['annotation']))
        self._redraw_if_data()

    def _redraw_if_data(self):
        if self.file_data:
            self.plot_curves()
        else:
            self._show_placeholder()

    # ═══════════════════════════════════════════════════════════════════════
    # Export
    # ═══════════════════════════════════════════════════════════════════════
    def export_figure(self):
        directory = self.directory_path.get() or os.path.expanduser("~")
        file_path = filedialog.asksaveasfilename(
            initialdir=directory, defaultextension=".pdf",
            filetypes=[("PDF + PNG (both)", "*.pdf")],
            title="Export Annotated Figure")
        if not file_path:
            return
        base = file_path.rsplit('.', 1)[0]
        paths = save_for_publication(self.fig, base)
        messagebox.showinfo("Export Done",
                           f"Figures saved:\n  {paths[0]}\n  {paths[1]}")

    def export_annotations_csv(self):
        if not self.annotations:
            messagebox.showwarning("No Data", "No annotations to export.")
            return
        directory = self.directory_path.get() or os.path.expanduser("~")
        file_path = filedialog.asksaveasfilename(
            initialdir=directory, defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")], title="Export Annotations")
        if not file_path:
            return
        rows = [{'#': a['id'] + 1, 'Time_s': round(a['time'], 4),
                  'Current_A': f"{a['current']:.6e}",
                  'Substance': a['label']} for a in self.annotations]
        pd.DataFrame(rows).to_csv(file_path, index=False, encoding='utf-8-sig')
        messagebox.showinfo("Export Done", f"Annotations saved to:\n{file_path}")

    def export_dt_csv(self):
        if not self.dt_measurements:
            messagebox.showwarning("No Data", "No Δt measurements to export.")
            return
        directory = self.directory_path.get() or os.path.expanduser("~")
        file_path = filedialog.asksaveasfilename(
            initialdir=directory, defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")], title="Export Δt Measurements")
        if not file_path:
            return
        rows = [{'#': i + 1, 't1_s': round(m['t1'], 4),
                  't2_s': round(m['t2'], 4),
                  'dt_s': round(m['dt'], 4)} for i, m in enumerate(self.dt_measurements)]
        pd.DataFrame(rows).to_csv(file_path, index=False, encoding='utf-8-sig')
        messagebox.showinfo("Export Done", f"Δt measurements saved to:\n{file_path}")


def main():
    try:
        import ttkbootstrap as _tb
        root = _tb.Window(themename="cosmo")
    except ImportError:
        root = tk.Tk()
    InterferenceAnnotationApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
