# IT衰减 — 多天计时电流稳定性
# 加载每日IT文件，归一化到第1天，拟合I(t) = I0*exp(-k*t)

import os
import re
import glob
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.widgets import SpanSelector
from scipy.optimize import curve_fit

from shared_config import FONT
from pub_style import (apply_pub_style, style_legend, finalize_figure,
                        save_for_publication, get_cb_cycle, CB_COLORS)


def read_it_data(file_path):
    encodings = ['utf-8-sig', 'utf-8', 'gbk', 'gb2312', 'gb18030', 'latin-1', 'cp1252']
    for enc in encodings:
        try:
            with open(file_path, 'r', encoding=enc) as f:
                lines = f.readlines()
            start = -1
            for idx, line in enumerate(lines):
                low = line.lower()
                if 'time' in low and 'current' in low:
                    start = idx; break
                if idx > 5 and line.strip():
                    parts = [p.strip() for p in line.replace('\t', ',').split(',')]
                    if len(parts) >= 2:
                        try:
                            float(parts[0]); float(parts[1])
                            start = idx; break
                        except ValueError:
                            pass
            if start == -1:
                for idx, line in enumerate(lines):
                    if line.strip() and (line.strip()[0].isdigit() or line.strip()[0] == '-'):
                        start = idx; break
            if start == -1:
                start = 0
            ts, cs = [], []
            for line in lines[start:]:
                line = line.strip()
                if not line or line[0] in '#/':
                    continue
                for sep in [',', ';', '\t', ' ']:
                    parts = [p.strip() for p in line.split(sep) if p.strip()]
                    if len(parts) >= 2:
                        try:
                            ts.append(float(parts[0])); cs.append(float(parts[1])); break
                        except ValueError:
                            pass
            if ts:
                return pd.DataFrame({'Time/sec': ts, 'Current/A': cs})
        except (UnicodeDecodeError, Exception):
            continue
    return None


def extract_day_number(filename):
    # "day1", "d03", "第5天", "2024-05-01"
    name = os.path.splitext(filename)[0]
    for pat in [r'day[_\s]*(\d+)', r'[dD](\d+)', r'第[_\s]*(\d+)天']:
        m = re.search(pat, name)
        if m:
            return int(m.group(1)), int(m.group(1))
    m = re.search(r'(\d{4})[-_](\d{1,2})[-_](\d{1,2})', name)
    if m:
        from datetime import date
        d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return None, d.toordinal()
    m = re.search(r'(\d+)$', name)
    if m:
        return int(m.group(1)), int(m.group(1))
    return None, 999999


def sort_files_by_day(file_paths):
    entries = []
    dates_found = False
    for fp in file_paths:
        fname = os.path.splitext(os.path.basename(fp))[0]
        day_num, sort_key = extract_day_number(fname)
        entries.append((fp, fname, day_num, sort_key))
        if day_num is None:
            dates_found = True
    entries.sort(key=lambda x: x[3])
    result = []
    for i, (fp, fname, day_num, sort_key) in enumerate(entries):
        if day_num is None:
            day_num = i + 1
        result.append((fp, fname, day_num))
    return result


def calculate_interval_mean(df, t_start, t_end):
    mask = (df['Time/sec'] >= t_start) & (df['Time/sec'] <= t_end)
    data = df.loc[mask, 'Current/A'].values
    return float(np.mean(data)) if len(data) >= 2 else None


def exp_decay(t, I0, k):
    return I0 * np.exp(-k * t)


