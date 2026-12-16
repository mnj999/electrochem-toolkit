import os
import glob
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib
import numpy as np
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import traceback
import re
import tempfile
import shutil

from shared_config import setup_fonts, FONT
from pub_style import (apply_pub_style, style_legend, add_zero_lines,
                        finalize_figure, save_for_publication, get_cb_cycle,
                        FIG_SINGLE_SQUARE)

def clean_filename(filename):
    """
    清理文件名，移除Windows不允许的字符。
    将不允许的字符替换为下划线，并合并连续的下划线。
    """
    # Windows文件名中不允许的字符
    illegal_chars = r'[<>:"/\\|?*：]'  # 注意包含了中文冒号
    # 替换非法字符为下划线
    clean_name = re.sub(illegal_chars, '_', filename)
    # 将连续的空格和连续的下划线替换为单个下划线
    clean_name = re.sub(r'[\s_]+', '_', clean_name)
    # 移除首尾的下划线
    clean_name = clean_name.strip('_')
    return clean_name

def get_safe_save_path(directory_path, base_filename):
    """
    获取安全的保存路径，避免非法字符问题
    """
    # 创建临时目录用于保存文件
    temp_dir = tempfile.gettempdir()
    cv_temp_dir = os.path.join(temp_dir, "cv_plots")

    # 确保临时目录存在
    os.makedirs(cv_temp_dir, exist_ok=True)

    # 清理文件名
    safe_filename = clean_filename(base_filename)

    # 生成完整的临时文件路径
    temp_path = os.path.join(cv_temp_dir, safe_filename)

    # 返回临时文件路径
    return temp_path

def read_cv_data(file_path):
    """
    读取循环伏安数据文件，支持多种格式
    返回: DataFrame 或 None
    """
    print(f"\n读取文件: {os.path.basename(file_path)}")

    # 尝试多种编码
    encodings = ['utf-8', 'gbk', 'latin-1', 'cp1252']

    for encoding in encodings:
        try:
            with open(file_path, 'r', encoding=encoding) as f:
                lines = f.readlines()
            print(f"编码: {encoding}, 读取行数: {len(lines)}")

            # 查找数据开始的位置
            data_start = -1
            for idx, line in enumerate(lines):
                # 查找电位和电流的标题行
                if "Potential/V" in line and "Current/A" in line:
                    data_start = idx
                    print(f"在行 {idx+1} 找到标题: {line.strip()[:80]}...")
                    break
                # 或者查找以数字开头的行
                elif idx > 5 and line.strip() and line.strip()[0].isdigit():
                    # 可能没有标题，数据直接开始
                    data_start = idx
                    print(f"在行 {idx+1} 可能开始数据")
                    break

            if data_start == -1:
                # 如果没有找到标题，尝试从第0行开始
                data_start = 0
                print(f"没有找到标题，从第1行开始读取")

            # 解析数据
            data = []
            for line in lines[data_start:]:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue

                # 尝试多种分隔符: 逗号、分号、制表符
                separators = [',', ';', '\t']
                for sep in separators:
                    parts = line.split(sep)
                    if len(parts) >= 2:  # 至少电位和电流值
                        # 清理每个部分
                        cleaned_parts = []
                        for part in parts:
                            part = part.strip()
                            # 处理可能的空格字符
                            for char in [',', '\t', '\n', '\r']:
                                part = part.replace(char, '')
                            cleaned_parts.append(part)

                        # 尝试转换为数字
                        row_data = []
                        for part in cleaned_parts[:2]:  # 只取前两列（电位和电流）
                            try:
                                # 处理科学计数法
                                part = part.replace('e+', 'E').replace('e-', 'E-')
                                num = float(part)
                                row_data.append(num)
                            except:
                                # 如果转换失败，可能是标题行，跳过
                                break

                        if len(row_data) == 2:  # 两个有效的数字
                            data.append(row_data)
                            break

            if not data:
                print(f"警告: 没有找到有效数据")
                continue

            print(f"找到 {len(data)} 行有效数据")

            # 创建DataFrame
            df = pd.DataFrame(data, columns=['Potential/V', 'Current/A'])

            # 显示前几行数据
            print(f"前3行数据预览:")
            print(df.head(3).to_string())

            return df

        except UnicodeDecodeError:
            continue
        except Exception as e:
            print(f"使用编码 {encoding} 读取时出错: {str(e)}")
            continue

    print(f"错误: 无法用任何编码读取文件")
    return None

