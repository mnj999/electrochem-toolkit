import os
import glob
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib
import numpy as np
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import traceback
from scipy import stats, signal
import logging
import re
from matplotlib.ticker import ScalarFormatter, FuncFormatter

from shared_config import setup_fonts, FONT
from pub_style import (apply_pub_style, style_legend, add_zero_lines,
                        finalize_figure, save_for_publication, get_cb_cycle,
                        FIG_DOUBLE_TALL, CB_COLORS)

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')

def read_cv_data(file_path):
    fname = os.path.basename(file_path)
    encodings = ['utf-8-sig', 'utf-8', 'gbk', 'gb2312', 'gb18030', 'latin-1', 'cp1252', 'iso-8859-1']

    for enc in encodings:
        try:
            with open(file_path, 'r', encoding=enc) as f:
                lines = f.readlines()

            # find header row: "Potential" + "Current" or first numeric line
            data_start = -1
            for idx, line in enumerate(lines):
                low = line.lower()
                if 'potential' in low and ('current' in low or 'i/' in low):
                    data_start = idx
                    break
                if idx > 5 and line.strip():
                    parts = line.strip().split(',')
                    if len(parts) >= 2:
                        try:
                            float(parts[0]); float(parts[1])
                            data_start = idx
                            break
                        except ValueError:
                            pass

            if data_start == -1:
                for idx, line in enumerate(lines):
                    if line.strip() and (line.strip()[0].isdigit() or line.strip()[0] == '-'):
                        data_start = idx
                        break
            if data_start == -1:
                data_start = 0

            rows = []
            for line in lines[data_start:]:
                line = line.strip()
                if not line or line[0] in '#/':
                    continue
                for sep in [',', ';', '\t', ' ']:
                    parts = [p.strip() for p in line.split(sep) if p.strip()]
                    if len(parts) < 2:
                        continue
                    vals = []
                    for p in parts[:2]:
                        p = p.replace('\n', '').replace('\r', '').replace('\t', '').strip('"').strip("'")
                        try:
                            vals.append(float(p.lower().replace('e+', 'e')))
                        except ValueError:
                            break
                    if len(vals) == 2:
                        rows.append(vals)
                        break

            if not rows:
                continue
            return pd.DataFrame(rows, columns=['Potential/V', 'Current/A'])

        except (UnicodeDecodeError, Exception):
            continue

    logging.error(f"cannot read {fname} with any encoding")
    return None

def extract_last_cycle(df):
    if df is None or len(df) == 0:
        return None

    tol = 0.001  # 1mV tolerance for 0V crossing
    pots = df['Potential/V'].values

    # scan backward to find last 0V crossing
    end_idx = -1
    for i in range(len(pots)-1, -1, -1):
        if abs(pots[i]) <= tol:
            end_idx = i
            break
    if end_idx == -1:
        return df  # no 0V found, return all

    # find previous 0V crossing (cycle start)
    start_idx = end_idx
    for i in range(end_idx-1, -1, -1):
        if abs(pots[i]) <= tol:
            start_idx = i
            break

    cycle = df.iloc[start_idx:end_idx+1].copy().reset_index(drop=True)
    return cycle

def robust_find_peaks(df):
    if df is None or len(df) < 50:
        return None, None

    pots = df['Potential/V'].values
    curr = df['Current/A'].values
    n = len(curr)

    # exclude edge 5% to avoid endpoint artifacts
    v_range = float(np.max(pots) - np.min(pots))
    v_lo = float(np.min(pots)) + v_range * 0.05
    v_hi = float(np.max(pots)) - v_range * 0.05
    mask = (pots >= v_lo) & (pots <= v_hi)
    valid = np.where(mask)[0]
    if len(valid) < 20:
        valid = np.arange(10, n - 10)

    # try scipy first — clean traces
    try:
        from scipy.signal import find_peaks
        ox_pk, _ = find_peaks(curr, height=np.max(curr)*0.3,
                              distance=20, prominence=np.std(curr)*0.5)
        red_pk, _ = find_peaks(-curr, height=np.max(-curr)*0.3,
                               distance=20, prominence=np.std(-curr)*0.5)
        ox_in = [i for i in ox_pk if mask[i]]
        red_in = [i for i in red_pk if mask[i]]
        if ox_in and red_in:
            return (ox_in[0], pots[ox_in[0]], curr[ox_in[0]]), \
                   (red_in[0], pots[red_in[0]], curr[red_in[0]])
    except Exception:
        pass

    # fallback: derivative zero-crossing on smoothed trace
    smooth = np.convolve(curr, np.ones(5)/5, mode='same')
    deriv = np.gradient(smooth)
    crossings = [i for i in range(1, n-1) if deriv[i-1]*deriv[i] <= 0 and mask[i]]

    ox_cand = [i for i in crossings if 1 < i < n-2 and deriv[i-1] > 0 and deriv[i+1] < 0]
    red_cand = [i for i in crossings if 1 < i < n-2 and deriv[i-1] < 0 and deriv[i+1] > 0]

    if ox_cand:
        ox_idx = max(ox_cand, key=lambda i: curr[i])
    else:
        ox_idx = valid[np.argmax(curr[valid])]
    if red_cand:
        red_idx = min(red_cand, key=lambda i: curr[i])
    else:
        red_idx = valid[np.argmin(curr[valid])]

    return (ox_idx, pots[ox_idx], curr[ox_idx]), (red_idx, pots[red_idx], curr[red_idx])

