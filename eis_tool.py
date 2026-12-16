import os
import glob
import pandas as pd
import matplotlib.pyplot as plt
import numpy as np
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import unicodedata

from shared_config import FONT
from pub_style import (apply_pub_style, style_legend,
                        finalize_figure, save_for_publication, get_cb_cycle,
                        FIG_SINGLE_SQUARE, FIG_DOUBLE_TALL)


def sanitize_text(text):
    if not isinstance(text, str):
        return str(text)
    s = ''.join(c for c in text if unicodedata.category(c)[0] != 'C')
    return s.replace('\r', '').replace('\n', ' ').strip()


def read_impedance_data(file_path):
    fname = os.path.basename(file_path)
    encodings = ['utf-8', 'utf-8-sig', 'gbk', 'gb2312', 'gb18030', 'latin-1', 'cp1252']

    for enc in encodings:
        try:
            with open(file_path, 'r', encoding=enc, errors='replace') as f:
                lines = f.readlines()

            data_start = -1
            for idx, line in enumerate(lines):
                line = sanitize_text(line)
                low = line.lower()
                # header: freq + impedance columns
                if ('freq' in low or '频率' in line) and \
                   ("z'" in line or 'z"' in line or 'zreal' in low or 'zimag' in low or '阻抗' in line):
                    data_start = idx
                    break
                # numeric line
                if idx > 5 and line.strip():
                    parts = line.replace(',', '.').split()
                    if parts:
                        t = parts[0].replace('.', '').replace('E-', '').replace('e-', '').replace('E+', '').replace('e+', '').lstrip('-')
                        if t.isdigit():
                            data_start = idx
                            break

            if data_start == -1:
                data_start = 0

            rows = []
            for line in lines[data_start:]:
                line = sanitize_text(line)
                if not line or line[0] in '#*':
                    continue
                for sep in [',', ';', '\t']:
                    parts = line.split(sep)
                    if len(parts) < 2:
                        continue
                    vals = []
                    for p in parts[:5]:
                        p = p.strip().replace(' ', '').replace('\t', '').replace(',', '.')
                        p = ''.join(c for c in p.upper() if c in '0123456789.-E')
                        if p and p not in ('-', '.', '-.', '.E', '-E'):
                            try:
                                vals.append(float(p))
                            except ValueError:
                                break
                    if len(vals) >= 2:
                        rows.append(vals)
                        break

            if not rows:
                continue

            ncols = len(rows[0])
            col_map = {
                5: ['Freq_Hz', 'Zr_ohm', 'Zi_ohm', 'Z_mag_ohm', 'Phase_deg'],
                4: ['Freq_Hz', 'Zr_ohm', 'Zi_ohm', 'Z_mag_ohm'],
                3: ['Freq_Hz', 'Zr_ohm', 'Zi_ohm'],
                2: ['Freq_Hz', 'Zr_ohm'],
            }
            cols = col_map.get(ncols, [f'Col_{i}' for i in range(ncols)])
            return pd.DataFrame(rows, columns=cols)

        except (UnicodeDecodeError, Exception):
            continue

    return None


def round_to_100(value):
    if value <= 0:
        return 100
    return np.ceil(value / 100) * 100


def calc_axis_range(x_max, y_max, target=5):
    # Nyquist needs equal aspect → shared axis range
    if x_max <= 0 and y_max <= 0:
        return 100, 20, np.arange(0, 120, 20)

    vmax = max(x_max, y_max)
    r = round_to_100(vmax)
    r = round_to_100(r * 1.05)
    step = round_to_100(r / target)

    nt = int(r / step) + 1
    while nt < 4 and step > 100:
        step = round_to_100(step / 2)
        nt = int(r / step) + 1
    while nt > 6:
        step = round_to_100(step * 2)
        nt = int(r / step) + 1

    r = np.ceil(r / step) * step
    ticks = np.arange(0, r + step, step)
    return r, step, ticks[ticks <= r]


def fmt_ticks(ticks, step):
    if step >= 1:
        return [f"{int(t)}" for t in ticks]
    if step >= 0.1:
        return [f"{t:.1f}" for t in ticks]
    if step >= 0.01:
        return [f"{t:.2f}" for t in ticks]
    return [f"{t:.3f}" for t in ticks]