def extract_last_cycle(df):
    """
    从数据中提取最后一个完整的循环
    从最后一行开始向前查找，直到电位首次回到0V
    """
    if df is None or len(df) == 0:
        return None

    print(f"\n提取最后一个循环...")

    # 从最后一行开始
    last_idx = len(df) - 1

    # 查找最后一个0V点（允许一定的容差）
    zero_potential_idx = -1
    tolerance = 0.001  # 1mV的容差

    for i in range(last_idx, -1, -1):
        if abs(df.iloc[i]['Potential/V']) <= tolerance:
            zero_potential_idx = i
            print(f"在行 {i+1} 找到电位为 0V 的点: {df.iloc[i]['Potential/V']:.6f} V")
            break

    if zero_potential_idx == -1:
        print(f"警告: 没有找到电位为 0V 的点，使用所有数据")
        return df

    # 从0V点开始向前查找，直到下一个0V点（循环的起点）
    start_idx = -1
    for i in range(zero_potential_idx - 1, -1, -1):
        if abs(df.iloc[i]['Potential/V']) <= tolerance:
            start_idx = i
            print(f"在行 {i+1} 找到循环起点: {df.iloc[i]['Potential/V']:.6f} V")
            break

    if start_idx == -1:
        print(f"警告: 没有找到循环起点，使用从0V点开始的数据")
        start_idx = zero_potential_idx

    # 提取最后一个循环的数据
    last_cycle_df = df.iloc[start_idx:zero_potential_idx + 1].copy().reset_index(drop=True)

    print(f"最后一个循环: 从行 {start_idx+1} 到 {zero_potential_idx+1}，共 {len(last_cycle_df)} 个数据点")
    print(f"起始电位: {last_cycle_df.iloc[0]['Potential/V']:.6f} V")
    print(f"结束电位: {last_cycle_df.iloc[-1]['Potential/V']:.6f} V")
    print(f"电流范围: {last_cycle_df['Current/A'].min():.2e} 到 {last_cycle_df['Current/A'].max():.2e} A")

    return last_cycle_df