def linear_fit_analysis(peak_data_list, peak_type='Oxidation'):
    # Ip vs v linear fit — Randles-Sevcik expects Ip ∝ v^0.5 for diffusion control
    # fitting Ip vs v directly is simpler and sufficient for scan rate comparison
    if not peak_data_list or len(peak_data_list) < 2:
        return None

    xs = [d[0] for d in peak_data_list]
    ys = [d[1] for d in peak_data_list]
    if len(set(xs)) < 2:
        return None

    slope, intercept, r_val, _, stderr = stats.linregress(xs, ys)
    r2 = r_val ** 2
    n = len(xs)
    xm = np.mean(xs)
    xv = np.var(xs, ddof=1)
    slope_se = stderr / np.sqrt(xv) if xv > 0 else 0
    int_se = stderr * np.sqrt(1/n + xm**2/(n*xv)) if xv > 0 else 0

    def _sci(v, p=3):
        return "0" if v == 0 else f"{v:.{p}e}"

    return {
        'type': peak_type,
        'x_data': xs, 'y_data': ys,
        'slope': slope, 'intercept': intercept,
        'slope_std': slope_se, 'intercept_std': int_se,
        'slope_str': _sci(slope), 'intercept_str': _sci(intercept),
        'slope_std_str': _sci(slope_se, 2), 'intercept_std_str': _sci(int_se, 2),
        'r_squared': r2, 'std_err': stderr,
        'equation': f"y = ({_sci(slope)} ± {_sci(slope_se)})x + ({_sci(intercept)} ± {_sci(int_se)})",
        'x_fit': np.linspace(min(xs), max(xs), 100),
        'y_fit': slope * np.linspace(min(xs), max(xs), 100) + intercept,
    }

def extract_scan_rate_from_header(file_path):
    # BioLogic: "Scan Rate (V/s) = 0.050", CHI: "Scan Rate (V/s): 0.050"
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()
        m = re.search(r'Scan Rate\s*\(V/s\)\s*[=:]\s*([\d\.]+)', content, re.IGNORECASE)
        if m:
            return float(m.group(1)) * 1000  # V/s → mV/s
        m = re.search(r'Scan Rate\s*[=:]\s*([\d\.]+)', content, re.IGNORECASE)
        if m:
            return float(m.group(1)) * 1000
    except Exception:
        pass
    return None