def plot_impedance_analysis(directory_path):
    txt_files = glob.glob(os.path.join(directory_path, "*.txt"))
    if not txt_files:
        return False

    dir_name = os.path.basename(directory_path.rstrip('/\\')) or os.path.basename(os.path.dirname(directory_path))
    colors = get_cb_cycle(len(txt_files))

    all_zr, all_zi = [], []
    all_freq, all_zmag, all_phase = [], [], []
    runs = []
    ok = 0

    for i, fpath in enumerate(txt_files):
        df = read_impedance_data(fpath)
        if df is None or len(df) == 0:
            continue

        # auto-detect columns
        cols = list(df.columns)
        freq_col = zr_col = zi_col = zm_col = ph_col = None

        for c in cols:
            cl = c.lower()
            if 'freq' in cl or 'hz' in cl or '频率' in c:
                freq_col = c; break
        for c in cols:
            cl = c.lower()
            if "z'" in c or 'z_real' in cl or 'zre' in cl or 'real' in cl:
                zr_col = c; break
        for c in cols:
            cl = c.lower()
            if 'z"' in c or 'z_imag' in cl or 'zim' in cl or 'imag' in cl:
                zi_col = c; break
        for c in cols:
            cl = c.lower()
            if '|z|' in cl or 'z_ohm' in cl or 'magnitude' in cl:
                zm_col = c; break
        for c in cols:
            cl = c.lower()
            if 'phase' in cl or 'deg' in cl or '角度' in c:
                ph_col = c; break

        if zr_col is None and len(cols) >= 2:
            zr_col = cols[1]
        if zi_col is None and len(cols) >= 3:
            zi_col = cols[2]
        if freq_col is None:
            freq_col = cols[0]
        if zr_col is None or zi_col is None:
            continue

        zr = df[zr_col].values
        zi = df[zi_col].values
        all_zr.extend(zr)
        all_zi.extend(-zi)

        freq = df[freq_col].values if freq_col else None
        zm = df[zm_col].values if zm_col else None
        ph = df[ph_col].values if ph_col else None
        if freq is not None:
            all_freq.extend(freq)
        if zm is not None:
            all_zmag.extend(zm)
        if ph is not None:
            all_phase.extend(ph)

        runs.append({
            'label': os.path.splitext(os.path.basename(fpath))[0],
            'z_real': zr, 'z_imag': zi,
            'freq': freq, 'z_mag': zm, 'phase': ph,
            'color': colors[i],
        })
        ok += 1

    if ok == 0:
        return False

    # ── Nyquist ──
    fig_n, ax_n = plt.subplots(figsize=FIG_SINGLE_SQUARE)
    for d in runs:
        ax_n.plot(d['z_real'], -d['z_imag'], color=d['color'],
                  marker='o', markersize=3, linewidth=1.0, label=d['label'], alpha=0.9)

    ax_n.set_xlabel("Z' (Ω)")
    ax_n.set_ylabel("−Z'' (Ω)")
    apply_pub_style(ax_n)
    style_legend(ax_n, loc='upper right')

    if all_zr and all_zi:
        r, _, ticks = calc_axis_range(max(all_zr), max(all_zi))
        ax_n.set_xlim(0, r)
        ax_n.set_ylim(0, r)
        ax_n.set_aspect('equal', adjustable='box')
        ax_n.set_xticks(ticks)
        ax_n.set_yticks(ticks)

    finalize_figure(fig_n)
    save_for_publication(fig_n, os.path.join(directory_path, f'Nyquist_plot_{dir_name}'))

    # ── Bode ──
    if all_freq and (all_zmag or all_phase):
        fig_b, (ax_mag, ax_ph) = plt.subplots(2, 1, figsize=FIG_DOUBLE_TALL)
        for d in runs:
            if d['freq'] is not None and d['z_mag'] is not None:
                ax_mag.semilogx(d['freq'], d['z_mag'], color=d['color'],
                               marker='o', markersize=2, linewidth=1.0, label=d['label'])
            if d['freq'] is not None and d['phase'] is not None:
                ax_ph.semilogx(d['freq'], d['phase'], color=d['color'],
                              marker='o', markersize=2, linewidth=1.0, label=d['label'])

        ax_mag.set_xlabel('Frequency (Hz)')
        ax_mag.set_ylabel('|Z| (Ω)')
        ax_ph.set_xlabel('Frequency (Hz)')
        ax_ph.set_ylabel('−Phase (°)')
        apply_pub_style(ax_mag)
        apply_pub_style(ax_ph)
        style_legend(ax_mag, loc='upper right')

        if all_freq and all_zmag:
            ax_mag.set_xlim(min(all_freq)*0.9, max(all_freq)*1.1)
            ax_mag.set_ylim(min(all_zmag)*0.9, max(all_zmag)*1.1)
        if all_freq and all_phase:
            ax_ph.set_xlim(min(all_freq)*0.9, max(all_freq)*1.1)
            ax_ph.set_ylim(min(all_phase)-5, max(all_phase)+5)

        finalize_figure(fig_b, tight=True, pad=0.8)
        save_for_publication(fig_b, os.path.join(directory_path, f'Bode_plot_{dir_name}'))

    plt.show()
    return True


class ImpedanceAnalyzerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("阻抗数据分析器")
        self.root.geometry("750x600")
        try:
            self.root.iconbitmap(default='')
        except Exception:
            pass
        self.root.minsize(650, 500)
        self.directory_path = tk.StringVar()
        self._build_ui()

    def _build_ui(self):
        main = ttk.Frame(self.root, padding="20")
        main.grid(row=0, column=0, sticky='nsew')

        ttk.Label(main, text="阻抗数据分析器",
                  font=("Arial", 16, "bold")).grid(row=0, column=0, columnspan=3, pady=(0, 20))

        ttk.Label(main, text="数据目录:", font=("Arial", 10)).grid(row=1, column=0, sticky='w')
        ttk.Entry(main, textvariable=self.directory_path, width=60).grid(
            row=2, column=0, columnspan=2, sticky='ew', padx=(0, 10))
        ttk.Button(main, text="浏览", command=self._browse).grid(row=2, column=2)

        self.status = ttk.Label(main, text="请选择包含阻抗数据的目录",
                               relief='sunken', anchor='w', padding=5, wraplength=600)
        self.status.grid(row=3, column=0, columnspan=3, sticky='ew', pady=20)

        btn = ttk.Frame(main)
        btn.grid(row=4, column=0, columnspan=3, pady=20)
        ttk.Button(btn, text="分析", command=self._analyze, width=25).pack(side='left', padx=5)
        ttk.Button(btn, text="退出", command=self.root.quit, width=25).pack(side='left', padx=5)

        ttk.Label(main, text=(
            "使用说明:\n"
            "1. 选择包含阻抗数据的目录 (.txt)\n"
            "2. 点击「分析」\n"
            "3. 生成 Nyquist图 (Zr vs Zi) 和 Bode图 (|Z|, Phase vs freq)\n"
            "4. 图表保存为 PDF + PNG (300DPI)\n\n"
            "数据格式: 频率 + Zr + Zi 列，逗号/分号/制表符分隔\n"
            "支持 ZView/Gamry/BioLogic/AutoLab 导出格式"
        ), justify='left', relief='groove', padding=10, wraplength=600).grid(
            row=5, column=0, columnspan=3, pady=20, sticky='ew')

        main.columnconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

    def _browse(self):
        d = filedialog.askdirectory(title="选择阻抗数据目录")
        if d:
            self.directory_path.set(d)
            self.status.config(text=f"已选择: {d}")

    def _analyze(self):
        d = self.directory_path.get()
        if not d or not os.path.exists(d):
            messagebox.showerror("错误", "请选择有效目录")
            return
        try:
            ok = plot_impedance_analysis(d, lambda m: self.status.config(text=m))
            if ok:
                messagebox.showinfo("成功", "分析完成")
        except Exception as e:
            messagebox.showerror("错误", str(e))


if __name__ == "__main__":
    try:
        import ttkbootstrap as _tb
        root = _tb.Window(themename="cosmo")
    except ImportError:
        root = tk.Tk()
    ImpedanceAnalyzerApp(root)
    root.mainloop()