def plot_cv_analysis(directory_path, status_callback=None):
    """
    读取指定目录中所有txt格式的循环伏安数据文件并绘制CV曲线
    只绘制每个文件的最后一个循环
    """
    if status_callback:
        status_callback("开始分析...")

    # 获取目录中所有txt文件
    txt_files = glob.glob(os.path.join(directory_path, "*.txt"))
    if not txt_files:
        error_msg = f"目录中没有找到 txt 文件: {directory_path}"
        print(error_msg)
        if status_callback:
            status_callback(error_msg)
        return False

    if status_callback:
        status_callback(f"找到 {len(txt_files)} 个 txt 文件")

    print(f"找到 {len(txt_files)} 个 txt 文件:")
    for file in txt_files:
        print(f"- {os.path.basename(file)}")

    colors = get_cb_cycle(len(txt_files))

    # 存储每个文件的数据用于绘图
    file_data = []

    # 处理每个文件
    successful_files = 0
    for i, file_path in enumerate(txt_files):
        try:
            if status_callback:
                status_callback(f"读取文件 {i+1}/{len(txt_files)}: {os.path.basename(file_path)}")

            # 读取数据
            df = read_cv_data(file_path)
            if df is None or len(df) == 0:
                print(f"警告: 文件 {os.path.basename(file_path)} 没有有效数据")
                continue

            # 提取最后一个循环
            last_cycle_df = extract_last_cycle(df)
            if last_cycle_df is None or len(last_cycle_df) == 0:
                print(f"警告: 文件 {os.path.basename(file_path)} 没有有效的循环数据")
                continue

            # 提取文件名作为图例标签
            file_name = os.path.basename(file_path)
            label = os.path.splitext(file_name)[0]

            # 保存文件数据
            file_data.append({
                'label': label,
                'potential': last_cycle_df['Potential/V'].values,
                'current': last_cycle_df['Current/A'].values,
                'color': colors[i]
            })

            successful_files += 1
            print(f"已处理: {file_name}, 数据点: {len(last_cycle_df)}")

        except Exception as e:
            error_msg = f"处理文件时出错 {os.path.basename(file_path)}: {str(e)}"
            print(error_msg)
            traceback.print_exc()
            continue

    # 检查是否有数据被处理
    if successful_files == 0:
        error_msg = "\n错误: 没有在任何文件中找到有效数据!"
        print(error_msg)
        if status_callback:
            status_callback(error_msg)
        return False

    if status_callback:
        status_callback(f"数据加载成功。处理了 {successful_files} 个文件。")

    # 创建CV图 (Nature single-column width)
    print("\n" + "="*60)
    print("绘制 CV 曲线")
    print("="*60)

    fig_cv, ax_cv = plt.subplots(figsize=FIG_SINGLE_SQUARE)

    for data in file_data:
        ax_cv.plot(data['potential'], data['current'],
                   color=data['color'], linewidth=1.2,
                   label=data['label'], alpha=0.9)

    ax_cv.set_xlabel("Potential (V)")
    ax_cv.set_ylabel("Current (A)")

    dir_name = os.path.basename(directory_path.rstrip('/\\'))
    if not dir_name or dir_name == '':
        dir_name = os.path.basename(os.path.dirname(directory_path))
    clean_dir_name = clean_filename(dir_name)

    # Publication styling
    apply_pub_style(ax_cv)
    style_legend(ax_cv, loc='best')
    add_zero_lines(ax_cv, x=True, y=True)

    # Auto axis margins
    all_potential = []
    all_current = []
    for data in file_data:
        all_potential.extend(data['potential'])
        all_current.extend(data['current'])
    if all_potential and all_current:
        p_min, p_max = min(all_potential), max(all_potential)
        c_min, c_max = min(all_current), max(all_current)
        p_range, c_range = p_max - p_min, c_max - c_min
        if p_range > 0:
            ax_cv.set_xlim(p_min - 0.08 * p_range, p_max + 0.08 * p_range)
        if c_range > 0:
            ax_cv.set_ylim(c_min - 0.08 * c_range, c_max + 0.08 * c_range)

    finalize_figure(fig_cv)

    # Save for publication (PDF + high-DPI PNG)
    base_path = os.path.join(directory_path, f'CV_plot_{clean_dir_name}')
    save_success = True
    final_path = base_path + '.pdf'

    try:
        save_for_publication(fig_cv, base_path)
        print(f"\nCV图已保存: {base_path}.pdf / .png")
    except Exception as e:
        print(f"警告: 无法保存到原始目录 ({e})")
        try:
            temp_base = os.path.join(tempfile.gettempdir(),
                                     f'CV_plot_{clean_dir_name}')
            save_for_publication(fig_cv, temp_base)
            final_path = temp_base + '.pdf'
        except Exception as temp_error:
            print(f"保存失败: {temp_error}")
            save_success = False
            final_path = None

    if status_callback:
        if save_success and final_path:
            status_callback(f"图表已保存: {os.path.basename(final_path)}")
        else:
            status_callback("图表绘制完成，但保存失败")

    plt.show()

    if status_callback:
        status_callback(f"分析完成。成功处理了 {successful_files} 个文件。")

    return True

class CVDataAnalyzerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("CV Data Analyzer")
        self.root.geometry("650x500")

        # 设置应用程序图标（如果可用）
        try:
            self.root.iconbitmap(default='')
        except:
            pass

        # 目录路径变量
        self.directory_path = tk.StringVar()

        # 创建UI
        self.create_widgets()

    def create_widgets(self):
        # 主框架
        main_frame = ttk.Frame(self.root, padding="20")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))

        # 标题
        title_label = ttk.Label(main_frame, text="循环伏安数据分析器",
                               font=("Arial", 16, "bold"))
        title_label.grid(row=0, column=0, columnspan=3, pady=(0, 20))

        # 目录选择
        dir_label = ttk.Label(main_frame, text="数据目录:", font=("Arial", 10))
        dir_label.grid(row=1, column=0, sticky=tk.W, pady=5)

        dir_entry = ttk.Entry(main_frame, textvariable=self.directory_path, width=55)
        dir_entry.grid(row=2, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=5, padx=(0, 10))

        browse_button = ttk.Button(main_frame, text="浏览", command=self.browse_directory)
        browse_button.grid(row=2, column=2, sticky=tk.W, pady=5)

        # 状态标签
        self.status_label = ttk.Label(main_frame, text="请选择包含循环伏安数据文件的目录",
                                      relief=tk.SUNKEN, anchor=tk.W, padding=5)
        self.status_label.grid(row=3, column=0, columnspan=3, sticky=(tk.W, tk.E), pady=20)

        # 按钮框架
        button_frame = ttk.Frame(main_frame)
        button_frame.grid(row=4, column=0, columnspan=3, pady=20)

        analyze_button = ttk.Button(button_frame, text="分析 CV 数据",
                                   command=self.analyze_data, width=20)
        analyze_button.grid(row=0, column=0, padx=5)

        exit_button = ttk.Button(button_frame, text="退出",
                                command=self.root.quit, width=20)
        exit_button.grid(row=0, column=1, padx=5)

        # 使用说明
        instructions_text = """使用说明:
1. 点击"浏览"按钮选择包含循环伏安数据文件的目录 (.txt格式)
2. 点击"分析CV数据"按钮处理文件
3. 程序将生成:
   - CV曲线图 (电流 vs 电位)
   - 只绘制每个文件的最后一个完整循环
4. 图表将保存在所选目录中 (JPG格式, 300DPI)
5. 图表将显示在屏幕上

数据格式要求:
- 文件应为.txt格式
- 数据应包含以下列: Potential/V, Current/A
- 支持的分隔符: 逗号，分号，制表符

- 图例可拖动: 点击并拖动图例可移动位置
- 自动提取: 从文件末尾开始查找，直到电位首次归零，提取最后一个循环

注意: 如果目录路径包含特殊字符无法保存，图表将自动保存到临时目录。"""

        instructions_label = ttk.Label(main_frame, text=instructions_text,
                                      justify=tk.LEFT, relief=tk.GROOVE, padding=10)
        instructions_label.grid(row=5, column=0, columnspan=3, pady=20, sticky=(tk.W, tk.E))

        # 配置网格权重
        main_frame.columnconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)

    def browse_directory(self):
        """打开目录浏览器对话框"""
        directory = filedialog.askdirectory(title="选择 CV 数据目录")
        if directory:
            self.directory_path.set(directory)
            self.update_status(f"目录已选择: {directory}")

    def update_status(self, message):
        """更新状态标签"""
        self.status_label.config(text=message)
        self.root.update_idletasks()

    def analyze_data(self):
        """分析选定目录中的 CV 数据"""
        directory = self.directory_path.get()
        if not directory:
            messagebox.showerror("错误", "请先选择目录")
            return

        if not os.path.exists(directory):
            messagebox.showerror("错误", f"目录不存在: {directory}")
            return

        # 处理期间禁用分析按钮
        self.update_status("开始分析...")

        try:
            # 运行分析
            success = plot_cv_analysis(directory, self.update_status)
            if success:
                messagebox.showinfo("成功", "分析完成！\n图表已保存并显示。")
                self.update_status("分析完成")
            else:
                messagebox.showwarning("警告", "分析完成，但存在问题。\n请检查控制台输出获取详细信息。")
                self.update_status("分析完成但存在问题")
        except Exception as e:
            error_msg = f"分析过程中出错: {str(e)}"
            print(error_msg)
            traceback.print_exc()
            messagebox.showerror("错误", error_msg)
            self.update_status("分析过程中出错")

# 主程序
if __name__ == "__main__":
    try:
        import ttkbootstrap as _tb
        root = _tb.Window(themename="cosmo")
    except ImportError:
        root = tk.Tk()
    app = CVDataAnalyzerApp(root)
    root.mainloop()