def plot_cv_analysis(directory_path):
    all_files = (glob.glob(os.path.join(directory_path, "*.txt"))
                 + glob.glob(os.path.join(directory_path, "*.csv"))
                 + glob.glob(os.path.join(directory_path, "*.dat")))
    if not all_files:
        messagebox.showerror("错误", f"没有数据文件: {directory_path}")
        return False

    dir_name = os.path.basename(directory_path.rstrip('/\\')) or os.path.basename(os.path.dirname(directory_path))

    # log to file in the data directory
    fh = logging.FileHandler(os.path.join(directory_path, f"analysis_log_{dir_name}.txt"), mode='w')
    fh.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
    logging.getLogger().addHandler(fh)

    colors = get_cb_cycle(len(all_files))
    runs = []          # per-file results
    ox_pts, red_pts = [], []
    ok, bad = 0, []

    for i, fpath in enumerate(all_files):
        fname = os.path.basename(fpath)
        if any(k in fname for k in ['analysis_log', 'Fit_Parameters', 'Peak_Current_Data', 'CV_Peak_Analysis']):
            continue

        cv = read_cv_data(fpath, status_callback)
        if cv is None or len(cv) == 0:
            bad.append(f"{fname}: read fail")
            continue

        cycle = extract_last_cycle(cv, status_callback)
        if cycle is None or len(cycle) < 10:
            bad.append(f"{fname}: no complete cycle")
            continue

        # peak detection — try robust, fallback to global extremum
        try:
            pk = robust_find_peaks(cycle)
            ox, red = pk if pk else (None, None)
        except Exception:
            pots = cycle['Potential/V'].values
            currs = cycle['Current/A'].values
            oi = np.argmax(currs)
            ri = np.argmin(currs)
            ox = (oi, pots[oi], currs[oi])
            red = (ri, pots[ri], currs[ri])

        # scan rate: header → filename → index
        sr = extract_scan_rate_from_header(fpath)
        if sr is None:
            try:
                nums = re.findall(r'\d+\.?\d*[eE]?[+-]?\d*', fname)
                if nums:
                    sr = float(nums[0]) * (1000 if 'v/s' in fname.lower() and 'mv' not in fname.lower() else 1)
            except Exception:
                sr = i + 1  # fallback

        if ox:
            ox_pts.append((sr, ox[2], fname))
        if red:
            red_pts.append((sr, red[2], fname))

        runs.append({
            'label': os.path.splitext(fname)[0],
            'filename': os.path.splitext(fname)[0],
            'potential': cycle['Potential/V'].values,
            'current': cycle['Current/A'].values,
            'color': colors[i % len(colors)],
            'ox_peak': ox, 'red_peak': red,
            'scan_rate': sr,
        })
        ok += 1

    logging.getLogger().removeHandler(fh)
    fh.close()

    if ok == 0:
        messagebox.showerror("错误", f"无有效数据，详见 {dir_name} 日志")
        return False
    
    # ── plot: CV curves (left) + peak current vs scan rate (right) ──
    fig, (ax_cv, ax_fit) = plt.subplots(1, 2, figsize=FIG_DOUBLE_TALL)
    _drag_txts = []
    all_i = []

    for d in runs:
        lbl = d['filename'][:22] + "..." if len(d['filename']) > 25 else d['filename']
        ax_cv.plot(d['potential'], d['current'], color=d['color'],
                   linewidth=1.0, label=f"{lbl} ({d['scan_rate']:.1f} mV/s)")
        all_i.extend(d['current'])
        if d['ox_peak']:
            ax_cv.scatter(d['ox_peak'][1], d['ox_peak'][2], color=CB_COLORS[1],
                         s=25, zorder=5, marker='^', edgecolors='black', linewidth=0.3)
        if d['red_peak']:
            ax_cv.scatter(d['red_peak'][1], d['red_peak'][2], color=CB_COLORS[0],
                         s=25, zorder=5, marker='v', edgecolors='black', linewidth=0.3)

    ax_cv.set_xlabel("Potential (V)")
    ax_cv.set_ylabel("Current (A)")
    apply_pub_style(ax_cv)
    style_legend(ax_cv, loc='best')
    add_zero_lines(ax_cv)

    fit_ox = linear_fit_analysis([(d[0], d[1]) for d in ox_pts], 'Oxidation Peak')
    fit_red = linear_fit_analysis([(d[0], d[1]) for d in red_pts], 'Reduction Peak')

    for fit, color, marker, sym, ydk in [
        (fit_ox, CB_COLORS[1], '^', 'pa', 0.97),
        (fit_red, CB_COLORS[0], 'v', 'pc', 0.72 if fit_ox else 0.97),
    ]:
        if not fit or not fit['x_data']:
            continue
        ax_fit.scatter(fit['x_data'], fit['y_data'], color=color, s=20,
                      marker=marker, edgecolors='black', linewidth=0.3, zorder=5,
                      label=f'I$_{{{sym}}}$')
        ax_fit.plot(fit['x_fit'], fit['y_fit'], color=color, linewidth=1.0)
        eq = (f"I$_{{{sym}}}$ = ({fit['slope_str']} ± {fit['slope_std_str']})v\n"
              f"       + ({fit['intercept_str']} ± {fit['intercept_std_str']})\n"
              f"R² = {fit['r_squared']:.4f}")
        t = ax_fit.text(0.03, ydk, eq, transform=ax_fit.transAxes,
                       fontsize=FONT['legend'], va='top', color=color, picker=10)
        _drag_txts.append(t)
        all_i.extend(fit['y_data'])

    ax_fit.set_xlabel("Scan rate (mV s$^{-1}$)")
    ax_fit.set_ylabel("Peak current (A)")
    apply_pub_style(ax_fit)
    style_legend(ax_fit, loc='best')
    add_zero_lines(ax_fit)

    if not fit_ox and not fit_red:
        ax_fit.text(0.5, 0.5, "Insufficient data\nfor linear fitting",
                   transform=ax_fit.transAxes, fontsize=FONT['legend'],
                   ha='center', va='center', fontstyle='italic', color='grey')

    # shared y-range
    if all_i:
        margin = (max(all_i) - min(all_i)) * 0.12
        ax_cv.set_ylim(min(all_i) - margin, max(all_i) + margin)
        ax_fit.set_ylim(min(all_i) - margin, max(all_i) + margin)

    finalize_figure(fig, tight=True, pad=0.8)
    save_for_publication(fig, os.path.join(directory_path, f'CV_Peak_Analysis_{dir_name}'))
    
    # 导出峰数据CSV
    if ox_pts or red_pts:
        rows = []
        for i, d in enumerate(runs):
            sr = d.get('scan_rate', i+1)
            rows.append({
                'File': d['filename'],
                'Scan_rate_(mV/s)': sr,
                'Oxidation_Peak_Current(A)': d['ox_peak'][2] if d['ox_peak'] else None,
                'Oxidation_Peak_Potential(V)': d['ox_peak'][1] if d['ox_peak'] else None,
                'Reduction_Peak_Current(A)': d['red_peak'][2] if d['red_peak'] else None,
                'Reduction_Peak_Potential(V)': d['red_peak'][1] if d['red_peak'] else None,
            })
        csv_p = os.path.join(directory_path, f'Peak_Current_Data_{dir_name}.csv')
        pd.DataFrame(rows).to_csv(csv_p, index=False, encoding='utf-8-sig')

        # 拟合参数报告
        if fit_ox or fit_red:
            with open(os.path.join(directory_path, f'Fit_Parameters_{dir_name}.txt'), 'w') as f:
                f.write(f"CV Peak Analysis — {dir_name}\n{'='*50}\n\n")
                f.write(f"Files: {ok} ok, {len(bad)} failed\n")
                if bad:
                    f.write("Failed:\n" + "\n".join(f"  - {b}" for b in bad[:20]) + "\n")
                f.write(f"\n{'='*50}\n\n")
                for tag, fit in [('OXIDATION (Ipa)', fit_ox), ('REDUCTION (Ipc)', fit_red)]:
                    if not fit:
                        continue
                    f.write(f"{tag}:\n")
                    f.write(f"  slope = {fit['slope_str']} ± {fit['slope_std_str']} A/(mV/s)\n")
                    f.write(f"  intercept = {fit['intercept_str']} ± {fit['intercept_std_str']} A\n")
                    f.write(f"  R² = {fit['r_squared']:.6f}\n")
                    f.write(f"  eq: {fit['equation']}\n\n")
                if fit_ox and fit_red:
                    ratio = abs(fit_ox['slope'] / fit_red['slope']) if fit_red['slope'] else 0
                    f.write(f"Slope ratio (ox/red) = {ratio:.3f}\n")
                    if 0.8 <= ratio <= 1.2:
                        f.write("→ reversible redox process\n")
                    else:
                        f.write("→ may not be fully reversible\n")

    # 可拖动方程标签
    if _drag_txts:
        _st = {'t': None, 'xy': None}

        def _press(e):
            for t in _drag_txts:
                if t.contains(e)[0]:
                    _st['t'] = t
                    _st['xy'] = (e.x, e.y)
                    t.set_bbox(dict(boxstyle='round,pad=0.3', facecolor='#ffffcc',
                                   edgecolor=t.get_color(), alpha=0.95))
                    break

        def _move(e):
            t = _st['t']
            if t is None or e.x is None:
                return
            ax = e.inaxes
            dx = (e.x - _st['xy'][0]) / (ax.bbox.width or 1)
            dy = (e.y - _st['xy'][1]) / (ax.bbox.height or 1)
            _st['xy'] = (e.x, e.y)
            x, y = t.get_position()
            t.set_position((x + dx, y + dy))
            e.canvas.draw_idle()

        def _release(e):
            t = _st['t']
            if t:
                t.set_bbox(dict(boxstyle='round,pad=0.3', facecolor='white',
                               edgecolor=t.get_color(), alpha=0.85))
                _st['t'] = None
                e.canvas.draw_idle()

        fig.canvas.mpl_connect('button_press_event', _press)
        fig.canvas.mpl_connect('motion_notify_event', _move)
        fig.canvas.mpl_connect('button_release_event', _release)

    plt.show()
    return True

class CVDataAnalyzerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("CV Data Analyzer with Peak Detection")
        self.root.geometry("850x650")
        
        try:
            self.root.iconbitmap(default='')
        except:
            pass
        
        self.directory_path = tk.StringVar()
        self.create_widgets()
        
    def create_widgets(self):
        main_frame = ttk.Frame(self.root, padding="20")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        title_label = ttk.Label(main_frame, text="循环伏安数据分析器 (带峰值检测与拟合)", 
                                font=("Arial", 16, "bold"))
        title_label.grid(row=0, column=0, columnspan=3, pady=(0, 20))
        
        dir_label = ttk.Label(main_frame, text="数据目录:", font=("Arial", 10))
        dir_label.grid(row=1, column=0, sticky=tk.W, pady=5)
        
        dir_entry = ttk.Entry(main_frame, textvariable=self.directory_path, width=70)
        dir_entry.grid(row=2, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=5, padx=(0, 10))
        
        browse_button = ttk.Button(main_frame, text="浏览", command=self.browse_directory, width=10)
        browse_button.grid(row=2, column=2, sticky=tk.W, pady=5)
        
        self.status_label = ttk.Label(main_frame, text="请选择包含循环伏安数据文件的目录", 
                                     relief=tk.SUNKEN, anchor=tk.W, padding=5)
        self.status_label.grid(row=3, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=20)
        
        button_frame = ttk.Frame(main_frame)
        button_frame.grid(row=4, column=0, columnspan=3, pady=20)
        
        analyze_button = ttk.Button(button_frame, text="分析 CV 数据与峰值", 
                                   command=self.analyze_data, width=25)
        analyze_button.grid(row=0, column=0, padx=5)
        
        view_log_button = ttk.Button(button_frame, text="查看日志", 
                                     command=self.view_log, width=25)
        view_log_button.grid(row=0, column=1, padx=5)
        
        exit_button = ttk.Button(button_frame, text="退出", 
                                 command=self.root.quit, width=25)
        exit_button.grid(row=0, column=2, padx=5)
        
        instructions_text = """使用说明:
1. 选择包含CV数据的目录 (.txt/.csv/.dat)
2. 点击"分析CV数据与峰值"
3. 左图: CV曲线 + 氧化峰(▲)/还原峰(▼)标记
   右图: 峰电流 vs 扫描速率线性拟合
4. 结果保存为 PNG(300DPI) + CSV + 日志

数据格式: 电位+电流列，支持逗号/分号/制表符分隔
扫描速率: 优先从文件头提取，其次文件名，最后用序号
拟合判断: R²>0.95 → 扩散控制; <0.90 → 吸附控制
           氧化/还原斜率比≈1 → 可逆反应"""
        
        instructions_label = ttk.Label(main_frame, text=instructions_text, 
                                      justify=tk.LEFT, relief=tk.GROOVE, padding=10)
        instructions_label.grid(row=5, column=0, columnspan=3, pady=20, sticky=(tk.W, tk.E))
        
        main_frame.columnconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
    
    def browse_directory(self):
        directory = filedialog.askdirectory(title="选择 CV 数据目录")
        if directory:
            self.directory_path.set(directory)
            self.update_status(f"目录已选择: {directory}")
    
    def update_status(self, message):
        self.status_label.config(text=message)
        self.root.update_idletasks()
    
    def view_log(self):
        d = self.directory_path.get()
        if not d or not os.path.exists(d):
            messagebox.showwarning("警告", "请先选择目录")
            return
        logs = glob.glob(os.path.join(d, "analysis_log_*.txt"))
        if not logs:
            messagebox.showinfo("信息", "没有日志，请先运行分析")
            return
        try:
            with open(max(logs, key=os.path.getctime), 'r', encoding='utf-8') as f:
                txt = f.read()
            win = tk.Toplevel(self.root)
            win.title("分析日志")
            win.geometry("800x600")
            w = tk.Text(win, wrap=tk.WORD)
            w.insert(1.0, txt)
            w.config(state=tk.DISABLED)
            sb = ttk.Scrollbar(win, command=w.yview)
            w.config(yscrollcommand=sb.set)
            sb.pack(side=tk.RIGHT, fill=tk.Y)
            w.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        except Exception as e:
            messagebox.showerror("错误", str(e))
    
    def analyze_data(self):
        d = self.directory_path.get()
        if not d or not os.path.exists(d):
            messagebox.showerror("错误", "请选择有效目录")
            return
        try:
            ok = plot_cv_analysis(d, self.update_status)
            if ok:
                messagebox.showinfo("成功", "分析完成")
        except Exception as e:
            messagebox.showerror("错误", f"{e}\n\n{traceback.format_exc()}")

if __name__ == "__main__":
    try:
        import ttkbootstrap as _tb
        root = _tb.Window(themename="cosmo")
    except ImportError:
        root = tk.Tk()
    app = CVDataAnalyzerApp(root)
    root.mainloop()