def fit_decay(days, norm_values):
    # 边界: I0在[0,200], k在[1e-6, 1.0]
    # 经验值 — 防止稀疏数据发散
    days = np.array(days, dtype=float)
    vals = np.array(norm_values, dtype=float)
    try:
        popt, pcov = curve_fit(exp_decay, days, vals,
                               p0=[100.0, 0.05],
                               bounds=([0, 1e-6], [200, 1.0]),
                               maxfev=10000)
        I0, k = popt
        perr = np.sqrt(np.diag(pcov))
        fitted = exp_decay(days, I0, k)
        ss_res = np.sum((vals - fitted) ** 2)
        ss_tot = np.sum((vals - np.mean(vals)) ** 2)
        r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0
        t_half = np.log(2) / k if k > 0 else float('inf')
        remaining = exp_decay(days[-1], I0, k)
        return {
            'I0': I0, 'I0_err': perr[0],
            'k': k, 'k_err': perr[1],
            't_half': t_half, 'r2': r2,
            'fitted': fitted, 'remaining_pct': remaining,
            'last_day': days[-1],
        }
    except Exception as e:
        
        return None


class ITDecayApp:
    def __init__(self, root):
        self.root = root
        self.root.title("IT衰减分析 — 多天稳定性测试")
        self.root.geometry("1180x920")
        try:
            self.root.iconbitmap(default='')
        except Exception:
            pass

        self.directory_path = tk.StringVar()
        self._selected_dir = os.path.expanduser("~")
        self.t_start_var = tk.StringVar(value="")
        self.t_end_var = tk.StringVar(value="")

        self.day_data = {}
        self.day_order = []
        self.span_start = None
        self.span_end = None
        self.span_patch = None
        self.span_selector = None
        self._confirmed = False
        self._decay_results = None

        self._build_ui()

    def _build_ui(self):
        main = ttk.Frame(self.root, padding="12")
        main.pack(fill=tk.BOTH, expand=True)

        ttk.Label(main, text="IT衰减分析 — 多天稳定性测试",
                  font=("Microsoft YaHei", 14, "bold")).grid(
            row=0, column=0, columnspan=5, pady=(0, 8), sticky='w')

        ttk.Label(main, text="目录:").grid(row=1, column=0, sticky='w', padx=(0, 5))
        ttk.Entry(main, textvariable=self.directory_path, width=55).grid(
            row=1, column=1, columnspan=2, sticky='ew', padx=(0, 8))
        ttk.Button(main, text="选择文件", command=self._browse).grid(
            row=1, column=3, sticky='w')
        self.file_info = ttk.Label(main, text="未加载文件", foreground="gray")
        self.file_info.grid(row=1, column=4, sticky='w', padx=(10, 0))

        ttk.Separator(main, orient='horizontal').grid(
            row=2, column=0, columnspan=5, sticky='ew', pady=10)

        ttk.Label(main, text="区间:").grid(row=3, column=0, sticky='w', padx=(0, 5))
        ctrl = ttk.Frame(main)
        ctrl.grid(row=3, column=1, columnspan=4, sticky='w')

        ttk.Label(ctrl, text="起始").pack(side='left')
        ttk.Entry(ctrl, textvariable=self.t_start_var, width=10).pack(side='left', padx=(3, 12))
        ttk.Label(ctrl, text="~").pack(side='left')
        ttk.Label(ctrl, text="结束").pack(side='left', padx=(12, 0))
        ttk.Entry(ctrl, textvariable=self.t_end_var, width=10).pack(side='left', padx=(3, 12))
        ttk.Label(ctrl, text="s", foreground="gray").pack(side='left')

        self.confirm_btn = ttk.Button(ctrl, text="确认分析", command=self._confirm)
        self.confirm_btn.pack(side='left', padx=(16, 6))
        ttk.Button(ctrl, text="清除", command=self._clear).pack(side='left', padx=(2, 0))
        self.interval_status = ttk.Label(ctrl, text="  未选择区间", foreground="gray",
                                         font=("Microsoft YaHei", 8))
        self.interval_status.pack(side='left', padx=(12, 0))

        ttk.Label(main, text="在上方图中拖拽选择稳态区间，然后点击「确认分析」",
                  foreground="gray", font=("Microsoft YaHei", 8)).grid(
            row=4, column=1, columnspan=3, sticky='w', pady=(3, 6))

        self.fig, (self.ax_curves, self.ax_decay) = plt.subplots(
            2, 1, figsize=(9.5, 5.8), dpi=100,
            gridspec_kw={'height_ratios': [1.0, 0.9], 'hspace': 0.38})
        self.canvas = FigureCanvasTkAgg(self.fig, master=main)
        self.canvas.get_tk_widget().grid(row=5, column=0, columnspan=5, sticky='nsew', pady=(0, 8))

        toolbar_frame = ttk.Frame(main)
        toolbar_frame.grid(row=6, column=0, columnspan=5, sticky='ew')
        self.toolbar = NavigationToolbar2Tk(self.canvas, toolbar_frame)
        self.toolbar.update()

        ttk.Separator(main, orient='horizontal').grid(
            row=7, column=0, columnspan=5, sticky='ew', pady=10)

        th = ttk.Frame(main)
        th.grid(row=8, column=0, columnspan=5, sticky='ew')
        ttk.Label(th, text="每日结果", font=("Microsoft YaHei", 11, "bold")).pack(side='left')
        ttk.Label(th, text="  X轴标签:", font=("Microsoft YaHei", 9)).pack(side='left', padx=(16, 4))
        self.xlabel_var = tk.StringVar(value="")
        xlabel_entry = ttk.Entry(th, textvariable=self.xlabel_var, width=16,
                                  font=("Microsoft YaHei", 9))
        xlabel_entry.pack(side='left', padx=(0, 8))
        xlabel_entry.bind('<Return>', lambda e: self._refresh_plots())
        xlabel_entry.bind('<FocusOut>', lambda e: self._refresh_plots())
        ttk.Button(th, text="导出CSV", command=self._export_csv).pack(side='right', padx=(5, 0))
        ttk.Button(th, text="导出图片", command=self._export_fig).pack(side='right', padx=(5, 0))

        columns = ("天数", "文件", "平均电流 (A)", "归一化 (%)")
        self.tree = ttk.Treeview(main, columns=columns, show="headings", height=8)
        for col, w in zip(columns, [60, 220, 140, 120]):
            self.tree.heading(col, text=col)
            self.tree.column(col, width=w, anchor='center')
        self.tree.column("文件", width=220, anchor='w')
        self.tree.grid(row=9, column=0, columnspan=5, sticky='nsew', pady=(0, 8))

        tree_scroll = ttk.Scrollbar(main, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=tree_scroll.set)
        tree_scroll.grid(row=9, column=5, sticky='ns')

        self.fit_frame = ttk.LabelFrame(main, text="衰减拟合结果", padding=10)
        self.fit_frame.grid(row=10, column=0, columnspan=5, sticky='ew', pady=(0, 8))
        self.fit_text = tk.Text(self.fit_frame, height=5, width=90, font=("Consolas", 9),
                                wrap='none', bg="#f8f9fa", relief='flat', padx=8, pady=6,
                                state='disabled')
        self.fit_text.pack(fill='x', expand=True)

        ttk.Button(main, text="退出", command=self.root.quit).grid(
            row=11, column=0, columnspan=5, pady=(4, 0))

        main.columnconfigure(1, weight=1)
        main.rowconfigure(5, weight=1)
        main.rowconfigure(9, weight=1)

    def _browse(self):
        files = filedialog.askopenfilenames(
            title="选择IT衰减数据文件",
            filetypes=[("数据文件", "*.txt *.csv *.dat"), ("所有文件", "*.*")])
        if not files:
            return
        self._selected_dir = os.path.dirname(files[0])
        self.directory_path.set(f"已选择 {len(files)} 个文件")
        self._load_files(files)

    def _load_files(self, files):
        if not files:
            self.file_info.config(text="未找到数据文件", foreground="red")
            return
        sorted_entries = sort_files_by_day(files)
        self.day_data.clear()
        self.day_order.clear()
        for fp, fname, day_num in sorted_entries:
            df = read_it_data(fp)
            if df is not None and len(df) > 0:
                self.day_data[day_num] = {'filename': fname, 'df': df, 'mean': None}
        self.day_order = sorted(self.day_data.keys())
        count = len(self.day_order)
        if count > 0:
            days_str = ', '.join(str(d) for d in self.day_order)
            if len(days_str) > 40:
                days_str = f"Day {self.day_order[0]} – {self.day_order[-1]} ({count} 个文件)"
            else:
                days_str = f"Day {days_str} ({count} 个文件)"
        else:
            days_str = "无有效数据"
        self.file_info.config(text=days_str, foreground="#16a34a" if count > 0 else "red")
        self._clear()
        self._plot_curves()

    def _plot_curves(self):
        self.ax_curves.clear()
        self.ax_decay.clear()
        if not self.day_data:
            self.canvas.draw()
            return
        colors = get_cb_cycle(max(len(self.day_order), 1))
        all_times = []
        for i, day in enumerate(self.day_order):
            df = self.day_data[day]['df']
            self.ax_curves.plot(df['Time/sec'], df['Current/A'],
                               color=colors[i], linewidth=0.7, alpha=0.85,
                               label=f"Day {day}")
            all_times.extend(df['Time/sec'].values)
        self.ax_curves.set_xlabel("时间 (s)")
        self.ax_curves.set_ylabel("电流 (A)")
        apply_pub_style(self.ax_curves)
        style_legend(self.ax_curves, loc='best', ncol=2)
        if all_times:
            pad = (max(all_times) - min(all_times)) * 0.03
            self.ax_curves.set_xlim(min(all_times) - pad, max(all_times) + pad)

        xlabel = self.xlabel_var.get().strip() or "天数"
        self.ax_decay.set_xlabel(xlabel)
        self.ax_decay.set_ylabel("归一化电流 (%)")
        apply_pub_style(self.ax_decay)
        self.ax_decay.text(0.5, 0.5, "选择区间并确认后显示衰减曲线",
                          transform=self.ax_decay.transAxes, ha='center', va='center',
                          fontsize=FONT['legend'], color='gray', fontstyle='italic')
        self.ax_decay.set_ylim(0, 110)
        self.fig.tight_layout(pad=0.8)
        self.canvas.draw()

        if self.span_selector is not None:
            try:
                self.span_selector.disconnect()
            except Exception:
                pass
        self.span_selector = SpanSelector(
            self.ax_curves, self._on_span, 'horizontal',
            useblit=True, interactive=True,
            props=dict(alpha=0.22, facecolor='#f0c040'))

    def _on_span(self, xmin, xmax):
        self._confirmed = False
        self.span_start = xmin
        self.span_end = xmax
        self.t_start_var.set(f"{xmin:.2f}")
        self.t_end_var.set(f"{xmax:.2f}")
        if self.span_patch:
            self.span_patch.remove()
        self.span_patch = self.ax_curves.axvspan(xmin, xmax, alpha=0.2, color='#f0c040')
        self.canvas.draw()
        self.interval_status.config(
            text=f"  已选: {xmin:.2f} – {xmax:.2f} s  |  点击「确认分析」",
            foreground="#d97706")

    def _confirm(self):
        t_start_str = self.t_start_var.get().strip()
        t_end_str = self.t_end_var.get().strip()
        if not t_start_str or not t_end_str:
            messagebox.showwarning("提示", "请先在图中拖拽选择区间")
            return
        try:
            t_start = float(t_start_str)
            t_end = float(t_end_str)
        except ValueError:
            messagebox.showwarning("提示", "时间值必须为数字")
            return
        if t_start >= t_end:
            messagebox.showwarning("提示", "起始时间必须小于结束时间")
            return
        self.span_start = t_start
        self.span_end = t_end
        self._confirmed = True
        if self.span_patch:
            self.span_patch.remove()
        self.span_patch = self.ax_curves.axvspan(t_start, t_end, alpha=0.22, color='#16a34a')
        self.interval_status.config(text=f"  已确认: {t_start:.2f} – {t_end:.2f} s", foreground="#16a34a")
        self._compute(t_start, t_end)
        self._plot_decay()

    def _compute(self, t_start, t_end):
        for item in self.tree.get_children():
            self.tree.delete(item)
        for day in self.day_order:
            self.day_data[day]['mean'] = calculate_interval_mean(self.day_data[day]['df'], t_start, t_end)
        day1_mean = self.day_data[self.day_order[0]]['mean']
        if day1_mean is None or day1_mean == 0:
            messagebox.showerror("错误", "第1天在所选区间内无有效数据")
            return
        for day in self.day_order:
            info = self.day_data[day]
            info['norm_pct'] = (info['mean'] / day1_mean) * 100.0 if info['mean'] is not None else None
        for day in self.day_order:
            info = self.day_data[day]
            mean_str = f"{info['mean']:.4e}" if info['mean'] is not None else "N/A"
            norm_str = f"{info['norm_pct']:.2f}%" if info.get('norm_pct') is not None else "N/A"
            self.tree.insert("", tk.END, values=(f"Day {day}", info['filename'], mean_str, norm_str))

    def _plot_decay(self):
        self.ax_decay.clear()
        days, norms = [], []
        for day in self.day_order:
            info = self.day_data[day]
            if info.get('norm_pct') is not None:
                days.append(day)
                norms.append(info['norm_pct'])
        if len(days) < 2:
            self.ax_decay.text(0.5, 0.5, "需要至少2天数据",
                              transform=self.ax_decay.transAxes, ha='center', va='center',
                              fontsize=FONT['ui_normal'], color='gray', fontstyle='italic')
            self.canvas.draw()
            return
        days_arr = np.array(days, dtype=float)
        norms_arr = np.array(norms)
        self.ax_decay.scatter(days_arr, norms_arr, color=CB_COLORS[0],
                             s=35, zorder=4, edgecolors='white', linewidth=0.5, label='实测值')
        fit_result = fit_decay(days_arr, norms_arr)
        if fit_result:
            self._decay_results = fit_result
            t_fine = np.linspace(days_arr[0], days_arr[-1], 200)
            i_fine = exp_decay(t_fine, fit_result['I0'], fit_result['k'])
            self.ax_decay.plot(t_fine, i_fine, color=CB_COLORS[1],
                              linewidth=1.2, alpha=0.85, label='指数拟合')
            self.ax_decay.axhline(y=80, color='#999999', linewidth=0.5, linestyle=':', alpha=0.7)
            self.ax_decay.text(days_arr[-1] * 0.98, 80.5, '80%',
                              fontsize=FONT['legend'], color='#999999', ha='right')
            lines = [
                f"I(t) = I₀ · exp(−k · t)",
                f"",
                f"I₀ = {fit_result['I0']:.2f} ± {fit_result['I0_err']:.2f} %",
                f"k  = {fit_result['k']:.4f} ± {fit_result['k_err']:.4f} day⁻¹",
                f"t½ = {fit_result['t_half']:.2f} 天",
                f"R² = {fit_result['r2']:.4f}",
                f"",
                f"第{fit_result['last_day']:.0f}天后剩余: {fit_result['remaining_pct']:.1f}%",
            ]
            if fit_result['r2'] > 0.95:
                lines.append("  ✓ 拟合良好 (R² > 0.95)")
            elif fit_result['r2'] > 0.85:
                lines.append("  ~ 拟合一般 (R² > 0.85)")
            else:
                lines.append("  ⚠ 拟合较差 — 衰减可能不是简单指数")
            self._set_fit_text("\n".join(lines))
        else:
            self._decay_results = None
            self.ax_decay.text(0.5, 0.5, "拟合失败",
                              transform=self.ax_decay.transAxes, ha='center', va='center',
                              fontsize=FONT['ui_normal'], color='red')
            self._set_fit_text("拟合失败 — 检查数据质量")
        xlabel = self.xlabel_var.get().strip() or "天数"
        self.ax_decay.set_xlabel(xlabel)
        self.ax_decay.set_ylabel("归一化电流 (%)")
        apply_pub_style(self.ax_decay)
        style_legend(self.ax_decay, loc='upper right')
        self.ax_decay.set_ylim(0, 115)
        self.ax_decay.set_xlim(min(days_arr) - 0.5, max(days_arr) + 0.5)
        self.fig.tight_layout(pad=0.8)
        self.canvas.draw()

    def _clear(self):
        self._confirmed = False
        self._decay_results = None
        self.span_start = None
        self.span_end = None
        self.t_start_var.set("")
        self.t_end_var.set("")
        if self.span_patch:
            self.span_patch.remove()
            self.span_patch = None
        for item in self.tree.get_children():
            self.tree.delete(item)
        self._set_fit_text("选择目录 → 拖拽选择区间 → 点击「确认分析」")
        self.interval_status.config(text="  未选择区间", foreground="gray")
        for day in self.day_order:
            self.day_data[day]['mean'] = None
            self.day_data[day].pop('norm_pct', None)
        self.ax_decay.clear()
        xlabel = self.xlabel_var.get().strip() or "天数"
        self.ax_decay.set_xlabel(xlabel)
        self.ax_decay.set_ylabel("归一化电流 (%)")
        apply_pub_style(self.ax_decay)
        self.ax_decay.text(0.5, 0.5, "选择区间并确认后显示衰减曲线",
                          transform=self.ax_decay.transAxes, ha='center', va='center',
                          fontsize=FONT['legend'], color='gray', fontstyle='italic')
        self.ax_decay.set_ylim(0, 110)
        self.canvas.draw()

    def _set_fit_text(self, text):
        self.fit_text.config(state='normal')
        self.fit_text.delete("1.0", tk.END)
        self.fit_text.insert("1.0", text)
        self.fit_text.config(state='disabled')

    def _refresh_plots(self):
        if self.day_data:
            self._plot_curves()
            if hasattr(self, '_last_fit') and self._last_fit:
                self._plot_decay()

    def _export_csv(self):
        if not self._confirmed or not any(
                self.day_data[d].get('norm_pct') is not None for d in self.day_order):
            messagebox.showwarning("提示", "请先确认区间")
            return
        file_path = filedialog.asksaveasfilename(
            initialdir=self._selected_dir, defaultextension=".csv",
            filetypes=[("CSV文件", "*.csv")], title="导出衰减结果")
        if not file_path:
            return
        rows = []
        for day in self.day_order:
            info = self.day_data[day]
            rows.append({'天数': day, '文件': info['filename'],
                        '平均电流_A': info['mean'], '归一化_pct': info.get('norm_pct')})
        with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
            f.write(f"# IT衰减分析\n")
            f.write(f"# 区间: {self.span_start:.2f} – {self.span_end:.2f} s\n")
            if self._decay_results:
                r = self._decay_results
                f.write(f"# I0: {r['I0']:.2f} ± {r['I0_err']:.2f} %\n")
                f.write(f"# k: {r['k']:.4f} ± {r['k_err']:.4f} day⁻¹\n")
                f.write(f"# t½: {r['t_half']:.2f} 天\n")
                f.write(f"# R²: {r['r2']:.4f}\n")
            f.write(f"# 文件数: {len(rows)}\n#\n")
        pd.DataFrame(rows).to_csv(file_path, mode='a', index=False, encoding='utf-8-sig')
        messagebox.showinfo("完成", f"已保存:\n{file_path}")

    def _export_fig(self):
        file_path = filedialog.asksaveasfilename(
            initialdir=self._selected_dir, defaultextension=".pdf",
            filetypes=[("PDF + PNG", "*.pdf")], title="导出图片")
        if not file_path:
            return
        paths = save_for_publication(self.fig, file_path.rsplit('.', 1)[0])
        messagebox.showinfo("完成", f"已保存:\n  {paths[0]}\n  {paths[1]}")


def main():
    try:
        import ttkbootstrap as _tb
        root = _tb.Window(themename="cosmo")
    except ImportError:
        root = tk.Tk()
    ITDecayApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
