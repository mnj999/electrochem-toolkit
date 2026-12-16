import os
import glob
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib
import numpy as np
import tkinter as tk
from tkinter import filedialog, messagebox, ttk, simpledialog
import traceback
from scipy import stats
import matplotlib.patches as mpatches
from matplotlib.widgets import SpanSelector, Button
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure
import sys
from scipy.signal import savgol_filter
import ruptures as rpt
from matplotlib import rcParams
import seaborn as sns
from matplotlib.gridspec import GridSpec
import xlsxwriter
from scipy.stats import norm
from matplotlib.ticker import FuncFormatter, ScalarFormatter
import math
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

from shared_config import setup_fonts, FONT
from pub_style import save_for_publication


def preprocess_data(current_data, window_length=11, polyorder=2):
    if len(current_data) < window_length:
        window_length = len(current_data) if len(current_data) % 2 == 1 else len(current_data) - 1
    
    if window_length < 3:
        return current_data
    
    try:
        smoothed = savgol_filter(current_data, window_length, polyorder)
        return smoothed
    except:
        return current_data


def remove_baseline_drift(time_data, current_data, degree=1):
    coeffs = np.polyfit(time_data, current_data, degree)
    baseline = np.polyval(coeffs, time_data)
    return current_data - baseline, baseline


def calculate_robust_statistics(data):
    median = np.median(data)
    mad = np.median(np.abs(data - median))
    q1 = np.percentile(data, 25)
    q3 = np.percentile(data, 75)
    return median, mad, q3 - q1


def find_optimal_steady_state(time_data, current_data, center_time, search_window=5.0,
                             stability_threshold=0.05, absolute_noise_threshold=None,
                             use_robust=True, enable_filter=True):
    t = np.asarray(time_data)
    c = np.asarray(current_data)
    proc = preprocess_data(c) if enable_filter and len(c) > 10 else c.copy()

    ci = np.argmin(np.abs(t - center_time))
    hw = search_window / 2.0
    si = max(0, np.argmin(np.abs(t - (center_time - hw))))
    ei = min(len(t)-1, np.argmin(np.abs(t - (center_time + hw))))
    if si >= ei:
        return center_time, center_time, 0, 0, 0, 0, 0
    
    if absolute_noise_threshold is None:
        # 使用前5%的数据估计基线噪声
        baseline_len = int(len(current_data) * 0.05)
        baseline_len = max(10, baseline_len)
        
        if use_robust_statistics:
            baseline_median, baseline_mad, _ = calculate_robust_statistics(current_data[:baseline_len])
            absolute_noise_threshold = baseline_mad * 3
        else:
            baseline_std = np.std(current_data[:baseline_len])
            absolute_noise_threshold = baseline_std * 3
    
    # 尝试不同的窗口大小
    best_score = float('inf')
    best_start_idx = center_idx
    best_end_idx = center_idx
    best_mean = 0
    best_median = 0
    best_std = 0
    best_mad = 0
    
    for window_size in np.linspace(0.5, search_window, 20):
        half_size = window_size / 2.0
        start_time = center_time - half_size
        end_time = center_time + half_size
        
        start_idx = np.argmin(np.abs(time_data - start_time))
        end_idx = np.argmin(np.abs(time_data - end_time))
        
        if start_idx >= end_idx or end_idx - start_idx < 5:
            continue
        
        currents = processed_current[start_idx:end_idx+1]
        
        if use_robust_statistics:
            # 使用稳健统计量
            median_val, mad_val, _ = calculate_robust_statistics(currents)
            mean_val = np.mean(currents)
            std_val = np.std(currents)
            
            # 双重阈值: 相对波动和绝对噪声
            if median_val != 0:
                relative_fluctuation = mad_val / abs(median_val)
            else:
                relative_fluctuation = float('inf')
            
            if relative_fluctuation < float('inf'):
                quality_score = (relative_fluctuation ** 2) + (mad_val / absolute_noise_threshold) ** 2
            else:
                quality_score = float('inf')
        else:
            # 传统方法
            mean_val = np.mean(currents)
            std_val = np.std(currents)
            
            if mean_val != 0:
                relative_fluctuation = std_val / abs(mean_val)
                quality_score = relative_fluctuation ** 2
            else:
                quality_score = float('inf')
        
        # 考虑窗口大小，更大的窗口更好
        window_size_factor = 1.0 / (end_idx - start_idx)
        total_score = quality_score + window_size_factor
        
        # 双重阈值判断
        meets_relative_threshold = relative_fluctuation < stability_threshold
        if use_robust_statistics:
            meets_absolute_threshold = mad_val < absolute_noise_threshold
        else:
            meets_absolute_threshold = std_val < absolute_noise_threshold
        
        if total_score < best_score and meets_relative_threshold and meets_absolute_threshold:
            best_score = total_score
            best_start_idx = start_idx
            best_end_idx = end_idx
            best_mean = mean_val
            best_median = median_val if use_robust_statistics else mean_val
            best_std = std_val
            best_mad = mad_val if use_robust_statistics else std_val
    
    if best_score < float('inf'):
        current_mean_current = np.mean(current_data[best_start_idx:best_end_idx+1])
        
        # 向左扩展
        expansion_steps = 0
        max_expansion_steps = 20  # 进一步减少扩展步数, 避免过度扩展
        
        for i in range(best_start_idx-1, max(0, best_start_idx-50), -1):
            if expansion_steps >= max_expansion_steps:
                break
                
            test_currents = np.concatenate([current_data[i:i+1], 
                                          processed_current[best_start_idx:best_end_idx+1]])
            
            if use_robust_statistics:
                test_median, test_mad, _ = calculate_robust_statistics(test_currents)
                if test_median != 0:
                    relative_fluctuation = test_mad / abs(test_median)
                else:
                    relative_fluctuation = float('inf')
                meets_threshold = relative_fluctuation < stability_threshold and test_mad < absolute_noise_threshold
            else:
                test_mean = np.mean(test_currents)
                test_std = np.std(test_currents)
                if test_mean != 0:
                    relative_fluctuation = test_std / abs(test_mean)
                else:
                    relative_fluctuation = float('inf')
                meets_threshold = relative_fluctuation < stability_threshold and test_std < absolute_noise_threshold
            
            test_mean_current = np.mean(test_currents)
            if current_mean_current != 0:
                mean_change_ratio = abs(test_mean_current - current_mean_current) / abs(current_mean_current)
            else:
                mean_change_ratio = 0
            
            if meets_threshold and mean_change_ratio < 0.03:  # 均值变化不超过3%
                best_start_idx = i
                if use_robust_statistics:
                    best_median, best_mad, _ = calculate_robust_statistics(test_currents)
                best_mean = np.mean(test_currents)
                best_std = np.std(test_currents)
                expansion_steps += 1
            else:
                break
        
        # 向右扩展
        expansion_steps = 0
        for i in range(best_end_idx+1, min(len(current_data)-1, best_end_idx+50)):
            if expansion_steps >= max_expansion_steps:
                break
                
            test_currents = np.concatenate([processed_current[best_start_idx:best_end_idx+1], 
                                          current_data[i:i+1]])
            
            if use_robust_statistics:
                test_median, test_mad, _ = calculate_robust_statistics(test_currents)
                if test_median != 0:
                    relative_fluctuation = test_mad / abs(test_median)
                else:
                    relative_fluctuation = float('inf')
                meets_threshold = relative_fluctuation < stability_threshold and test_mad < absolute_noise_threshold
            else:
                test_mean = np.mean(test_currents)
                test_std = np.std(test_currents)
                if test_mean != 0:
                    relative_fluctuation = test_std / abs(test_mean)
                else:
                    relative_fluctuation = float('inf')
                meets_threshold = relative_fluctuation < stability_threshold and test_std < absolute_noise_threshold
            
            test_mean_current = np.mean(test_currents)
            if current_mean_current != 0:
                mean_change_ratio = abs(test_mean_current - current_mean_current) / abs(current_mean_current)
            else:
                mean_change_ratio = 0
            
            if meets_threshold and mean_change_ratio < 0.03:  # 均值变化不超过3%
                best_end_idx = i
                if use_robust_statistics:
                    best_median, best_mad, _ = calculate_robust_statistics(test_currents)
                best_mean = np.mean(test_currents)
                best_std = np.std(test_currents)
                expansion_steps += 1
            else:
                break
        
        if best_score < float('inf'):
            return (time_data[best_start_idx], time_data[best_end_idx],
                    best_mean, best_std, best_end_idx - best_start_idx + 1,
                    best_median, best_mad)
    
    # 如果没有找到合适的区间，使用备选方案
    return fallback_steady_state_detection(time_data, processed_current, center_time,
                                          search_window, stability_threshold,
                                          absolute_noise_threshold,
                                          use_robust_statistics)


def fallback_steady_state_detection(time_data, current_data, center_time, search_window=5.0,
                                   stability_threshold=0.05, absolute_noise_threshold=None,
                                   use_robust_statistics=True):
    center_idx = np.argmin(np.abs(time_data - center_time))
    half_window = search_window / 2.0
    
    # 定义搜索范围
    search_start_idx = np.argmin(np.abs(time_data - (center_time - half_window)))
    search_end_idx = np.argmin(np.abs(time_data - (center_time + half_window)))
    search_start_idx = max(0, search_start_idx)
    search_end_idx = min(len(time_data) - 1, search_end_idx)
    
    if search_start_idx >= search_end_idx:
        return center_time, center_time, 0, 0, 0, 0, 0
    
    # 滑动窗口参数
    min_window_size = 5
    step_size = 1
    
    best_window = None
    best_score = float('inf')
    
    # 扫描所有可能的窗口
    for window_start in range(search_start_idx, search_end_idx - min_window_size + 1, step_size):
        for window_size in range(min_window_size, min(100, search_end_idx - window_start), 5):
            window_end = window_start + window_size
            if window_end > search_end_idx:
                break
            
            currents = current_data[window_start:window_end]
            
            if use_robust_statistics:
                median_val, mad_val, _ = calculate_robust_statistics(currents)
                if median_val != 0:
                    relative_fluctuation = mad_val / abs(median_val)
                else:
                    relative_fluctuation = float('inf')
            else:
                mean_val = np.mean(currents)
                std_val = np.std(currents)
                if mean_val != 0:
                    relative_fluctuation = std_val / abs(mean_val)
                else:
                    relative_fluctuation = float('inf')
            
            if relative_fluctuation < float('inf'):
                # 距离中心点的惩罚
                window_center = (time_data[window_start] + time_data[window_end]) / 2
                distance_penalty = abs(window_center - center_time) / search_window
                # 稳定性分数
                stability_score = relative_fluctuation
                # 窗口大小奖励
                size_reward = 1.0 / (window_end - window_start)
                # 综合评分
                total_score = stability_score + distance_penalty + size_reward
                
                if total_score < best_score and relative_fluctuation < stability_threshold:
                    best_score = total_score
                    best_window = (window_start, window_end)
    
    if best_window is not None:
        window_start, window_end = best_window
        currents = current_data[window_start:window_end]
        if use_robust_statistics:
            median_val, mad_val, _ = calculate_robust_statistics(currents)
        else:
            median_val = np.median(currents)
            mad_val = np.std(currents)
        
        return (time_data[window_start], time_data[window_end],
                np.mean(currents), np.std(currents), window_end - window_start + 1,
                median_val, mad_val)
    
    # 如果还是没找到，返回原始窗口
    currents = current_data[search_start_idx:search_end_idx+1]
    mean_current = np.mean(currents)
    std_current = np.std(currents)
    median_current = np.median(currents)
    mad_current = np.median(np.abs(currents - median_current))
    
    return (time_data[search_start_idx], time_data[search_end_idx],
            mean_current, std_current, search_end_idx - search_start_idx + 1,
            median_current, mad_current)


def detect_change_points(time_data, current_data, n_bkps=5):
    # PELT变化点检测
    try:
        algo = rpt.Pelt(model="rbf").fit(current_data.reshape(-1, 1))
        result = algo.predict(pen=10)
        return result[1:-1] if len(result) > 2 else []
    except Exception:
        return []


def find_steady_state_intervals_auto(time_data, current_data, min_interval_length=1.0):
    # 1. 使用梯度检测找到可能的稳态区域
    gradient = np.gradient(current_data)
    gradient_abs = np.abs(gradient)
    
    threshold = np.percentile(gradient_abs, 20)  # 从30%降低到20%
    low_gradient_mask = gradient_abs < threshold
    
    # 2. 合并相邻的低梯度区域
    steady_intervals = []
    in_interval = False
    start_idx = 0
    
    for i, is_low in enumerate(low_gradient_mask):
        if is_low and not in_interval:
            in_interval = True
            start_idx = i
        elif not is_low and in_interval:
            in_interval = False
            if i - start_idx > 5:  # 降低最小点数要求
                interval_length = time_data[i-1] - time_data[start_idx]
                if interval_length >= min_interval_length:
                    # 检查区间的稳定性
                    currents = current_data[start_idx:i]
                    median_val, mad_val, _ = calculate_robust_statistics(currents)
                    if median_val != 0:
                        relative_fluctuation = mad_val / abs(median_val)
                        if relative_fluctuation < 0.03:  # 更严格的稳定性阈值
                            steady_intervals.append((start_idx, i-1))
    
    if in_interval and len(current_data) - start_idx > 5:
        interval_length = time_data[-1] - time_data[start_idx]
        if interval_length >= min_interval_length:
            currents = current_data[start_idx:]
            median_val, mad_val, _ = calculate_robust_statistics(currents)
            if median_val != 0:
                relative_fluctuation = mad_val / abs(median_val)
                if relative_fluctuation < 0.03:
                    steady_intervals.append((start_idx, len(current_data)-1))
    
    # 3. 过滤掉重叠的区间
    if len(steady_intervals) > 1:
        filtered_intervals = []
        steady_intervals.sort(key=lambda x: x[0])  # 按开始时间排序
        
        current_start, current_end = steady_intervals[0]
        for i in range(1, len(steady_intervals)):
            next_start, next_end = steady_intervals[i]
            
            if current_end < next_start:
                filtered_intervals.append((current_start, current_end))
                current_start, current_end = next_start, next_end
            else:
                # 如果重叠，选择更稳定的区间
                currents1 = current_data[current_start:current_end+1]
                currents2 = current_data[next_start:next_end+1]
                median1, mad1, _ = calculate_robust_statistics(currents1)
                median2, mad2, _ = calculate_robust_statistics(currents2)
                
                if median1 != 0 and median2 != 0:
                    stability1 = mad1 / abs(median1)
                    stability2 = mad2 / abs(median2)
                    # 选择更稳定的区间
                    if stability1 < stability2:
                        # 保持current区间
                        pass
                    else:
                        current_start, current_end = next_start, next_end
                else:
                    # 选择更长的区间
                    if (current_end - current_start) > (next_end - next_start):
                        pass
                    else:
                        current_start, current_end = next_start, next_end
        
        filtered_intervals.append((current_start, current_end))
        steady_intervals = filtered_intervals
    
    return steady_intervals


def read_it_data(file_path):
    
    encodings = ['utf-8', 'gbk', 'latin-1', 'cp1252']
    
    for encoding in encodings:
        try:
            with open(file_path, 'r', encoding=encoding) as f:
                lines = f.readlines()
            
            
            data_start = -1
            for idx, line in enumerate(lines):
                if "Time/sec" in line and "Current/A" in line:
                    data_start = idx
                    break
                elif "Time/sec" in line:
                    data_start = idx
                    break
                elif idx > 5 and line.strip() and line.strip()[0].isdigit():
                    data_start = idx
                    break
            
            if data_start == -1:
                data_start = 0
            
            data = []
            for line in lines[data_start:]:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                
                separators = [',', ';', '\t']
                for sep in separators:
                    parts = line.split(sep)
                    if len(parts) >= 2:
                        cleaned_parts = []
                        for part in parts:
                            part = part.strip()
                            for char in ['"', "'", '\t', '\n', '\r']:
                                part = part.replace(char, "")
                            cleaned_parts.append(part)
                        
                        row_data = []
                        for part in cleaned_parts[:2]:
                            try:
                                part = part.replace('e+', 'E').replace('e-', 'E-')
                                num = float(part)
                                row_data.append(num)
                            except:
                                break
                        
                        if len(row_data) == 2:
                            data.append(row_data)
                            break
            
            if not data:
                
                continue
            
            
            df = pd.DataFrame(data, columns=['Time/sec', 'Current/A'])
            print(df.head(3).to_string())
            
            return df
            
        except UnicodeDecodeError:
            continue
        except Exception as e:
            
            continue
    
    
    return None


def calculate_response_time(time_data, current_data, transition_time, target_percentage=0.9,
                          baseline_window=3, steady_window=3):
    transition_idx = np.argmin(np.abs(time_data - transition_time))
    
    # 获取稳态前的电流平均值
    pre_start_idx = max(0, transition_idx - baseline_window)
    baseline_current = np.mean(current_data[pre_start_idx:transition_idx])
    
    # 找到稳态区域
    steady_start_idx = min(len(current_data) - 1, transition_idx + 5)
    steady_end_idx = min(len(current_data) - 1, steady_start_idx + steady_window)
    steady_current = np.mean(current_data[steady_start_idx:steady_end_idx])
    
    # 计算目标电流
    target_current = baseline_current + target_percentage * (steady_current - baseline_current)
    
    # 响应时间
    if steady_current > baseline_current:
        for i in range(transition_idx, len(current_data)):
            if current_data[i] >= target_current:
                response_time = time_data[i] - time_data[transition_idx]
                return response_time
    else:
        for i in range(transition_idx, len(current_data)):
            if current_data[i] <= target_current:
                response_time = time_data[i] - time_data[transition_idx]
                return response_time
    
    return None


def calculate_electrode_area(diameter_mm=3.0):
    diameter_cm = diameter_mm / 10.0
    radius_cm = diameter_cm / 2.0
    area_cm2 = np.pi * (radius_cm ** 2)
    return area_cm2


def calculate_sensitivity(current_change_A, concentration_mM, area_cm2):
    if concentration_mM == 0:
        return 0
    
    current_change_uA = current_change_A * 1e6
    sensitivity = current_change_uA / concentration_mM / area_cm2
    return sensitivity


def calculate_lod(baseline_std_A, sensitivity_uA_per_mM_cm2, area_cm2):
    if sensitivity_uA_per_mM_cm2 == 0:
        return 0
    
    baseline_std_uA = baseline_std_A * 1e6
    noise_per_area = baseline_std_uA / area_cm2
    lod = 3 * noise_per_area / sensitivity_uA_per_mM_cm2
    return lod


def format_sci_notation(value, std=None, decimals=2):
    if value == 0:
        if std is not None and std != 0:
            return f"0.0 ± {format_sci_notation(std, decimals=decimals)}"
        return "0.0"
    
    exponent = int(np.floor(np.log10(abs(value))))
    coefficient = value / (10 ** exponent)
    
    # 格式化系数
    if abs(coefficient) < 1:
        coeff_str = f"{coefficient:.{decimals}f}"
    else:
        coeff_str = f"{coefficient:.{decimals}f}"
    
    # 构建10的幂次部分
    if exponent == 0:
        exp_str = ""
    elif exponent == 1:
        exp_str = "×10"
    else:
        # 将指数转换为上标格式
        exp_str = f"×10^{exponent}"
    
    if std is not None and std != 0:
        # 计算标准差对应的系数
        std_coefficient = std / (10 ** exponent)
        std_str = f"{std_coefficient:.{decimals}f}"
        return f"({coeff_str} ± {std_str}){exp_str}"
    else:
        return f"{coeff_str}{exp_str}"


def superscript_number(n):
    superscript_map = {
        '0': '⁰', '1': '¹', '2': '²', '3': '³', '4': '⁴',
        '5': '⁵', '6': '⁶', '7': '⁷', '8': '⁸', '9': '⁹',
        '-': '⁻'
    }
    return ''.join(superscript_map[ch] for ch in str(n))


def calculate_two_segment_linear_fit(concentrations, current_changes, r_squared_threshold=0.99, 
                                    min_points_segment1=5, parent_window=None):
    n = len(concentrations)
    if n < 4:
        return None, None
    
    # 转换为numpy数组
    concentrations = np.asarray(concentrations)
    current_changes = np.asarray(current_changes)
    
    segment1 = None
    segment2 = None
    
    # === 第一段拟合 ===
    # 弹出窗口让用户自定义最小点数
    if parent_window is not None:
        if hasattr(parent_window, 'lift'):
            parent_window.lift()
            parent_window.focus_force()
        min_points = simpledialog.askinteger("第一段最小点数",
                                           f"请输入第一段拟合的最小点数 (2-{n}):",
                                           parent=parent_window,
                                           minvalue=2,
                                           maxvalue=n,
                                           initialvalue=min_points_segment1)
        if min_points is None:  # 用户取消
            return None, None
        min_points_segment1 = min_points
    
    # 初始取最小点数
    initial_points = min(min_points_segment1, n)
    best_r2 = 0
    best_end_idx = initial_points - 1
    
    # 初始拟合
    conc_subset = concentrations[:initial_points]
    current_subset = current_changes[:initial_points]
    
    if len(conc_subset) >= 2:
        slope, intercept, r_value, p_value, std_err = stats.linregress(conc_subset, current_subset)
        r_squared = r_value ** 2
        
        if r_squared >= r_squared_threshold:
            best_r2 = r_squared
            best_end_idx = initial_points - 1
    
    # 逐步加点
    for i in range(initial_points, n):
        conc_subset = concentrations[:i+1]
        current_subset = current_changes[:i+1]
        
        slope, intercept, r_value, p_value, std_err = stats.linregress(conc_subset, current_subset)
        r_squared = r_value ** 2
        
        if r_squared >= r_squared_threshold:
            best_r2 = r_squared
            best_end_idx = i
        else:
            # R²<0.99，停止加点
            break
    
    if best_end_idx >= 5:  # 至少有5个点
        # 计算最终统计量
        conc_final = concentrations[:best_end_idx+1]
        current_final = current_changes[:best_end_idx+1]
        
        slope, intercept, r_squared, std_err, slope_std, intercept_std = perform_linear_fit(conc_final, current_final)
        
        if slope is not None:
            segment1 = {
                'start_idx': 0,
                'end_idx': best_end_idx,
                'slope': slope,
                'intercept': intercept,
                'slope_std': slope_std,
                'intercept_std': intercept_std,
                'r_squared': r_squared,
                'std_err': std_err,
                'concentrations': conc_final,
                'currents': current_final
            }
    
    # === 第二段拟合 ===
    if segment1 is not None and best_end_idx < n - 4:
        # 从第一段拟合失败的点开始
        start_idx_2 = best_end_idx + 1
        
        # 至少需要4个点
        if n - start_idx_2 >= 4:
            # 尝试不同的结束点
            best_r2_2 = 0
            best_end_idx_2 = start_idx_2 + 3  # 初始4个点
            
            # 初始拟合(4个点)
            conc_subset = concentrations[start_idx_2:best_end_idx_2+1]
            current_subset = current_changes[start_idx_2:best_end_idx_2+1]
            
            if len(conc_subset) >= 2:
                slope, intercept, r_value, p_value, std_err = stats.linregress(conc_subset, current_subset)
                r_squared = r_value ** 2
                
                if r_squared >= r_squared_threshold:
                    best_r2_2 = r_squared
            
            # 逐步加点
            for i in range(best_end_idx_2 + 1, n):
                conc_subset = concentrations[start_idx_2:i+1]
                current_subset = current_changes[start_idx_2:i+1]
                
                slope, intercept, r_value, p_value, std_err = stats.linregress(conc_subset, current_subset)
                r_squared = r_value ** 2
                
                if r_squared >= r_squared_threshold:
                    best_r2_2 = r_squared
                    best_end_idx_2 = i
                else:
                    break
            
            if best_r2_2 >= r_squared_threshold:
                # 计算最终统计量
                conc_final = concentrations[start_idx_2:best_end_idx_2+1]
                current_final = current_changes[start_idx_2:best_end_idx_2+1]
                
                slope, intercept, r_squared, std_err, slope_std, intercept_std = perform_linear_fit(conc_final, current_final)
                
                if slope is not None:
                    segment2 = {
                        'start_idx': start_idx_2,
                        'end_idx': best_end_idx_2,
                        'slope': slope,
                        'intercept': intercept,
                        'slope_std': slope_std,
                        'intercept_std': intercept_std,
                        'r_squared': r_squared,
                        'std_err': std_err,
                        'concentrations': conc_final,
                        'currents': current_final
                    }
    
    return segment1, segment2


def calculate_linear_range(concentrations, current_changes, r_squared_threshold=0.995):
    if len(concentrations) < 3:
        return min(concentrations), max(concentrations)
    
    best_range = (concentrations[0], concentrations[-1])
    best_r_squared = 0
    
    for i in range(len(concentrations)):
        for j in range(i+2, len(concentrations)+1):
            conc_subset = concentrations[i:j]
            current_subset = current_changes[i:j]
            
            if len(conc_subset) < 2:
                continue
            
            slope, intercept, r_value, p_value, std_err = stats.linregress(conc_subset, current_subset)
            r_squared = r_value ** 2
            
            if r_squared >= r_squared_threshold and r_squared > best_r_squared:
                best_r_squared = r_squared
                best_range = (conc_subset[0], conc_subset[-1])
    
    return best_range, best_r_squared


def perform_linear_fit(concentrations, current_changes):
    # 确保numpy数组
    concentrations = np.asarray(concentrations)
    current_changes = np.asarray(current_changes)
    
    if len(concentrations) < 2:
        return None, None, None, None, None, None
    
    try:
        slope, intercept, r_value, p_value, std_err = stats.linregress(concentrations, current_changes)
        r_squared = r_value ** 2
        
        # 计算斜率和截距的标准差
        n = len(concentrations)
        x_mean = np.mean(concentrations)
        y_mean = np.mean(current_changes)
        
        # 残差平方和
        residuals = current_changes - (slope * concentrations + intercept)
        residual_sum_squares = np.sum(residuals ** 2)
        
        Sxx = np.sum((concentrations - x_mean) ** 2)
        
        if n > 2 and Sxx > 0:
            slope_std = np.sqrt(residual_sum_squares / ((n - 2) * Sxx))
            intercept_std = slope_std * np.sqrt(np.sum(concentrations ** 2) / n)
        else:
            slope_std = 0
            intercept_std = 0
        
        return slope, intercept, r_squared, std_err, slope_std, intercept_std
    except Exception as e:
        
        return None, None, None, None, None, None


def calculate_residuals(concentrations, current_changes, slope, intercept):
    # 确保输入是 numpy数组
    concentrations = np.asarray(concentrations)
    current_changes = np.asarray(current_changes)
    
    predicted = slope * concentrations + intercept
    residuals = current_changes - predicted
    
    return residuals


class PlotWindow:
    
    def __init__(self, parent, title, figsize=(8, 6), dpi=100):
        self.parent = parent
        self.title = title

        tk._default_root = parent.winfo_toplevel()

        # 独立窗口
        self.window = tk.Toplevel(parent)
        self.window.title(title)
        self.window.geometry("900x700")
        self.window.lift()
        self.window.focus_force()

        # 绑定关闭事件
        self.window.protocol("WM_DELETE_WINDOW", self.on_close)
        
        # Matplotlib图形
        self.fig = Figure(figsize=figsize, dpi=dpi)
        self.ax = self.fig.add_subplot(111)
        
        # Canvas
        self.canvas = FigureCanvasTkAgg(self.fig, master=self.window)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # 工具栏
        self.toolbar = NavigationToolbar2Tk(self.canvas, self.window)
        self.toolbar.update()
        
        # 控制面板
        self.create_control_panel()

        # 渲染后绘制
        self.window.update_idletasks()
        self.window.update()

        # 绘制图表
        self.plot()
    
    def create_control_panel(self):
        control_frame = ttk.Frame(self.window)
        control_frame.pack(fill=tk.X, padx=5, pady=5)
        
        # 第一部分：常用操作按钮
        action_frame = ttk.Frame(control_frame)
        action_frame.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 10))
        
        # 放大按钮
        zoom_button = ttk.Button(action_frame, text="放大",
                                command=self.zoom_in, width=8)
        zoom_button.pack(side=tk.LEFT, padx=2)
        
        # 缩小按钮
        zoom_out_button = ttk.Button(action_frame, text="缩小",
                                    command=self.zoom_out, width=8)
        zoom_out_button.pack(side=tk.LEFT, padx=2)
        
        # 移动按钮
        pan_button = ttk.Button(action_frame, text="移动",
                               command=self.toggle_pan, width=8)
        pan_button.pack(side=tk.LEFT, padx=2)
        
        # 重置视图按钮
        reset_button = ttk.Button(action_frame, text="重置",
                                 command=self.reset_view, width=8)
        reset_button.pack(side=tk.LEFT, padx=2)
        
        save_button = ttk.Button(action_frame, text="保存",
                                command=self.save_figure_jpg, width=8)
        save_button.pack(side=tk.LEFT, padx=2)
        
        # 关闭按钮
        close_button = ttk.Button(action_frame, text="关闭",
                                 command=self.window.destroy, width=8)
        close_button.pack(side=tk.LEFT, padx=2)
        
        # 第二部分：高级选项
        options_frame = ttk.Frame(control_frame)
        options_frame.pack(side=tk.LEFT, fill=tk.Y)
        
        # 图例可拖动按钮
        self.legend_draggable = tk.BooleanVar(value=True)
        legend_check = ttk.Checkbutton(options_frame, text="可拖动图例",
                                      variable=self.legend_draggable,
                                      command=self.toggle_legend_draggable)
        legend_check.pack(side=tk.LEFT, padx=2)
        
        # 网格开关
        self.grid_enabled = tk.BooleanVar(value=True)
        grid_check = ttk.Checkbutton(options_frame, text="显示网格",
                                    variable=self.grid_enabled,
                                    command=self.toggle_grid)
        grid_check.pack(side=tk.LEFT, padx=2)
        
        save_excel_button = ttk.Button(control_frame, text="保存数据(Excel)",
                                      command=self.save_data_excel, width=15)
        save_excel_button.pack(side=tk.RIGHT, padx=5)
    
    def plot(self):
        pass
    
    def save_figure_jpg(self):
        try:
            file_path = filedialog.asksaveasfilename(
                defaultextension=".pdf",
                filetypes=[("PDF + PNG (both)", "*.pdf")]
            )
            if file_path:
                base = file_path.rsplit(".", 1)[0]
                paths = save_for_publication(self.fig, base)
                msg = f"Figures saved:\n  {paths[0]}\n  {paths[1]}"
                messagebox.showinfo("Saved", msg)
        except Exception as e:
            messagebox.showerror("错误", f"Save failed: {str(e)}")

    def save_data_excel(self):
        pass
    
    def toggle_legend_draggable(self):
        if hasattr(self, 'legend') and self.legend is not None:
            self.legend.set_draggable(self.legend_draggable.get())
            self.canvas.draw()
    
    def toggle_grid(self):
        self.ax.grid(self.grid_enabled.get())
        self.canvas.draw()
    
    def zoom_in(self):
        xlim = self.ax.get_xlim()
        ylim = self.ax.get_ylim()
        
        # 计算新的范围（缩小20%）
        x_range = xlim[1] - xlim[0]
        y_range = ylim[1] - ylim[0]
        
        new_xlim = (xlim[0] + 0.1 * x_range, xlim[1] - 0.1 * x_range)
        new_ylim = (ylim[0] + 0.1 * y_range, ylim[1] - 0.1 * y_range)
        
        self.ax.set_xlim(new_xlim)
        self.ax.set_ylim(new_ylim)
        self.canvas.draw()
    
    def zoom_out(self):
        xlim = self.ax.get_xlim()
        ylim = self.ax.get_ylim()
        
        # 计算新的范围（扩大20%）
        x_range = xlim[1] - xlim[0]
        y_range = ylim[1] - ylim[0]
        
        new_xlim = (xlim[0] - 0.1 * x_range, xlim[1] + 0.1 * x_range)
        new_ylim = (ylim[0] - 0.1 * y_range, ylim[1] + 0.1 * y_range)
        
        self.ax.set_xlim(new_xlim)
        self.ax.set_ylim(new_ylim)
        self.canvas.draw()
    
    def toggle_pan(self):
        # 切换工具栏的平移模式
        if hasattr(self.toolbar, '_active'):
            if self.toolbar._active == 'PAN':
                # 如果当前是平移模式，则退出
                self.toolbar.pan()
            else:
                # 如果不是平移模式，则切换到平移模式
                self.toolbar.pan()
        else:
            self.toolbar.pan()
    
    def reset_view(self):
        # 调用工具栏的home方法
        if hasattr(self.toolbar, 'home'):
            self.toolbar.home()
        else:
            # 手动重置
            self.ax.relim()  # 重新计算数据范围
            self.ax.autoscale_view()  # 自动缩放视图
            self.canvas.draw()
    
    def on_close(self):
        if messagebox.askokcancel("退出", f"确定要关闭{self.title}？"):
            import matplotlib.pyplot as plt
            if hasattr(self, 'fig'):
                plt.close(self.fig)
            self.window.destroy()

class MainPlotWindow(PlotWindow):
    
    def __init__(self, parent, time_data, current_data, file_name, selected_regions, xlim=None):
        self.time_data = time_data
        self.current_data = current_data
        self.file_name = file_name
        self.selected_regions = selected_regions
        self._xlim = xlim
        self.legend = None

        super().__init__(parent, f"i-t Curve - {file_name}")
    
    def plot(self):
        self.ax.clear()
        self.ax.plot(self.time_data, self.current_data, 'b-',
                    linewidth=1.5, alpha=0.8, label='Original data')
        
        # 绘制已选区间
        colors = plt.cm.tab10(np.linspace(0, 1, 10))
        legend_patches = []
        
        for i, region in enumerate(self.selected_regions):
            xmin, xmax = region['time_range']
            color = colors[i % len(colors)]
            
            # 绘制区间背景
            self.ax.axvspan(xmin, xmax, alpha=0.2, color=color)
            
            # 绘制平均值线
            self.ax.hlines(y=region['mean_current'], xmin=xmin, xmax=xmax,
                          colors=color, linewidth=2, linestyle='-')
            
            # 添加图例项
            mean_val = region['mean_current']
            conc_val = region.get('concentration', None)
            conc_str = f'{conc_val} mM' if conc_val is not None else ''
            legend_label = f'Region {i+1}\n{mean_val:.2e} A'
            if conc_str:
                legend_label += f'\n({conc_str})'
            legend_patches.append(mpatches.Patch(color=color, alpha=0.2,
                                                label=legend_label))

            # 标注 — 放在图顶部，不挡曲线
            label_text = f'R{i+1}: {conc_str}  {mean_val:.2e} A'
            ylim = self.ax.get_ylim()
            label_y = ylim[1] - (ylim[1] - ylim[0]) * 0.05 * (i + 1)
            self.ax.text((xmin + xmax) / 2, label_y,
                        label_text, ha='center', va='top', fontsize=FONT['ui_normal'] - 1,
                        fontname='Times New Roman', color=color,
                        bbox=dict(boxstyle="round,pad=0.2", fc='white', ec=color, alpha=0.85))
        
        self.ax.set_xlabel('Time (s)', fontsize=FONT['axis_label'], fontname='Times New Roman')
        self.ax.set_ylabel('Current (A)', fontsize=FONT['axis_label'], fontname='Times New Roman')
        self.ax.set_title(f'i-t Curve - {self.file_name}',
                         fontsize=FONT['title'], fontweight='bold', fontname='Times New Roman')
        self.ax.grid(True, alpha=0.3, linestyle='--')
        
        if legend_patches:
            self.legend = self.ax.legend(handles=legend_patches,
                                        loc='upper right',
                                        fontsize=FONT['ui_normal'], prop={'family': 'Times New Roman'})
            self.legend.set_draggable(True)
            self.legend.set_draggable(self.legend_draggable.get())
        
        # 字体
        for label in (self.ax.get_xticklabels() + self.ax.get_yticklabels()):
            label.set_fontname('Times New Roman')
            label.set_fontsize(10)
        
        # 科学计数法
        def sci_formatter(x, p):
            if x == 0:
                return '0'
            exponent = int(np.floor(np.log10(abs(x))))
            coeff = x / 10 ** exponent
            if exponent == 0:
                return f'{coeff:.1f}'
            else:
                return f'{coeff:.1f}×10{superscript_number(exponent)}'
        
        self.ax.yaxis.set_major_formatter(FuncFormatter(sci_formatter))
        
        # 布局
        if self._xlim:
            self.ax.set_xlim(*self._xlim)
        self.fig.tight_layout()
        self.canvas.draw()

    def save_data_excel(self):
        try:
            file_path = filedialog.asksaveasfilename(
                defaultextension=".xlsx",
                filetypes=[("Excel files", "*.xlsx"), ("All files", "*.*")]
            )
            
            if file_path:
                with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                    df_original = pd.DataFrame({
                        'Time (s)': self.time_data,
                        'Current (A)': self.current_data
                    })
                    df_original.to_excel(writer, sheet_name='Original Data', index=False)
                    
                    # 保存区间数据
                    region_data = []
                    for region in self.selected_regions:
                        region_data.append({
                            'Region': region['index'],
                            'Start Time (s)': region['time_range'][0],
                            'End Time (s)': region['time_range'][1],
                            'Concentration (mM)': region['concentration'],
                            'Mean Current (A)': region['mean_current'],
                            'Std Current (A)': region['std_current'],
                            'Median Current (A)': region.get('median_current', np.nan),
                            'MAD Current (A)': region.get('mad_current', np.nan),
                            'Number of Points': region['n_points']
                        })
                    
                    df_regions = pd.DataFrame(region_data)
                    df_regions.to_excel(writer, sheet_name='Steady State Regions', index=False)
                
                messagebox.showinfo("保存成功",
                                  f"Data saved to:\n{file_path}")
        except Exception as e:
            messagebox.showerror("错误", f"Error saving data: {str(e)}")


class BarPlotWindow(PlotWindow):
    
    def __init__(self, parent, selected_regions, concentrations):
        self.selected_regions = selected_regions
        self.concentrations = concentrations
        self.legend = None
        
        super().__init__(parent, "平均电流分析", figsize=(10, 6))
    
    def plot(self):
        self.ax.clear()
        
        mean_currents = [r['mean_current'] for r in self.selected_regions]
        colors = plt.cm.tab10(np.linspace(0, 1, len(self.selected_regions)))
        
        # 创建自定义X轴标签，避免拥挤
        bar_labels = []
        for i, c in enumerate(self.concentrations):
            if i < len(self.selected_regions):
                region_info = f'R{i+1}\n({c} mM)'
                bar_labels.append(region_info)
        
        x_pos = np.arange(len(self.selected_regions))
        bar_width = 0.6
        
        bars = self.ax.bar(x_pos, mean_currents, width=bar_width,
                          color=colors, alpha=0.7, edgecolor='black')
        
        for i, (bar, current) in enumerate(zip(bars, mean_currents)):
            height = bar.get_height()
            # 根据数值正负调整标签位置
            va = 'bottom' if height >= 0 else 'top'
            offset = 0.01 * abs(height) if height != 0 else 0.001
            y_pos = height + offset if height >= 0 else height - offset
            
            # 格式化电流值为科学计数法
            if current == 0:
                current_str = '0'
            else:
                exponent = int(np.floor(np.log10(abs(current))))
                coeff = current / 10 ** exponent
                if exponent == 0:
                    current_str = f'{coeff:.2f} A'
                else:
                    current_str = f'{coeff:.2f}×10{superscript_number(exponent)} A'
            
            self.ax.text(bar.get_x() + bar.get_width() / 2, y_pos,
                        current_str, ha='center', fontsize=FONT['ui_normal'], fontname='Times New Roman', va=va)
        
        self.ax.set_xlabel('Region (Concentration mM)', fontsize=FONT['axis_label'], fontname='Times New Roman')
        self.ax.set_ylabel('Average Current (A)', fontsize=FONT['axis_label'], fontname='Times New Roman')
        self.ax.set_title('Average Current in Each Region',
                         fontsize=FONT['title'], fontweight='bold', fontname='Times New Roman')
        self.ax.set_xticks(x_pos)
        self.ax.set_xticklabels(bar_labels, fontsize=FONT['ui_normal'], fontname='Times New Roman')
        
        # 自动调整Y轴范围
        y_min, y_max = self.ax.get_ylim()
        margin = 0.1 * (y_max - y_min)
        self.ax.set_ylim(y_min - margin, y_max + margin)
        self.ax.grid(True, alpha=0.3, axis='y')
        
        def sci_formatter(x, p):
            if x == 0:
                return '0'
            exponent = int(np.floor(np.log10(abs(x))))
            coeff = x / 10 ** exponent
            if exponent == 0:
                return f'{coeff:.1f}'
            else:
                return f'{coeff:.1f}×10{superscript_number(exponent)}'
        
        self.ax.yaxis.set_major_formatter(FuncFormatter(sci_formatter))
        
        # 添加图例
        legend_patches = []
        for i, region in enumerate(self.selected_regions):
            legend_patches.append(mpatches.Patch(color=colors[i],
                                                label=f'Region {i+1}: {region["concentration"]} mM'))
        
        if legend_patches:
            self.legend = self.ax.legend(handles=legend_patches,
                                        loc='upper right',
                                        fontsize=FONT['ui_normal'], prop={'family': 'Times New Roman'})
            self.legend.set_draggable(True)
            self.legend.set_draggable(self.legend_draggable.get())
        
        # 字体
        for label in (self.ax.get_xticklabels() + self.ax.get_yticklabels()):
            label.set_fontname('Times New Roman')
            label.set_fontsize(10)
        
        # 布局
        self.fig.tight_layout()
        self.canvas.draw()
    
    def save_data_excel(self):
        try:
            file_path = filedialog.asksaveasfilename(
                defaultextension=".xlsx",
                filetypes=[("Excel files", "*.xlsx"), ("All files", "*.*")]
            )
            
            if file_path:
                # 创建数据表格
                data = []
                for i, region in enumerate(self.selected_regions):
                    data.append({
                        'Region': region['index'],
                        'Concentration (mM)': region['concentration'],
                        'Start Time (s)': region['time_range'][0],
                        'End Time (s)': region['time_range'][1],
                        'Average Current (A)': region['mean_current'],
                        'Standard Deviation (A)': region['std_current'],
                        'Median Current (A)': region.get('median_current', np.nan),
                        'MAD Current (A)': region.get('mad_current', np.nan),
                        'Number of Points': region['n_points']
                    })
                
                df = pd.DataFrame(data)
                df.to_excel(file_path, index=False)
                
                messagebox.showinfo("保存成功",
                                  f"Data saved to:\n{file_path}")
        except Exception as e:
            messagebox.showerror("错误", f"Error saving data: {str(e)}")


class CalibrationPlotWindow(tk.Toplevel):
    
    def __init__(self, parent, concentrations, current_changes, current_stds,
                 electrode_area_cm2, baseline_std, time_data=None, current_data=None):
        super().__init__(parent)
        tk._default_root = self.winfo_toplevel()

        self.concentrations = concentrations
        self.current_changes = current_changes
        self.current_stds = current_stds
        self.electrode_area_cm2 = electrode_area_cm2
        self.baseline_std = baseline_std
        self.time_data = time_data
        self.current_data = current_data
        
        # 第一段最小点数，默认5
        self.min_points_segment1 = 5
        
        self.title("校准曲线分析")
        self.geometry("1200x800")
        
        # 绑定关闭事件
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        
        self.minsize(1000, 700)
        
        main_container = ttk.Frame(self)
        main_container.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        self.fig = Figure(figsize=(12, 8), dpi=100)
        self.canvas = FigureCanvasTkAgg(self.fig, master=main_container)
        self.canvas_widget = self.canvas.get_tk_widget()
        
        self.create_top_control_panel(main_container)
        
        self.create_navigation_toolbar(main_container)
        
        self.canvas_widget.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        self.create_subplot_control_panel(main_container)
        
        self.create_bottom_panel(main_container)

        # 渲染后绘制
        self.update_idletasks()
        self.update()

        # 绘制初始图表
        self.plot()
        
        # 存储子图切换状态
        self.current_subplot_index = 0
        
    def create_top_control_panel(self, parent):
        top_frame = ttk.LabelFrame(parent, text="主控制面板", padding=10)
        top_frame.pack(fill=tk.X, padx=5, pady=(0, 5))
        
        left_frame = ttk.Frame(top_frame)
        left_frame.pack(side=tk.LEFT, fill=tk.X, expand=True)
        
        save_jpg_button = ttk.Button(left_frame, text="导出JPG",
                                    command=self.save_figure_jpg, width=12)
        save_jpg_button.pack(side=tk.LEFT, padx=2)
        
        save_excel_button = ttk.Button(left_frame, text="导出Excel",
                                      command=self.save_data_excel, width=12)
        save_excel_button.pack(side=tk.LEFT, padx=2)
        
        save_current_button = ttk.Button(left_frame, text="保存当前视图",
                                        command=self.save_current_view, width=12)
        save_current_button.pack(side=tk.LEFT, padx=2)
        
        # 分隔符
        ttk.Separator(left_frame, orient=tk.VERTICAL).pack(side=tk.LEFT, padx=10, fill=tk.Y)
        
        right_frame = ttk.Frame(top_frame)
        right_frame.pack(side=tk.RIGHT, fill=tk.Y)
        
        min_points_button = ttk.Button(right_frame, text="设置第一段最小点数",
                                      command=self.set_min_points, width=15)
        min_points_button.pack(side=tk.LEFT, padx=2)
        
        self.min_points_label = ttk.Label(right_frame,
                                        text=f'最小点数: {self.min_points_segment1}')
        self.min_points_label.pack(side=tk.LEFT, padx=2)
        
        update_button = ttk.Button(right_frame, text="更新图表",
                                  command=self.update_plot, width=10)
        update_button.pack(side=tk.LEFT, padx=2)
        
        # 子图选择下拉框
        ttk.Label(right_frame, text="当前子图:").pack(side=tk.LEFT, padx=(10, 2))
        
        self.current_subplot_var = tk.StringVar(value="主校准曲线")
        
        # 子图选择下拉框
        subplot_combo = ttk.Combobox(right_frame, 
                                     textvariable=self.current_subplot_var,
                                     values=["主校准曲线", "残差图", "残差分布"],
                                     state="readonly", width=12)
        subplot_combo.pack(side=tk.LEFT, padx=2)
        subplot_combo.bind("<<ComboboxSelected>>", self.switch_subplot)
    
    def create_navigation_toolbar(self, parent):
        toolbar_main_frame = ttk.LabelFrame(parent, text="导航工具栏", padding=5)
        toolbar_main_frame.pack(fill=tk.X, padx=5, pady=(0, 5))
        
        standard_toolbar_frame = ttk.Frame(toolbar_main_frame)
        standard_toolbar_frame.pack(fill=tk.X, pady=(0, 5))
        
        ttk.Label(standard_toolbar_frame, text="标准工具:").pack(side=tk.LEFT, padx=(0, 5))
        
        self.toolbar = NavigationToolbar2Tk(self.canvas, standard_toolbar_frame)
        self.toolbar.update()
        
        ttk.Separator(toolbar_main_frame, orient=tk.HORIZONTAL).pack(fill=tk.X, pady=5)
        
        # 第二部分：自定义导航按钮
        custom_toolbar_frame = ttk.Frame(toolbar_main_frame)
        custom_toolbar_frame.pack(fill=tk.X)
        
        ttk.Label(custom_toolbar_frame, text="自定义工具:").pack(side=tk.LEFT, padx=(0, 5))
        
        # 自定义按钮列表
        custom_buttons = [
            ("重置视图", self.reset_view, 10),
            ("缩放全部", self.zoom_to_fit_all, 10),
            ("← 上一个子图", self.previous_subplot, 12),
            ("下一个子图 →", self.next_subplot, 12),
            ("保存当前视图", self.save_current_view, 12),
            ("帮助", self.show_help, 8),
        ]
        
        for text, command, width in custom_buttons:
            btn = ttk.Button(custom_toolbar_frame, text=text, 
                           command=command, width=width)
            btn.pack(side=tk.LEFT, padx=2)
        
        self.toolbar_visible = True
        self.toggle_toolbar_button = ttk.Button(custom_toolbar_frame, 
                                              text="隐藏工具栏", 
                                              command=self.toggle_toolbar, 
                                              width=10)
        self.toggle_toolbar_button.pack(side=tk.RIGHT, padx=(20, 0))
    
    def create_subplot_control_panel(self, parent):
        self.subplot_panel = ttk.LabelFrame(parent, text="子图控制面板", padding=10)
        self.subplot_panel.pack(fill=tk.X, padx=5, pady=5)
        
        # 创建3个子图的控制面板
        subplot_names = ["主校准曲线", "残差图", "残差分布"]
        self.subplot_frames = []
        
        for i, name in enumerate(subplot_names):
            frame = ttk.LabelFrame(self.subplot_panel, text=f"子图 {i+1}: {name}", padding=5)
            frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=2, pady=2)
            self.subplot_frames.append(frame)
            
            button_frame = ttk.Frame(frame)
            button_frame.pack(fill=tk.X, pady=2)
            
            # 放大按钮
            zoom_in_btn = ttk.Button(button_frame, text="放大", 
                                   command=lambda idx=i: self.zoom_in_subplot(idx), 
                                   width=6)
            zoom_in_btn.pack(side=tk.LEFT, padx=1)
            
            # 缩小按钮
            zoom_out_btn = ttk.Button(button_frame, text="缩小", 
                                    command=lambda idx=i: self.zoom_out_subplot(idx), 
                                    width=6)
            zoom_out_btn.pack(side=tk.LEFT, padx=1)
            
            # 移动按钮
            move_btn = ttk.Button(button_frame, text="移动", 
                                command=lambda idx=i: self.enable_pan_subplot(idx), 
                                width=6)
            move_btn.pack(side=tk.LEFT, padx=1)
            
            # 重置按钮
            reset_btn = ttk.Button(button_frame, text="重置", 
                                 command=lambda idx=i: self.reset_subplot(idx), 
                                 width=6)
            reset_btn.pack(side=tk.LEFT, padx=1)
            
            save_btn = ttk.Button(button_frame, text="保存", 
                                command=lambda idx=i: self.save_subplot(idx), 
                                width=6)
            save_btn.pack(side=tk.LEFT, padx=1)
            
            # 关闭子图按钮
            close_btn = ttk.Button(button_frame, text="关闭", 
                                 command=lambda idx=i: self.close_subplot(idx), 
                                width=6)
            close_btn.pack(side=tk.LEFT, padx=1)
    
    def create_bottom_panel(self, parent):
        bottom_frame = ttk.Frame(parent)
        bottom_frame.pack(fill=tk.X, padx=5, pady=(5, 0))
        
        # 图例可拖动按钮
        self.legend_draggable = tk.BooleanVar(value=True)
        legend_check = ttk.Checkbutton(bottom_frame, text="可拖动图例",
                                      variable=self.legend_draggable,
                                      command=self.toggle_legend_draggable)
        legend_check.pack(side=tk.LEFT, padx=5)
        
        self.grid_enabled = tk.BooleanVar(value=True)
        grid_check = ttk.Checkbutton(bottom_frame, text="显示网格",
                                    variable=self.grid_enabled,
                                    command=self.toggle_grid)
        grid_check.pack(side=tk.LEFT, padx=5)
        
        # 状态标签
        self.status_var = tk.StringVar(value="就绪")
        status_label = ttk.Label(bottom_frame, textvariable=self.status_var,
                                relief=tk.SUNKEN, anchor=tk.W, width=30)
        status_label.pack(side=tk.LEFT, padx=5, fill=tk.X, expand=True)
        
        # 关闭按钮
        close_button = ttk.Button(bottom_frame, text="关闭窗口",
                                 command=self.destroy, width=12)
        close_button.pack(side=tk.RIGHT, padx=5)
    
    def zoom_in_subplot(self, subplot_idx):
        axes = self.fig.get_axes()
        if 0 <= subplot_idx < len(axes):
            # 获取当前子图的坐标轴范围
            xlim = axes[subplot_idx].get_xlim()
            ylim = axes[subplot_idx].get_ylim()
            
            # 计算新的范围（缩小20%）
            x_range = xlim[1] - xlim[0]
            y_range = ylim[1] - ylim[0]
            
            new_xlim = (xlim[0] + 0.1*x_range, xlim[1] - 0.1*x_range)
            new_ylim = (ylim[0] + 0.1*y_range, ylim[1] - 0.1*y_range)
            
            # 设置新范围
            axes[subplot_idx].set_xlim(new_xlim)
            axes[subplot_idx].set_ylim(new_ylim)
            
            # 重新绘制
            self.canvas.draw()

    def zoom_out_subplot(self, subplot_idx):
        axes = self.fig.get_axes()
        if 0 <= subplot_idx < len(axes):
            # 获取当前子图的坐标轴范围
            xlim = axes[subplot_idx].get_xlim()
            ylim = axes[subplot_idx].get_ylim()
            
            # 计算新的范围（扩大20%）
            x_range = xlim[1] - xlim[0]
            y_range = ylim[1] - ylim[0]
            
            new_xlim = (xlim[0] - 0.1*x_range, xlim[1] + 0.1*x_range)
            new_ylim = (ylim[0] - 0.1*y_range, ylim[1] + 0.1*y_range)
            
            # 设置新范围
            axes[subplot_idx].set_xlim(new_xlim)
            axes[subplot_idx].set_ylim(new_ylim)
            
            # 重新绘制
            self.canvas.draw()
            if hasattr(self, 'status_var'):
    
    def save_subplot(self, subplot_idx):
        axes = self.fig.get_axes()
        if 0 <= subplot_idx < len(axes):
            try:
                file_path = filedialog.asksaveasfilename(
                    defaultextension=".png",
                    filetypes=[
                        ("PNG文件", "*.png"), 
                        ("JPG文件", "*.jpg"), 
                        ("PDF文件", "*.pdf"), 
                        ("SVG文件", "*.svg"),
                        ("所有文件", "*.*")
                    ],
                    title=f"保存子图 {subplot_idx+1}"
                )
                
                if file_path:
                    # 获取文件扩展名
                    ext = os.path.splitext(file_path)[1].lower()
                    
                    # 创建临时图形
                    temp_fig = Figure(figsize=(8, 6), dpi=100)
                    temp_ax = temp_fig.add_subplot(111)
                    
                    # 获取原始子图
                    original_ax = axes[subplot_idx]
                    
                    # 复制基本属性
                    temp_ax.set_title(original_ax.get_title(), fontsize=FONT['title'], 
                                     fontweight='bold', fontname='Times New Roman')
                    temp_ax.set_xlabel(original_ax.get_xlabel(), fontsize=FONT['axis_label'], 
                                      fontname='Times New Roman')
                    temp_ax.set_ylabel(original_ax.get_ylabel(), fontsize=FONT['axis_label'], 
                                      fontname='Times New Roman')
                    
                    # 复制线条
                    for line in original_ax.lines:
                        temp_ax.plot(line.get_xdata(), line.get_ydata(), 
                                   color=line.get_color(), 
                                   linestyle=line.get_linestyle(),
                                   linewidth=line.get_linewidth(),
                                   label=line.get_label())
                    
                    # 复制散点
                    for collection in original_ax.collections:
                        offsets = collection.get_offsets()
                        if len(offsets) > 0:
                            temp_ax.scatter(offsets[:, 0], offsets[:, 1],
                                         s=collection.get_sizes() if hasattr(collection, 'get_sizes') else 20,
                                         c=collection.get_facecolors(),
                                         edgecolors=collection.get_edgecolors(),
                                         label=collection.get_label())
                    
                    # 设置坐标轴范围
                    temp_ax.set_xlim(original_ax.get_xlim())
                    temp_ax.set_ylim(original_ax.get_ylim())
                    
                    if original_ax.get_legend():
                        handles, labels = original_ax.get_legend_handles_labels()
                        if handles and labels:
                            # 计算图例项数，决定分几列
                            n_handles = len(handles)
                            ncol = 2 if n_handles > 4 else 1
                            temp_ax.legend(handles, labels, loc='best', 
                                         fontsize=FONT['ui_normal'], prop={'family': 'Times New Roman'},
                                         ncol=ncol)
                    
                    # 设置网格
                    temp_ax.grid(original_ax.get_gridspec() is not None, alpha=0.3)
                    
                    for label in (temp_ax.get_xticklabels() + temp_ax.get_yticklabels()):
                        label.set_fontname("Times New Roman")
                        label.set_fontsize(9)
                    
                    # 布局
                    temp_fig.tight_layout()
                    
                    # 保存图片
                    dpi = 300
                    if ext in ['.jpg', '.jpeg']:
                        temp_fig.savefig(file_path, dpi=dpi, bbox_inches='tight', format='jpeg')
                    elif ext == '.png':
                        temp_fig.savefig(file_path, dpi=dpi, bbox_inches='tight', format='png')
                    elif ext == '.pdf':
                        temp_fig.savefig(file_path, dpi=dpi, bbox_inches='tight', format='pdf')
                    elif ext == '.svg':
                        temp_fig.savefig(file_path, dpi=dpi, bbox_inches='tight', format='svg')
                    else:
                        temp_fig.savefig(file_path, dpi=dpi, bbox_inches='tight', format='png')
                    
                    messagebox.showinfo("保存成功", f"子图 {subplot_idx+1} 已保存到:\n{file_path}")
                    if hasattr(self, 'status_var'):
                    
            except Exception as e:
                messagebox.showerror("错误", f"保存子图时出错: {str(e)}")
                    self.status_var.set("保存子图失败")
    
    def enable_pan_subplot(self, subplot_idx):
        axes = self.fig.get_axes()
        if 0 <= subplot_idx < len(axes):
            # 切换到指定子图
            subplot_names = ["主校准曲线", "残差图", "残差分布"]
            if subplot_idx < len(subplot_names):
                self.current_subplot_var.set(subplot_names[subplot_idx])
                self.switch_subplot()
            
            # 激活平移模式
            self.toolbar.pan()
            
            if hasattr(self, 'status_var'):
    
    def reset_subplot(self, subplot_idx):
        axes = self.fig.get_axes()
        if 0 <= subplot_idx < len(axes):
            # 重置子图视图
            axes[subplot_idx].relim()
            axes[subplot_idx].autoscale()
            
            # 重新绘制
            self.canvas.draw()
            
            if hasattr(self, 'status_var'):
    
    def close_subplot(self, subplot_idx):
        axes = self.fig.get_axes()
        if 0 <= subplot_idx < len(axes) and len(axes) > 1:
            if messagebox.askyesno("确认", f"确定要关闭子图 {subplot_idx+1} 吗？"):
                # 清除子图
                axes[subplot_idx].clear()
                axes[subplot_idx].set_visible(False)
                
                # 重新布局
                self.fig.tight_layout()
                
                # 重新绘制
                self.canvas.draw()
                
                self.update_subplot_controls()
                
                if hasattr(self, 'status_var'):
        elif len(axes) <= 1:
            messagebox.showwarning("警告", "至少需要保留一个子图")
    
    def update_subplot_controls(self):
        if hasattr(self, 'subplot_panel'):
            self.subplot_panel.destroy()
            self.create_subplot_control_panel(self.subplot_panel.master)
    
    def switch_subplot(self, event=None):
        subplot_name = self.current_subplot_var.get()
        
        axes = self.fig.get_axes()
        
        if not axes:
            return
        
        # 根据子图名称选择对应的轴
        if subplot_name == "主校准曲线" and len(axes) > 0:
            self.fig.set_axes(axes[0])
            self.current_subplot_index = 0
        elif subplot_name == "残差图" and len(axes) > 1:
            self.fig.set_axes(axes[1])
            self.current_subplot_index = 1
        elif subplot_name == "残差分布" and len(axes) > 2:
            self.fig.set_axes(axes[2])
            self.current_subplot_index = 2
        
        self.canvas.draw_idle()
        if hasattr(self, 'status_var'):
    
    def previous_subplot(self):
        axes = self.fig.get_axes()
        if not axes:
            return
        
        prev_index = (self.current_subplot_index - 1) % len(axes)
        
        self.current_subplot_index = prev_index
        
        # 切换到上一个轴
        self.fig.set_axes(axes[prev_index])
        
        # 更新下拉框显示
        subplot_names = ["主校准曲线", "残差图", "残差分布"]
        if prev_index < len(subplot_names):
            self.current_subplot_var.set(subplot_names[prev_index])
        
        self.canvas.draw_idle()
        if hasattr(self, 'status_var'):
    
    def next_subplot(self):
        axes = self.fig.get_axes()
        if not axes:
            return
        
        next_index = (self.current_subplot_index + 1) % len(axes)
        
        self.current_subplot_index = next_index
        
        # 切换到下一个轴
        self.fig.set_axes(axes[next_index])
        
        # 更新下拉框显示
        subplot_names = ["主校准曲线", "残差图", "残差分布"]
        if next_index < len(subplot_names):
            self.current_subplot_var.set(subplot_names[next_index])
        
        self.canvas.draw_idle()
        if hasattr(self, 'status_var'):
    
    def reset_view(self):
        axes = self.fig.get_axes()
        if axes and 0 <= self.current_subplot_index < len(axes):
            axes[self.current_subplot_index].autoscale()
            self.canvas.draw()
            if hasattr(self, 'status_var'):
    
    def zoom_to_fit_all(self):
        axes = self.fig.get_axes()
        for ax in axes:
            ax.relim()  # 重新计算限制
            ax.autoscale()  # 自动缩放
        self.canvas.draw()
        if hasattr(self, 'status_var'):
    
    def zoom_to_fit(self):
        axes = self.fig.get_axes()
        if axes and 0 <= self.current_subplot_index < len(axes):
            axes[self.current_subplot_index].relim()  # 重新计算限制
            axes[self.current_subplot_index].autoscale()  # 自动缩放
            self.canvas.draw()
            if hasattr(self, 'status_var'):
    
    def save_current_view(self):
        try:
            file_path = filedialog.asksaveasfilename(
                defaultextension=".png",
                filetypes=[
                    ("PNG文件", "*.png"), 
                    ("JPG文件", "*.jpg"), 
                    ("PDF文件", "*.pdf"), 
                    ("SVG文件", "*.svg"),
                    ("所有文件", "*.*")
                ],
                title="保存当前视图"
            )
            
            if file_path:
                # 保存视图
                dpi = 300
                self.fig.savefig(file_path, dpi=dpi, bbox_inches='tight')
                
                messagebox.showinfo("保存成功", f"当前视图已保存到:\n{file_path}")
                if hasattr(self, 'status_var'):
        
        except Exception as e:
            messagebox.showerror("错误", f"保存视图时出错: {str(e)}")
                self.status_var.set("保存视图失败")
    
    def save_figure_jpg(self):
        try:
            file_path = filedialog.asksaveasfilename(
                defaultextension=".pdf",
                filetypes=[("PDF + PNG (both)", "*.pdf")]
            )
            if file_path:
                base = file_path.rsplit(".", 1)[0]
                paths = save_for_publication(self.fig, base)
                msg = f"Figures saved:\n  {paths[0]}\n  {paths[1]}"
                messagebox.showinfo("Saved", msg)
        except Exception as e:
            messagebox.showerror("错误", f"Save failed: {str(e)}")

    def show_help(self):
        help_text = """导航工具栏帮助:

标准工具:
- 平移/缩放: 左键平移，右键缩放
- 矩形缩放: 拖动矩形框选区域进行缩放
- 保存: 保存当前图形
- 首页: 重置到原始视图
- 前进/后退: 在视图历史中导航
- 子图配置: 配置子图参数

自定义工具:
- 重置视图: 重置当前子图为自动缩放
- 缩放全部: 缩放所有子图以适应数据
- ← 上一个子图: 切换到上一个子图
- 下一个子图 →: 切换到下一个子图
- 保存当前视图: 保存当前视图为高质量图片
- 隐藏工具栏: 切换工具栏显示/隐藏

子图控制面板:
每个子图下方都有独立的控制按钮:
- 放大: 放大当前子图
- 缩小: 缩小当前子图
- 移动: 启用平移模式
- 重置: 重置当前子图视图
- 保存: 将当前子图单独保存为图片
- 关闭: 关闭当前子图

使用提示:
1. 使用导航工具栏的标准按钮进行基本操作
2. 使用自定义按钮进行高级操作
3. 使用下拉框快速切换子图
4. 使用子图控制面板对单个子图进行精细控制切换工具栏显示/隐藏"""
        if self.toolbar_visible:
            # 隐藏工具栏
            self.toolbar.master.master.pack_forget()  # 隐藏整个工具栏框架
            self.toggle_toolbar_button.config(text="显示工具栏")
            self.toolbar_visible = False
            if hasattr(self, 'status_var'):
        else:
            self.toolbar.master.master.pack(fill=tk.X, padx=5, pady=(0, 5), before=self.canvas_widget)
            self.toggle_toolbar_button.config(text="隐藏工具栏")
            self.toolbar_visible = True
            if hasattr(self, 'status_var'):
    
    def toggle_legend_draggable(self):
        axes = self.fig.get_axes()
        for ax in axes:
            if ax.get_legend():
                ax.get_legend().set_draggable(self.legend_draggable.get())
        self.canvas.draw()
        if hasattr(self, 'status_var'):
    
    def toggle_grid(self):
        axes = self.fig.get_axes()
        for ax in axes:
            ax.grid(self.grid_enabled.get())
        self.canvas.draw()
        if hasattr(self, 'status_var'):
    
    def set_min_points(self):
        min_points = simpledialog.askinteger(
            "第一段最小点数",
            f"请输入第一段拟合的最小点数(2-{len(self.concentrations)}):",
            parent=self,
            minvalue=2,
            maxvalue=len(self.concentrations),
            initialvalue=self.min_points_segment1
        )
        
        if min_points is not None:
            self.min_points_segment1 = min_points
            self.min_points_label.config(text=f"最小点数: {self.min_points_segment1}")
            if hasattr(self, 'status_var'):
    
    def update_plot(self):
        self.plot()  # 重新绘制
            self.status_var.set("图表已更新")
    
    def plot(self):
        # 清除图形
        self.fig.clear()
        
        # 创建2x2的子图布局
        gs = GridSpec(2, 2, height_ratios=[2, 1])
        
        # 主校准曲线图
        ax_main = self.fig.add_subplot(gs[0, :])
        
        if len(self.concentrations) >= 2:
            # 使用两段式线性拟合算法
            segment1, segment2 = calculate_two_segment_linear_fit(
                self.concentrations, self.current_changes,
                r_squared_threshold=0.99,
                min_points_segment1=self.min_points_segment1,
                parent_window=self
            )
            
            # 绘制散点图
            colors = ['#FF6B6B', '#4ECDC4', '#45B7D1']  # 红色, 青色, 蓝色
            point_handles = []  # 只存储数据点的句柄
            
            # 存储方程和参数信息
            segment1_info = []
            segment2_info = []
            
            # 绘制第一段拟合的点
            if segment1 is not None:
                # 绘制误差棒
                seg1_stds = [self.current_stds[i] for i in range(segment1['start_idx'], segment1['end_idx'] + 1)]
                ax_main.errorbar(
                    segment1['concentrations'],
                    segment1['currents'],
                    yerr=seg1_stds,
                    fmt='none',
                    ecolor='#2C3E50',
                    elinewidth=1.5,
                    capsize=4,
                    capthick=1.5,
                    alpha=0.7,
                    label='_nolegend_',
                    zorder=3
                )
                
                # 绘制方块标记点
                markers1 = ax_main.scatter(
                    segment1['concentrations'],
                    segment1['currents'],
                    s=40,
                    marker='s',  # 方块
                    facecolor='white',
                    edgecolor=colors[0],
                    linewidth=1.5,
                    alpha=0.9,
                    label='Segment 1 data',
                    zorder=5
                )
                point_handles.append(markers1)
                
                # 绘制第一段拟合线
                x_fit1 = np.linspace(min(segment1['concentrations']),
                                   max(segment1['concentrations']), 100)
                y_fit1 = segment1['slope'] * x_fit1 + segment1['intercept']
                ax_main.plot(x_fit1, y_fit1, color=colors[0], linewidth=2.5, zorder=4,
                           label='_nolegend_')
                
                sensitivity_seg1 = calculate_sensitivity(segment1['slope'], 1.0, self.electrode_area_cm2)
                lod_seg1 = calculate_lod(self.baseline_std, sensitivity_seg1, self.electrode_area_cm2)
                
                # 构建第一段信息
                slope_str = format_sci_notation(segment1['slope'], segment1['slope_std'])
                intercept_str = format_sci_notation(segment1['intercept'], segment1['intercept_std'])
                
                segment1_info.append(f'Equation: y = {slope_str}·x + {intercept_str}')
                segment1_info.append(f'R² = {segment1["r_squared"]:.4f}')
                segment1_info.append(f'Range: {segment1["concentrations"][0]:.1f}-{segment1["concentrations"][-1]:.1f} mM')
                segment1_info.append(f'Sensitivity: {sensitivity_seg1:.1f} μA·mM⁻¹·cm⁻²')
                segment1_info.append(f'LOD: {lod_seg1:.3f} mM')
            
            # 绘制第二段拟合的点
            if segment2 is not None:
                # 绘制误差棒
                seg2_stds = [self.current_stds[i] for i in range(segment2['start_idx'], segment2['end_idx'] + 1)]
                ax_main.errorbar(
                    segment2['concentrations'],
                    segment2['currents'],
                    yerr=seg2_stds,
                    fmt='none',
                    ecolor='#2C3E50',
                    elinewidth=1.5,
                    capsize=4,
                    capthick=1.5,
                    alpha=0.7,
                    label='_nolegend_',
                    zorder=3
                )
                
                # 绘制方块标记点
                markers2 = ax_main.scatter(
                    segment2['concentrations'],
                    segment2['currents'],
                    s=40,
                    marker='s',  # 方块
                    facecolor='white',
                    edgecolor=colors[1],
                    linewidth=1.5,
                    alpha=0.9,
                    label='Segment 2 data',
                    zorder=5
                )
                point_handles.append(markers2)
                
                # 绘制第二段拟合线
                x_fit2 = np.linspace(min(segment2['concentrations']),
                                   max(segment2['concentrations']), 100)
                y_fit2 = segment2['slope'] * x_fit2 + segment2['intercept']
                ax_main.plot(x_fit2, y_fit2, color=colors[1], linewidth=2.5, zorder=4,
                           label='_nolegend_')
                
                sensitivity_seg2 = calculate_sensitivity(segment2['slope'], 1.0, self.electrode_area_cm2)
                lod_seg2 = calculate_lod(self.baseline_std, sensitivity_seg2, self.electrode_area_cm2)
                
                # 构建第二段信息
                slope_str = format_sci_notation(segment2['slope'], segment2['slope_std'])
                intercept_str = format_sci_notation(segment2['intercept'], segment2['intercept_std'])
                
                segment2_info.append(f'Equation: y = {slope_str}·x + {intercept_str}')
                segment2_info.append(f'R² = {segment2["r_squared"]:.4f}')
                segment2_info.append(f'Range: {segment2["concentrations"][0]:.1f}-{segment2["concentrations"][-1]:.1f} mM')
                segment2_info.append(f'Sensitivity: {sensitivity_seg2:.1f} μA·mM⁻¹·cm⁻²')
                segment2_info.append(f'LOD: {lod_seg2:.3f} mM')
            
            # 绘制未被任何段拟合的点
            fitted_indices = set()
            if segment1 is not None:
                fitted_indices.update(range(segment1['start_idx'], segment1['end_idx'] + 1))
            if segment2 is not None:
                fitted_indices.update(range(segment2['start_idx'], segment2['end_idx'] + 1))
            
            # 绘制未被拟合的点
            unfitted_concentrations = []
            unfitted_currents = []
            unfitted_stds = []
            for i in range(len(self.concentrations)):
                if i not in fitted_indices:
                    unfitted_concentrations.append(self.concentrations[i])
                    unfitted_currents.append(self.current_changes[i])
                    unfitted_stds.append(self.current_stds[i])
            
            if unfitted_concentrations:
                # 绘制误差棒
                ax_main.errorbar(
                    unfitted_concentrations,
                    unfitted_currents,
                    yerr=unfitted_stds,
                    fmt='none',
                    ecolor='#7F8C8D',
                    elinewidth=1.5,
                    capsize=4,
                    capthick=1.5,
                    alpha=0.6,
                    label='_nolegend_',
                    zorder=2
                )
                
                # 绘制叉号标记
                markers3 = ax_main.scatter(
                    unfitted_concentrations,
                    unfitted_currents,
                    s=50,
                    marker='x',  # 叉号
                    color='#7F8C8D',
                    linewidth=2,
                    alpha=0.7,
                    label='Unfitted data',
                    zorder=4
                )
                point_handles.append(markers3)
            
            if segment1 is not None:
                avg_sensitivity = calculate_sensitivity(segment1['slope'], 1.0, self.electrode_area_cm2)
                lod = calculate_lod(self.baseline_std, avg_sensitivity, self.electrode_area_cm2)
            elif segment2 is not None:
                avg_sensitivity = calculate_sensitivity(segment2['slope'], 1.0, self.electrode_area_cm2)
                lod = calculate_lod(self.baseline_std, avg_sensitivity, self.electrode_area_cm2)
            else:
                # 如果没有拟合段，计算平均灵敏度
                sensitivities = []
                for i in range(1, len(self.concentrations)):
                    sensitivity = calculate_sensitivity(
                        self.current_changes[i],
                        self.concentrations[i],
                        self.electrode_area_cm2
                    )
                    sensitivities.append(sensitivity)
                avg_sensitivity = np.mean(sensitivities) if sensitivities else 0
                lod = calculate_lod(self.baseline_std, avg_sensitivity, self.electrode_area_cm2)
            
            # 添加基准数据信息
            baseline_info = "Baseline data:"
            if self.time_data is not None and self.current_data is not None:
                time_20s_idx = np.argmin(np.abs(self.time_data - 20.0))
                time_30s_idx = np.argmin(np.abs(self.time_data - 30.0))
                if time_20s_idx < len(self.time_data) and time_30s_idx < len(self.time_data):
                    baseline_20s_10s = np.mean(self.current_data[time_20s_idx:time_30s_idx + 1])
                    baseline_20s_10s_std = np.std(self.current_data[time_20s_idx:time_30s_idx + 1])
                    baseline_info += f" 20-30s: {baseline_20s_10s:.2e}±{baseline_20s_10s_std:.2e} A"
            
            # 左上角：可拖动的方程信息框
            if segment1_info or segment2_info:
                # 创建左上角注释框
                left_column_x = 0.02
                top_column_y = 0.98
                
                if segment1_info and segment2_info:
                    # 第一段信息框
                    seg1_text = "Segment 1:\n" + "\n".join(segment1_info)
                    self.seg1_annotation = ax_main.text(left_column_x, top_column_y, seg1_text,
                                                      transform=ax_main.transAxes,
                                                      fontsize=FONT['ui_normal'], fontname='Times New Roman',
                                                      verticalalignment='top', horizontalalignment='left',
                                                      bbox=dict(boxstyle="round,pad=0.4",
                                                              fc="#f0f8ff",  # 浅蓝色背景
                                                              ec=colors[0],  # 红色边框
                                                              lw=1.5,
                                                              alpha=0.9))
                    
                    # 第二段信息框
                    seg2_text = "Segment 2:\n" + "\n".join(segment2_info)
                    self.seg2_annotation = ax_main.text(left_column_x + 0.45, top_column_y, seg2_text,
                                                      transform=ax_main.transAxes,
                                                      fontsize=FONT['ui_normal'], fontname='Times New Roman',
                                                      verticalalignment='top', horizontalalignment='left',
                                                      bbox=dict(boxstyle="round,pad=0.4",
                                                              fc="#f0fff0",  # 浅绿色背景
                                                              ec=colors[1],  # 青色边框
                                                              lw=1.5,
                                                              alpha=0.9))
                    
                    self.seg1_annotation.set_picker(True)
                    self.seg2_annotation.set_picker(True)
                    
                    def on_pick(event):
                        if event.artist in [self.seg1_annotation, self.seg2_annotation]:
                            event.artist.dragging = True
                            event.artist.start_x = event.mouseevent.xdata
                            event.artist.start_y = event.mouseevent.ydata
                    
                    def on_motion(event):
                        if event.inaxes == ax_main:
                            for annotation in [self.seg1_annotation, self.seg2_annotation]:
                                if hasattr(annotation, 'dragging') and annotation.dragging:
                                    # 计算移动距离
                                    dx = event.xdata - annotation.start_x
                                    dy = event.ydata - annotation.start_y
                                    
                                    # 获取当前位置
                                    pos = annotation.get_position()
                                    new_x = pos[0] + dx
                                    new_y = pos[1] + dy
                                    
                                    # 限制在坐标轴范围内
                                    new_x = max(0, min(new_x, 1))
                                    new_y = max(0, min(new_y, 1))
                                    
                                    # 更新位置
                                    annotation.set_position((new_x, new_y))
                                    
                                    # 更新起始位置
                                    annotation.start_x = event.xdata
                                    annotation.start_y = event.ydata
                                    
                                    # 重新绘制
                                    self.canvas.draw()
                    
                    def on_release(event):
                        for annotation in [self.seg1_annotation, self.seg2_annotation]:
                            if hasattr(annotation, 'dragging'):
                                annotation.dragging = False
                    
                    # 绑定事件
                    self.canvas.mpl_connect('pick_event', on_pick)
                    self.canvas.mpl_connect('motion_notify_event', on_motion)
                    self.canvas.mpl_connect('button_release_event', on_release)
                    
                elif segment1_info:
                    # 只有一段
                    seg1_text = "Segment 1:\n" + "\n".join(segment1_info)
                    self.seg1_annotation = ax_main.text(left_column_x, top_column_y, seg1_text,
                                                      transform=ax_main.transAxes,
                                                      fontsize=FONT['ui_normal'], fontname='Times New Roman',
                                                      verticalalignment='top', horizontalalignment='left',
                                                      bbox=dict(boxstyle="round,pad=0.4",
                                                              fc="#f0f8ff",
                                                              ec=colors[0],
                                                              lw=1.5,
                                                              alpha=0.9))
                    
                    self.seg1_annotation.set_picker(True)
                    
                    def on_pick(event):
                        if event.artist == self.seg1_annotation:
                            event.artist.dragging = True
                            event.artist.start_x = event.mouseevent.xdata
                            event.artist.start_y = event.mouseevent.ydata
                    
                    def on_motion(event):
                        if event.inaxes == ax_main:
                            if hasattr(self.seg1_annotation, 'dragging') and self.seg1_annotation.dragging:
                                dx = event.xdata - self.seg1_annotation.start_x
                                dy = event.ydata - self.seg1_annotation.start_y
                                
                                pos = self.seg1_annotation.get_position()
                                new_x = pos[0] + dx
                                new_y = pos[1] + dy
                                
                                # 限制在坐标轴范围内
                                new_x = max(0, min(new_x, 1))
                                new_y = max(0, min(new_y, 1))
                                
                                self.seg1_annotation.set_position((new_x, new_y))
                                
                                self.seg1_annotation.start_x = event.xdata
                                self.seg1_annotation.start_y = event.ydata
                                
                                # 重新绘制
                                self.canvas.draw()
                    
                    def on_release(event):
                        if hasattr(self.seg1_annotation, 'dragging'):
                            self.seg1_annotation.dragging = False
                    
                    # 绑定事件
                    self.canvas.mpl_connect('pick_event', on_pick)
                    self.canvas.mpl_connect('motion_notify_event', on_motion)
                    self.canvas.mpl_connect('button_release_event', on_release)
                    
                elif segment2_info:
                    # 只有二段
                    seg2_text = "Segment 2:\n" + "\n".join(segment2_info)
                    self.seg2_annotation = ax_main.text(left_column_x, top_column_y, seg2_text,
                                                      transform=ax_main.transAxes,
                                                      fontsize=FONT['ui_normal'], fontname='Times New Roman',
                                                      verticalalignment='top', horizontalalignment='left',
                                                      bbox=dict(boxstyle="round,pad=0.4",
                                                              fc="#f0fff0",
                                                              ec=colors[1],
                                                              lw=1.5,
                                                              alpha=0.9))
                    
                    self.seg2_annotation.set_picker(True)
                    
                    def on_pick(event):
                        if event.artist == self.seg2_annotation:
                            event.artist.dragging = True
                            event.artist.start_x = event.mouseevent.xdata
                            event.artist.start_y = event.mouseevent.ydata
                    
                    def on_motion(event):
                        if event.inaxes == ax_main:
                            if hasattr(self.seg2_annotation, 'dragging') and self.seg2_annotation.dragging:
                                dx = event.xdata - self.seg2_annotation.start_x
                                dy = event.ydata - self.seg2_annotation.start_y
                                
                                pos = self.seg2_annotation.get_position()
                                new_x = pos[0] + dx
                                new_y = pos[1] + dy
                                
                                # 限制在坐标轴范围内
                                new_x = max(0, min(new_x, 1))
                                new_y = max(0, min(new_y, 1))
                                
                                self.seg2_annotation.set_position((new_x, new_y))
                                
                                self.seg2_annotation.start_x = event.xdata
                                self.seg2_annotation.start_y = event.ydata
                                
                                # 重新绘制
                                self.canvas.draw()
                    
                    def on_release(event):
                        if hasattr(self.seg2_annotation, 'dragging'):
                            self.seg2_annotation.dragging = False
                    
                    # 绑定事件
                    self.canvas.mpl_connect('pick_event', on_pick)
                    self.canvas.mpl_connect('motion_notify_event', on_motion)
                    self.canvas.mpl_connect('button_release_event', on_release)
            
            # 左下角：数据点类别图例
            if point_handles:
                # 只使用数据点的句柄
                legend_main = ax_main.legend(handles=point_handles, loc='lower left',
                                           fontsize=FONT['ui_normal'], prop={'family': 'Times New Roman'},
                                           framealpha=0.9, fancybox=True, draggable=True)
            
            # 设置坐标轴标签和标题
            ax_main.set_xlabel('Glucose Concentration (mM)', fontsize=FONT['axis_label'], fontname='Times New Roman')
            ax_main.set_ylabel('Current Change ΔI (A)', fontsize=FONT['axis_label'], fontname='Times New Roman')
            ax_main.set_title('Calibration Curve', fontsize=FONT['title'], fontweight='bold', fontname='Times New Roman')
            
            # 设置网格样式
            ax_main.grid(True, alpha=0.3, color='#7F8C8D', linestyle='-', linewidth=0.5)
            
            # 科学计数法
            def sci_formatter(x, p):
                if x == 0:
                    return '0'
                exponent = int(np.floor(np.log10(abs(x))))
                coeff = x / 10**exponent
                if exponent == 0:
                    return f'{coeff:.1f}'
                else:
                    return f'{coeff:.1f}×10{superscript_number(exponent)}'
            
            ax_main.yaxis.set_major_formatter(FuncFormatter(sci_formatter))
            
            # 设置背景色为白色
            ax_main.set_facecolor('white')
        
        # 残差图
        ax_residual = self.fig.add_subplot(gs[1, 0])
        
        if len(self.concentrations) >= 2:
            segment1, segment2 = calculate_two_segment_linear_fit(
                self.concentrations, self.current_changes,
                r_squared_threshold=0.99,
                min_points_segment1=self.min_points_segment1,
                parent_window=self
            )
            
            # 计算总残差
            residuals = []
            residual_concentrations = []
            for i, (conc, current) in enumerate(zip(self.concentrations, self.current_changes)):
                if segment1 and i <= segment1['end_idx']:
                    predicted = segment1['slope'] * conc + segment1['intercept']
                elif segment2 and i >= segment2['start_idx'] and i <= segment2['end_idx']:
                    predicted = segment2['slope'] * conc + segment2['intercept']
                else:
                    continue
                residuals.append(current - predicted)
                residual_concentrations.append(conc)
            
            if residuals:  # 只有有拟合的点时才绘制残差图
                residuals = np.array(residuals)
                residual_concentrations = np.array(residual_concentrations)
                
                # 绘制残差散点图
                ax_residual.scatter(residual_concentrations, residuals, color='#27AE60', s=60,
                                  marker='o', edgecolor='#2C3E50', linewidth=1.5,
                                  alpha=0.8, label='Residuals', zorder=5)
                # 添加零线
                ax_residual.axhline(y=0, color='#7F8C8D', linestyle='--', alpha=0.7, linewidth=1.5)
                
                residual_mean = np.mean(residuals)
                residual_std = np.std(residuals)
                ax_residual.text(0.05, 0.95,
                               f'Mean: {format_sci_notation(residual_mean)}\nStd: {format_sci_notation(residual_std)}',
                               transform=ax_residual.transAxes,
                               fontsize=FONT['ui_normal'], fontname='Times New Roman',
                               verticalalignment='top',
                               bbox=dict(boxstyle="round,pad=0.3", fc="#D5F4E6", alpha=0.8))
                
                # 添加图例
                legend_residual = ax_residual.legend(loc='upper right', fontsize=FONT['ui_normal'],
                                                     prop={'family': 'Times New Roman'}, draggable=True)
            
            ax_residual.set_xlabel('Glucose Concentration (mM)', fontsize=FONT['axis_label'], fontname='Times New Roman')
            ax_residual.set_ylabel('Residuals (A)', fontsize=FONT['axis_label'], fontname='Times New Roman')
            ax_residual.set_title('Residual Plot', fontsize=FONT['title'], fontweight='bold', fontname='Times New Roman')
            ax_residual.grid(True, alpha=0.3, color='#7F8C8D', linestyle='-', linewidth=0.5)
            
            # 设置Y轴科学计数法格式
            ax_residual.yaxis.set_major_formatter(FuncFormatter(sci_formatter))
            
            # 设置背景色
            ax_residual.set_facecolor('white')
        
        # 残差直方图
        ax_hist = self.fig.add_subplot(gs[1, 1])
        
        if len(self.concentrations) >= 2 and len(residuals) > 0:
            # 绘制残差直方图
            n, bins, patches = ax_hist.hist(residuals, bins=10, color='#3498DB',
                                          alpha=0.7, edgecolor='#2C3E50', linewidth=1.5, density=True)
            
            x = np.linspace(min(residuals), max(residuals), 100)
            p = norm.pdf(x, residual_mean, residual_std)
            line_hist, = ax_hist.plot(x, p, '#E74C3C', linewidth=2.5, label='Normal Fit')
            
            # 添加图例
            legend_hist = ax_hist.legend(handles=[line_hist], fontsize=FONT['ui_normal'],
                                          prop={'family': 'Times New Roman'}, draggable=True)
            
            ax_hist.set_xlabel('Residuals (A)', fontsize=FONT['axis_label'], fontname='Times New Roman')
            ax_hist.set_ylabel('Density', fontsize=FONT['axis_label'], fontname='Times New Roman')
            ax_hist.set_title('Residual Distribution', fontsize=FONT['title'], fontweight='bold',
                             fontname='Times New Roman')
            ax_hist.grid(True, alpha=0.3, color='#7F8C8D', linestyle='-', linewidth=0.5)
            
            # 设置X轴科学计数法格式
            ax_hist.xaxis.set_major_formatter(FuncFormatter(sci_formatter))
            
            # 设置背景色
            ax_hist.set_facecolor('white')
        
        for ax in [ax_main, ax_residual, ax_hist]:
            for label in (ax.get_xticklabels() + ax.get_yticklabels()):
                label.set_fontname("Times New Roman")
                label.set_fontsize(9)
                label.set_color('#2C3E50')  # 深灰色文字
        
        # 布局
        self.fig.tight_layout()
        self.canvas.draw()
    
    def save_data_excel(self):
        try:
            file_path = filedialog.asksaveasfilename(
                defaultextension=".xlsx",
                filetypes=[("Excel文件", "*.xlsx"), ("所有文件", "*.*")],
                title="保存Excel数据"
            )
            
            if file_path:
                with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                    df_calibration = pd.DataFrame({
                        'Concentration (mM)': self.concentrations,
                        'Current Change (A)': self.current_changes,
                        'Current Std (A)': self.current_stds
                    })
                    df_calibration.to_excel(writer, sheet_name='Calibration Data', index=False)
                    
                    if len(self.concentrations) >= 2:
                        # 使用两段式线性拟合
                        segment1, segment2 = calculate_two_segment_linear_fit(
                            self.concentrations, self.current_changes,
                            r_squared_threshold=0.99,
                            min_points_segment1=self.min_points_segment1,
                            parent_window=self
                        )
                        
                        if segment1 is not None or segment2 is not None:
                            # 残差
                            residuals = []
                            predicted_values = []
                            for i, (conc, current) in enumerate(zip(self.concentrations, self.current_changes)):
                                if segment1 and i <= segment1['end_idx']:
                                    predicted = segment1['slope'] * conc + segment1['intercept']
                                elif segment2 and i >= segment2['start_idx'] and i <= segment2['end_idx']:
                                    predicted = segment2['slope'] * conc + segment2['intercept']
                                else:
                                    predicted = 0
                                residuals.append(current - predicted)
                                predicted_values.append(predicted)
                            
                            df_residuals = pd.DataFrame({
                                'Concentration (mM)': self.concentrations,
                                'Current Change (A)': self.current_changes,
                                'Current Std (A)': self.current_stds,
                                'Predicted (A)': predicted_values,
                                'Residuals (A)': residuals
                            })
                            df_residuals.to_excel(writer, sheet_name='Residuals', index=False)
                            
                            # 保存统计信息
                            # 灵敏度和LOD
                            if segment1 is not None:
                                sensitivity_seg1 = calculate_sensitivity(segment1['slope'], 1.0,
                                                                       self.electrode_area_cm2)
                                lod_seg1 = calculate_lod(self.baseline_std, sensitivity_seg1,
                                                        self.electrode_area_cm2)
                                avg_sensitivity = sensitivity_seg1
                            elif segment2 is not None:
                                sensitivity_seg2 = calculate_sensitivity(segment2['slope'], 1.0,
                                                                       self.electrode_area_cm2)
                                lod_seg2 = calculate_lod(self.baseline_std, sensitivity_seg2,
                                                        self.electrode_area_cm2)
                                avg_sensitivity = sensitivity_seg2
                            else:
                                sensitivities = []
                                for i in range(1, len(self.concentrations)):
                                    sensitivity = calculate_sensitivity(
                                        self.current_changes[i],
                                        self.concentrations[i],
                                        self.electrode_area_cm2
                                    )
                                    sensitivities.append(sensitivity)
                                avg_sensitivity = np.mean(sensitivities) if sensitivities else 0
                                lod = calculate_lod(self.baseline_std, avg_sensitivity, self.electrode_area_cm2)
                            
                            # 构建统计信息
                            stats_data = []
                            if segment1 is not None:
                                stats_data.append(['Segment 1 - Slope (A/mM)', f'{segment1["slope"]:.2e}'])
                                stats_data.append(['Segment 1 - Slope Std', f'{segment1["slope_std"]:.2e}'])
                                stats_data.append(['Segment 1 - Intercept (A)', f'{segment1["intercept"]:.2e}'])
                                stats_data.append(['Segment 1 - Intercept Std', f'{segment1["intercept_std"]:.2e}'])
                                stats_data.append(['Segment 1 - R²', f'{segment1["r_squared"]:.4f}'])
                                stats_data.append(['Segment 1 - Std Error', f'{segment1["std_err"]:.2e}'])
                                stats_data.append(['Segment 1 - Range (mM)',
                                                 f'{segment1["concentrations"][0]:.1f}-{segment1["concentrations"][-1]:.1f}'])
                                stats_data.append(['Segment 1 - Sensitivity (μA·mM⁻¹·cm⁻²)', f'{sensitivity_seg1:.1f}'])
                                stats_data.append(['Segment 1 - LOD (mM)', f'{lod_seg1:.3f}'])
                            
                            if segment2 is not None:
                                stats_data.append(['Segment 2 - Slope (A/mM)', f'{segment2["slope"]:.2e}'])
                                stats_data.append(['Segment 2 - Slope Std', f'{segment2["slope_std"]:.2e}'])
                                stats_data.append(['Segment 2 - Intercept (A)', f'{segment2["intercept"]:.2e}'])
                                stats_data.append(['Segment 2 - Intercept Std', f'{segment2["intercept_std"]:.2e}'])
                                stats_data.append(['Segment 2 - R²', f'{segment2["r_squared"]:.4f}'])
                                stats_data.append(['Segment 2 - Std Error', f'{segment2["std_err"]:.2e}'])
                                stats_data.append(['Segment 2 - Range (mM)',
                                                 f'{segment2["concentrations"][0]:.1f}-{segment2["concentrations"][-1]:.1f}'])
                                stats_data.append(['Segment 2 - Sensitivity (μA·mM⁻¹·cm⁻²)', f'{sensitivity_seg2:.1f}'])
                                stats_data.append(['Segment 2 - LOD (mM)', f'{lod_seg2:.3f}'])
                            
                            stats_data.append(['Segment1 Min Points', f'{self.min_points_segment1}'])
                            stats_data.append(['Overall Sensitivity (μA·mM⁻¹·cm⁻²)', f'{avg_sensitivity:.1f}'])
                            stats_data.append(['Overall LOD (mM)', f'{lod:.3f}'])
                            
                            df_stats = pd.DataFrame(stats_data, columns=['Parameter', 'Value'])
                            df_stats.to_excel(writer, sheet_name='Statistics', index=False)
                
                messagebox.showinfo("保存成功", f"数据已保存到:\n{file_path}")
                if hasattr(self, 'status_var'):
        
        except Exception as e:
            messagebox.showerror("错误", f"保存数据时出错: {str(e)}")
                self.status_var.set("保存Excel数据失败")
    
    def on_close(self):
        if messagebox.askokcancel("退出", "确定要关闭校准曲线窗口？"):
            import matplotlib.pyplot as plt
            if hasattr(self, 'fig'):
                plt.close(self.fig)
            if hasattr(self, 'status_var'):
            self.destroy()

class ResponseTimePlotWindow(PlotWindow):
    
    def __init__(self, parent, response_times):
        self.response_times = response_times
        self.legend = None
        
        super().__init__(parent, "响应时间分析", figsize=(8, 6))
    
    def plot(self):
        self.ax.clear()
        
        if self.response_times:
            resp_times = [r['response_time'] for r in self.response_times]
            resp_labels = [f'{r["from_region"]}→{r["to_region"]}' for r in self.response_times]
            
            x_pos = np.arange(len(resp_times))
            bars = self.ax.bar(x_pos, resp_times,
                             color='skyblue', alpha=0.7, edgecolor='navy',
                             label='Response Time')
            
            for i, (bar, time_val) in enumerate(zip(bars, resp_times)):
                height = bar.get_height()
                self.ax.text(bar.get_x() + bar.get_width() / 2, height + 0.1,
                           f'{time_val:.2f} s', ha='center', fontsize=FONT['ui_normal'], fontname='Times New Roman')
            
            avg_response = np.mean(resp_times)
            avg_line = self.ax.axhline(y=avg_response, color='red', linestyle='-',
                                      linewidth=2, label=f'Average: {avg_response:.2f} s')
            
            self.ax.set_xlabel('Transition', fontsize=FONT['axis_label'], fontname='Times New Roman')
            self.ax.set_ylabel('Response Time (s)', fontsize=FONT['axis_label'], fontname='Times New Roman')
            self.ax.set_title('Response Time Analysis', fontsize=FONT['title'], fontweight='bold',
                            fontname='Times New Roman')
            self.ax.set_xticks(x_pos)
            self.ax.set_xticklabels(resp_labels, fontname='Times New Roman')
            self.ax.grid(True, alpha=0.3, axis='y')
            
            self.legend = self.ax.legend(loc='upper right',
                                       fontsize=FONT['ui_normal'], prop={'family': 'Times New Roman'})
            self.legend.set_draggable(True)
            self.legend.set_draggable(self.legend_draggable.get())
        else:
            self.ax.text(0.5, 0.5, "无响应时间数据", ha='center', va='center',
                       transform=self.ax.transAxes, fontname='Times New Roman', fontsize=12)
            self.ax.set_title('Response Time Analysis', fontsize=FONT['title'], fontweight='bold',
                            fontname='Times New Roman')
            self.ax.set_xticks([])
            self.ax.set_yticks([])
        
        # 字体
        for label in (self.ax.get_xticklabels() + self.ax.get_yticklabels()):
            label.set_fontname('Times New Roman')
            label.set_fontsize(10)
        
        # 布局
        self.fig.tight_layout()
        self.canvas.draw()
    
    def save_data_excel(self):
        try:
            file_path = filedialog.asksaveasfilename(
                defaultextension=".xlsx",
                filetypes=[("Excel files", "*.xlsx"), ("All files", "*.*")]
            )
            
            if file_path:
                if self.response_times:
                    data = []
                    for i, resp in enumerate(self.response_times):
                        data.append({
                            'Transition': f'{resp["from_region"]}→{resp["to_region"]}',
                            'Response Time (s)': resp['response_time']
                        })
                    
                    avg_response = np.mean([r['response_time'] for r in self.response_times])
                    data.append({
                        'Transition': 'Average',
                        'Response Time (s)': avg_response
                    })
                    
                    df = pd.DataFrame(data)
                    df.to_excel(file_path, index=False)
                    
                    messagebox.showinfo("保存成功",
                                      f"Data saved to:\n{file_path}")
                else:
                    messagebox.showwarning("警告", "No response time data to save")
        except Exception as e:
            messagebox.showerror("错误", f"Error saving data: {str(e)}")


class StatisticsWindow(PlotWindow):
    
    def __init__(self, parent, time_data, current_data, selected_regions,
                 concentrations, response_times, electrode_diameter_mm,
                 electrode_area_cm2):
        self.time_data = time_data
        self.current_data = current_data
        self.selected_regions = selected_regions
        self.concentrations = concentrations
        self.response_times = response_times
        self.electrode_diameter_mm = electrode_diameter_mm
        self.electrode_area_cm2 = electrode_area_cm2
        
        super().__init__(parent, "统计信息", figsize=(10, 6))
    
    def plot(self):
        self.ax.clear()
        self.ax.axis('off')
        
        # 创建数据表格
        table_data = []
        
        # 基本统计数据
        table_data.append(["BASIC STATISTICS", ""])
        table_data.append(["Time range (s)", f"{self.time_data[0]:.1f} - {self.time_data[-1]:.1f}"])
        table_data.append(["Data points", f"{len(self.time_data)}"])
        
        # 格式化电流范围
        current_min = np.min(self.current_data)
        current_max = np.max(self.current_data)
        
        if current_min == 0:
            current_min_str = "0"
        else:
            exp_min = int(np.floor(np.log10(abs(current_min))))
            coeff_min = current_min / 10 ** exp_min
            current_min_str = f"{coeff_min:.2f}×10{superscript_number(exp_min)}"
        
        if current_max == 0:
            current_max_str = "0"
        else:
            exp_max = int(np.floor(np.log10(abs(current_max))))
            coeff_max = current_max / 10 ** exp_max
            current_max_str = f"{coeff_max:.2f}×10{superscript_number(exp_max)}"
        
        table_data.append(["Current range (A)", f"{current_min_str} - {current_max_str}"])
        table_data.append(["Electrode diameter (mm)", f"{self.electrode_diameter_mm}"])
        table_data.append(["Electrode area (cm²)", f"{self.electrode_area_cm2:.4f}"])
        table_data.append(["Selected regions", f"{len(self.selected_regions)}"])
        
        if self.concentrations:
            table_data.append(["Concentration range (mM)", f"{min(self.concentrations):.1f} - {max(self.concentrations):.1f}"])
        
        if self.response_times:
            avg_response = np.mean([r['response_time'] for r in self.response_times])
            table_data.append(["Avg response time (s)", f"{avg_response:.2f}"])
        
        table_data.append([""])  # 空行
        
        # 区域详细数据
        if self.selected_regions:
            table_data.append(["REGION DETAILS", "", "", "", ""])
            table_data.append(["Region", "Time Range (s)", "Conc (mM)", "Mean Current (A)", "Std (A)"])
            
            for region in self.selected_regions:
                # 格式化电流值为科学计数法
                mean_current = region['mean_current']
                if mean_current == 0:
                    mean_str = "0"
                else:
                    exp_mean = int(np.floor(np.log10(abs(mean_current))))
                    coeff_mean = mean_current / 10 ** exp_mean
                    mean_str = f"{coeff_mean:.2f}×10{superscript_number(exp_mean)}"
                
                std_current = region['std_current']
                if std_current == 0:
                    std_str = "0"
                else:
                    exp_std = int(np.floor(np.log10(abs(std_current))))
                    coeff_std = std_current / 10 ** exp_std
                    std_str = f"{coeff_std:.2f}×10{superscript_number(exp_std)}"
                
                table_data.append([
                    f"R{region['index']}",
                    f"{region['time_range'][0]:.1f} - {region['time_range'][1]:.1f}",
                    f"{region['concentration']:.2f}",
                    mean_str,
                    std_str
                ])
        
        # 校准曲线统计信息
        if len(self.concentrations) >= 2:
            baseline = self.selected_regions[0]['mean_current']
            current_changes = [r['mean_current'] - baseline for r in self.selected_regions]
            current_stds = [r['std_current'] for r in self.selected_regions]
            
            # 使用两段式线性拟合
            segment1, segment2 = calculate_two_segment_linear_fit(
                self.concentrations, current_changes, r_squared_threshold=0.99)
            
            if segment1 is not None or segment2 is not None:
                table_data.append([""])  # 空行
                table_data.append(["CALIBRATION STATISTICS", "", "", ""])
                
                if segment1 is not None:
                    slope_str = format_sci_notation(segment1['slope'], segment1['slope_std'])
                    intercept_str = format_sci_notation(segment1['intercept'], segment1['intercept_std'])
                    table_data.append(["Segment 1 - Slope (A/mM)", slope_str, "", "", ""])
                    table_data.append(["Segment 1 - Intercept (A)", intercept_str, "", "", ""])
                    table_data.append(["Segment 1 - R²", f"{segment1['r_squared']:.4f}", "", "", ""])
                    table_data.append(["Segment 1 - Range (mM)",
                                     f"{segment1['concentrations'][0]:.1f} - {segment1['concentrations'][-1]:.1f}", "", "", ""])
                    
                    sensitivity_seg1 = calculate_sensitivity(segment1['slope'], 1.0, self.electrode_area_cm2)
                    lod_seg1 = calculate_lod(self.selected_regions[0]['std_current'], sensitivity_seg1, self.electrode_area_cm2)
                    table_data.append(["Segment 1 - Sensitivity (μA·mM⁻¹·cm⁻²)", f"{sensitivity_seg1:.1f}", "", "", ""])
                    table_data.append(["Segment 1 - LOD (mM)", f"{lod_seg1:.3f}", "", "", ""])
                
                if segment2 is not None:
                    slope_str = format_sci_notation(segment2['slope'], segment2['slope_std'])
                    intercept_str = format_sci_notation(segment2['intercept'], segment2['intercept_std'])
                    table_data.append(["Segment 2 - Slope (A/mM)", slope_str, "", "", ""])
                    table_data.append(["Segment 2 - Intercept (A)", intercept_str, "", "", ""])
                    table_data.append(["Segment 2 - R²", f"{segment2['r_squared']:.4f}", "", "", ""])
                    table_data.append(["Segment 2 - Range (mM)",
                                     f"{segment2['concentrations'][0]:.1f} - {segment2['concentrations'][-1]:.1f}", "", "", ""])
                    
                    sensitivity_seg2 = calculate_sensitivity(segment2['slope'], 1.0, self.electrode_area_cm2)
                    lod_seg2 = calculate_lod(self.selected_regions[0]['std_current'], sensitivity_seg2, self.electrode_area_cm2)
                    table_data.append(["Segment 2 - Sensitivity (μA·mM⁻¹·cm⁻²)", f"{sensitivity_seg2:.1f}", "", "", ""])
                    table_data.append(["Segment 2 - LOD (mM)", f"{lod_seg2:.3f}", "", "", ""])
                
                if segment1 is not None:
                    avg_sensitivity = sensitivity_seg1
                    lod = lod_seg1
                elif segment2 is not None:
                    avg_sensitivity = sensitivity_seg2
                    lod = lod_seg2
                else:
                    sensitivities = []
                    for i in range(1, len(self.concentrations)):
                        sensitivity = calculate_sensitivity(
                            current_changes[i],
                            self.concentrations[i],
                            self.electrode_area_cm2
                        )
                        sensitivities.append(sensitivity)
                    avg_sensitivity = np.mean(sensitivities) if sensitivities else 0
                    lod = calculate_lod(self.selected_regions[0]['std_current'], avg_sensitivity, self.electrode_area_cm2)
                
                table_data.append(["Overall Sensitivity (μA·mM⁻¹·cm⁻²)", f"{avg_sensitivity:.1f}", "", "", ""])
                table_data.append(["Overall LOD (mM)", f"{lod:.3f}", "", "", ""])
        
        if table_data:
            max_cols = max(len(row) for row in table_data)
            
            # 确保每行都有相同的列数
            for i, row in enumerate(table_data):
                if len(row) < max_cols:
                    table_data[i] = row + [''] * (max_cols - len(row))
            
            # 创建表格
            col_widths = [0.2, 0.2, 0.2, 0.2, 0.2]  # 5列，每列20%
            table = self.ax.table(cellText=table_data,
                                cellLoc='left',
                                loc='center',
                                colWidths=col_widths[:max_cols])
            
            # 设置表格样式
            table.auto_set_font_size(False)
            table.set_fontsize(9)
            table.scale(1, 1.5)
            
            for i in range(len(table_data)):
                if i == 0 or (len(table_data[i]) > 0 and table_data[i][0] in ["REGION DETAILS", "CALIBRATION STATISTICS"]):
                    for j in range(len(table_data[i])):
                        cell = table[(i, j)]
                        cell.set_facecolor('#E6E6FA')
                        cell.get_text().set_fontweight('bold')
                        cell.get_text().set_fontname('Times New Roman')
                elif len(table_data[i]) > 1 and table_data[i][0] == "Region":
                    for j in range(len(table_data[i])):
                        cell = table[(i, j)]
                        cell.set_facecolor('#F0F8FF')
                        cell.get_text().set_fontweight('bold')
                        cell.get_text().set_fontname('Times New Roman')
                else:
                    for j in range(len(table_data[i])):
                        cell = table[(i, j)]
                        cell.get_text().set_fontname('Times New Roman')
        
        self.ax.set_title('Statistical Information', fontsize=FONT['title'],
                         fontweight='bold', fontname='Times New Roman')
        
        # 布局
        self.fig.tight_layout()
        self.canvas.draw()
    
    def save_data_excel(self):
        try:
            file_path = filedialog.asksaveasfilename(
                defaultextension=".xlsx",
                filetypes=[("Excel files", "*.xlsx"), ("All files", "*.*")]
            )
            
            if file_path:
                with pd.ExcelWriter(file_path, engine='xlsxwriter') as writer:
                    # 保存基本统计数据
                    basic_stats = {
                        'Parameter': ['Time range (s)', 'Data points', 'Current range (A)',
                                    'Electrode diameter (mm)', 'Electrode area (cm²)',
                                    'Selected regions'],
                        'Value': [f"{self.time_data[0]:.1f} - {self.time_data[-1]:.1f}",
                                len(self.time_data),
                                f"{np.min(self.current_data):.2e} - {np.max(self.current_data):.2e}",
                                self.electrode_diameter_mm,
                                f"{self.electrode_area_cm2:.4f}",
                                len(self.selected_regions)]
                    }
                    
                    if self.concentrations:
                        basic_stats['Parameter'].append('Concentration range (mM)')
                        basic_stats['Value'].append(f"{min(self.concentrations):.1f} - {max(self.concentrations):.1f}")
                    
                    if self.response_times:
                        avg_response = np.mean([r['response_time'] for r in self.response_times])
                        basic_stats['Parameter'].append('Avg response time (s)')
                        basic_stats['Value'].append(f"{avg_response:.2f}")
                    
                    df_basic = pd.DataFrame(basic_stats)
                    df_basic.to_excel(writer, sheet_name='Basic Statistics', index=False)
                    
                    if self.selected_regions:
                        region_data = []
                        for region in self.selected_regions:
                            region_data.append({
                                'Region': region['index'],
                                'Start Time (s)': region['time_range'][0],
                                'End Time (s)': region['time_range'][1],
                                'Concentration (mM)': region['concentration'],
                                'Mean Current (A)': region['mean_current'],
                                'Std Current (A)': region['std_current'],
                                'Median Current (A)': region.get('median_current', np.nan),
                                'MAD Current (A)': region.get('mad_current', np.nan),
                                'Number of Points': region['n_points']
                            })
                        
                        df_regions = pd.DataFrame(region_data)
                        df_regions.to_excel(writer, sheet_name='Region Details', index=False)
                    
                    if len(self.concentrations) >= 2:
                        baseline = self.selected_regions[0]['mean_current']
                        current_changes = [r['mean_current'] - baseline for r in self.selected_regions]
                        current_stds = [r['std_current'] for r in self.selected_regions]
                        
                        # 使用两段式线性拟合
                        segment1, segment2 = calculate_two_segment_linear_fit(
                            self.concentrations, current_changes, r_squared_threshold=0.99
                        )
                        
                        if segment1 is not None or segment2 is not None:
                            # 灵敏度和LOD
                            if segment1 is not None:
                                sensitivity_seg1 = calculate_sensitivity(segment1['slope'], 1.0, self.electrode_area_cm2)
                                lod_seg1 = calculate_lod(self.selected_regions[0]['std_current'], sensitivity_seg1, self.electrode_area_cm2)
                                avg_sensitivity = sensitivity_seg1
                                lod = lod_seg1
                            elif segment2 is not None:
                                sensitivity_seg2 = calculate_sensitivity(segment2['slope'], 1.0, self.electrode_area_cm2)
                                lod_seg2 = calculate_lod(self.selected_regions[0]['std_current'], sensitivity_seg2, self.electrode_area_cm2)
                                avg_sensitivity = sensitivity_seg2
                                lod = lod_seg2
                            else:
                                sensitivities = []
                                for i in range(1, len(self.concentrations)):
                                    sensitivity = calculate_sensitivity(
                                        current_changes[i],
                                        self.concentrations[i],
                                        self.electrode_area_cm2
                                    )
                                    sensitivities.append(sensitivity)
                                avg_sensitivity = np.mean(sensitivities) if sensitivities else 0
                                lod = calculate_lod(self.selected_regions[0]['std_current'], avg_sensitivity, self.electrode_area_cm2)
                            
                            # 构建统计信息
                            cal_stats = []
                            if segment1 is not None:
                                cal_stats.append(['Segment 1 - Slope (A/mM)', segment1['slope']])
                                cal_stats.append(['Segment 1 - Slope Std', segment1['slope_std']])
                                cal_stats.append(['Segment 1 - Intercept (A)', segment1['intercept']])
                                cal_stats.append(['Segment 1 - Intercept Std', segment1['intercept_std']])
                                cal_stats.append(['Segment 1 - R²', segment1['r_squared']])
                                cal_stats.append(['Segment 1 - Std Error', segment1['std_err']])
                                cal_stats.append(['Segment 1 - Range (mM)',
                                                f"{segment1['concentrations'][0]:.1f} - {segment1['concentrations'][-1]:.1f}"])
                                cal_stats.append(['Segment 1 - Sensitivity (μA·mM⁻¹·cm⁻²)', sensitivity_seg1])
                                cal_stats.append(['Segment 1 - LOD (mM)', lod_seg1])
                            
                            if segment2 is not None:
                                cal_stats.append(['Segment 2 - Slope (A/mM)', segment2['slope']])
                                cal_stats.append(['Segment 2 - Slope Std', segment2['slope_std']])
                                cal_stats.append(['Segment 2 - Intercept (A)', segment2['intercept']])
                                cal_stats.append(['Segment 2 - Intercept Std', segment2['intercept_std']])
                                cal_stats.append(['Segment 2 - R²', segment2['r_squared']])
                                cal_stats.append(['Segment 2 - Std Error', segment2['std_err']])
                                cal_stats.append(['Segment 2 - Range (mM)',
                                                f"{segment2['concentrations'][0]:.1f} - {segment2['concentrations'][-1]:.1f}"])
                                cal_stats.append(['Segment 2 - Sensitivity (μA·mM⁻¹·cm⁻²)', sensitivity_seg2])
                                cal_stats.append(['Segment 2 - LOD (mM)', lod_seg2])
                            
                            cal_stats.append(['Overall Sensitivity (μA·mM⁻¹·cm⁻²)', avg_sensitivity])
                            cal_stats.append(['Overall LOD (mM)', lod])
                            
                            df_cal_stats = pd.DataFrame(cal_stats, columns=['Parameter', 'Value'])
                            df_cal_stats.to_excel(writer, sheet_name='Calibration Statistics', index=False)
                
                messagebox.showinfo("保存成功",
                                  f"Data saved to:\n{file_path}")
        except Exception as e:
            messagebox.showerror("错误", f"Error saving data: {str(e)}")


class AdvancedSettingsWindow:
    
    def __init__(self, parent, callback):
        self.parent = parent
        self.callback = callback
        self.settings = {}
        
        # 创建窗口
        tk._default_root = parent.winfo_toplevel()
        self.window = tk.Toplevel(parent)
        self.window.title("区间选择高级设置")
        self.window.geometry("500x400")
        self.window.lift()
        self.window.focus_force()

        # 使窗口模态
        self.window.transient(parent)
        self.window.grab_set()
        
        self.create_widgets()
    
    def create_widgets(self):
        main_frame = ttk.Frame(self.window, padding=20)
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # 标题
        title_label = ttk.Label(main_frame, text="区间选择高级设置",
                              font=("Times New Roman", 14, "bold"))
        title_label.pack(pady=(0, 20))
        
        settings_frame = ttk.LabelFrame(main_frame, text="算法参数", padding=10)
        settings_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 20))
        
        # 稳健统计量
        self.use_robust_stats = tk.BooleanVar(value=True)
        robust_check = ttk.Checkbutton(settings_frame, text="使用稳健统计量(中位数和MAD)",
                                      variable=self.use_robust_stats)
        robust_check.grid(row=0, column=0, columnspan=2, sticky="w", pady=5)
        
        # 数据预处理
        self.enable_filtering = tk.BooleanVar(value=True)
        filter_check = ttk.Checkbutton(settings_frame, text="启用数据预处理滤波",
                                      variable=self.enable_filtering)
        filter_check.grid(row=1, column=0, columnspan=2, sticky="w", pady=5)
        
        # 稳定性阈值
        ttk.Label(settings_frame, text="稳定性阈值(相对波动):").grid(row=2, column=0, sticky="w", pady=5)
        self.stability_threshold = tk.StringVar(value="0.05")
        stability_entry = ttk.Entry(settings_frame, textvariable=self.stability_threshold, width=10)
        stability_entry.grid(row=2, column=1, sticky="w", pady=5)
        
        # 绝对噪声阈值
        ttk.Label(settings_frame, text="绝对噪声阈值(A):").grid(row=3, column=0, sticky="w", pady=5)
        self.absolute_threshold = tk.StringVar(value="auto")
        threshold_entry = ttk.Entry(settings_frame, textvariable=self.absolute_threshold, width=10)
        threshold_entry.grid(row=3, column=1, sticky="w", pady=5)
        
        # 搜索窗口大小
        ttk.Label(settings_frame, text="搜索窗口大小(s):").grid(row=4, column=0, sticky="w", pady=5)
        self.search_window = tk.StringVar(value="5.0")
        window_entry = ttk.Entry(settings_frame, textvariable=self.search_window, width=10)
        window_entry.grid(row=4, column=1, sticky="w", pady=5)
        
        # 自动检测模式
        self.auto_detect = tk.BooleanVar(value=False)
        auto_check = ttk.Checkbutton(settings_frame, text="启用自动区间检测",
                                    variable=self.auto_detect)
        auto_check.grid(row=5, column=0, columnspan=2, sticky="w", pady=5)
        
        # 最大扩展步数
        ttk.Label(settings_frame, text="最大扩展步数:").grid(row=6, column=0, sticky="w", pady=5)
        self.max_expansion = tk.StringVar(value="20")
        expansion_entry = ttk.Entry(settings_frame, textvariable=self.max_expansion, width=10)
        expansion_entry.grid(row=6, column=1, sticky="w", pady=5)
        
        # 均值变化阈值
        ttk.Label(settings_frame, text="均值变化阈值(%):").grid(row=7, column=0, sticky="w", pady=5)
        self.mean_change_threshold = tk.StringVar(value="3.0")
        mean_change_entry = ttk.Entry(settings_frame, textvariable=self.mean_change_threshold, width=10)
        mean_change_entry.grid(row=7, column=1, sticky="w", pady=5)
        
        # 按钮框架
        button_frame = ttk.Frame(main_frame)
        button_frame.pack(fill=tk.X)
        
        # 应用按钮
        apply_button = ttk.Button(button_frame, text="应用",
                                 command=self.apply_settings, width=15)
        apply_button.pack(side=tk.LEFT, padx=5)
        
        # 取消按钮
        cancel_button = ttk.Button(button_frame, text="取消",
                                  command=self.window.destroy, width=15)
        cancel_button.pack(side=tk.LEFT, padx=5)
        
        # 默认按钮
        default_button = ttk.Button(button_frame, text="默认",
                                   command=self.set_defaults, width=15)
        default_button.pack(side=tk.RIGHT, padx=5)
    
    def set_defaults(self):
        self.use_robust_stats.set(True)
        self.enable_filtering.set(True)
        self.stability_threshold.set("0.05")
        self.absolute_threshold.set("auto")
        self.search_window.set("5.0")
        self.auto_detect.set(False)
        self.max_expansion.set("20")
        self.mean_change_threshold.set("3.0")
    
    def apply_settings(self):
        try:
            self.settings = {
                'use_robust_statistics': self.use_robust_stats.get(),
                'enable_filtering': self.enable_filtering.get(),
                'stability_threshold': float(self.stability_threshold.get()),
                'search_window': float(self.search_window.get()),
                'auto_detect': self.auto_detect.get(),
                'max_expansion': int(self.max_expansion.get()),
                'mean_change_threshold': float(self.mean_change_threshold.get()) / 100.0
            }
            
            # 处理绝对噪声阈值
            abs_thresh = self.absolute_threshold.get().strip().lower()
            if abs_thresh == 'auto':
                self.settings['absolute_noise_threshold'] = None
            else:
                self.settings['absolute_noise_threshold'] = float(abs_thresh)
            
            # 回调函数
            if self.callback:
                self.callback(self.settings)
            
            self.window.destroy()
        except ValueError as e:
            messagebox.showerror("输入错误", f"请输入有效的数值: {str(e)}")
        except Exception as e:
            messagebox.showerror("错误", f"应用设置时出错: {str(e)}")


class InteractiveAnalysisWindow:
    
    def __init__(self, parent, file_path, electrode_diameter_mm=3.0):
        self.parent = parent
        self.file_path = file_path
        self.display_name = os.path.splitext(os.path.basename(file_path))[0]
        self.electrode_diameter_mm = electrode_diameter_mm

        tk._default_root = parent if isinstance(parent, tk.Tk) else parent.winfo_toplevel()

        self.advanced_settings = {
            'use_robust_statistics': True,
            'enable_filtering': True,
            'stability_threshold': 0.05,
            'absolute_noise_threshold': None,
            'search_window': 5.0,
            'auto_detect': False,
            'max_expansion': 20,
            'mean_change_threshold': 0.03
        }
        
        # 独立窗口
        self.window = tk.Toplevel(parent)
        self.window.title(f"i-t Analysis - {self.display_name}")
        self.window.geometry("1200x800")
        self.window.lift()
        self.window.focus_force()

        # 绑定关闭事件
        self.window.protocol("WM_DELETE_WINDOW", self.on_close)
        
        # 加载数据
        self.df = read_it_data(file_path)
        if self.df is None or len(self.df) == 0:
            messagebox.showerror("错误", f"无法读取文件: {self.display_name}")
            self.window.destroy()
            return

        self.time_data = self.df['Time/sec'].values
        self.current_data = self.df['Current/A'].values
        self.electrode_area_cm2 = calculate_electrode_area(electrode_diameter_mm)

        # 存储用户选择的区间
        self.selected_regions = []
        self.concentrations = []
        self.response_times = []

        # 存储窗口引用
        self.plot_windows = {}

        # 候选区间列表
        self.candidate_regions = []
        self._ql_data = None  # pending quick-add selection

        self.create_widgets()

        # 确保窗口完全渲染后再绘制图表
        self.window.update_idletasks()
        self.window.update()

        # 绘制初始图形
        self.plot_main_graph()
    
    def create_widgets(self):
        # 主框架
        main_frame = ttk.Frame(self.window)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # 控制面板
        control_frame = ttk.LabelFrame(main_frame, text="控制面板", padding=10)
        control_frame.pack(fill=tk.X, padx=5, pady=(0, 5))
        
        info_text = f"File: {self.display_name} | "
        info_text += f"Electrode diameter: {self.electrode_diameter_mm} mm | "
        info_text += f"Selected regions: 0"
        info_label = ttk.Label(control_frame, text=info_text, font=("Times New Roman", 10))
        info_label.pack(side=tk.LEFT, padx=5)
        
        # 按钮
        button_frame = ttk.Frame(control_frame)
        button_frame.pack(side=tk.RIGHT, padx=5)
        
        ttk.Button(button_frame, text="高级设置",
                  command=self.open_advanced_settings,
                  width=12).pack(side=tk.LEFT, padx=2)
        
        ttk.Button(button_frame, text="开始选择",
                  command=self.start_selection, width=12).pack(side=tk.LEFT, padx=2)
        
        ttk.Button(button_frame, text="自动检测",
                  command=self.auto_detect_regions, width=12).pack(side=tk.LEFT, padx=2)
        
        ttk.Button(button_frame, text="清除选择",
                  command=self.clear_selections, width=12).pack(side=tk.LEFT, padx=2)
        
        ttk.Button(button_frame, text="执行分析",
                  command=self.perform_analysis, width=12).pack(side=tk.LEFT, padx=2)
        
        ttk.Button(button_frame, text="保存结果",
                  command=self.save_results, width=12).pack(side=tk.LEFT, padx=2)
        
        # 图表按钮框架
        plot_button_frame = ttk.LabelFrame(main_frame, text="图表控制", padding=10)
        plot_button_frame.pack(fill=tk.X, padx=5, pady=(0, 5))
        
        plot_buttons = [
            ("显示主图", self.show_main_plot),
            ("显示条形图", self.show_bar_chart),
            ("显示校准曲线", self.show_calibration_plot),
            ("显示响应时间", self.show_response_plot),
            ("显示统计信息", self.show_statistics)
        ]
        
        for i, (text, command) in enumerate(plot_buttons):
            btn = ttk.Button(plot_button_frame, text=text, command=command, width=15)
            btn.grid(row=i // 3, column=i % 3, padx=5, pady=2, sticky="w")
        
        xrange_frame = ttk.Frame(main_frame)
        xrange_frame.pack(fill=tk.X, padx=5, pady=(0, 5))
        ttk.Label(xrange_frame, text="X轴范围:", font=("Times New Roman", 9)).pack(
            side=tk.LEFT, padx=(0, 4))
        self.x_start_var = tk.StringVar(value="")
        ttk.Entry(xrange_frame, textvariable=self.x_start_var, width=10).pack(
            side=tk.LEFT, padx=(0, 2))
        ttk.Label(xrange_frame, text="~", font=("Times New Roman", 9)).pack(
            side=tk.LEFT, padx=2)
        self.x_end_var = tk.StringVar(value="")
        ttk.Entry(xrange_frame, textvariable=self.x_end_var, width=10).pack(
            side=tk.LEFT, padx=2)
        ttk.Label(xrange_frame, text="s", foreground="gray",
                  font=("Times New Roman", 9)).pack(side=tk.LEFT, padx=(2, 8))
        ttk.Button(xrange_frame, text="应用", command=self._apply_x_range, width=6).pack(
            side=tk.LEFT, padx=2)
        ttk.Button(xrange_frame, text="重置", command=self._reset_x_range, width=6).pack(
            side=tk.LEFT, padx=2)

        # 候选区间框架
        self.candidate_frame = ttk.LabelFrame(main_frame, text="候选区间", padding=10)
        candidate_frame = self.candidate_frame
        candidate_frame.pack(fill=tk.X, padx=5, pady=(0, 5))
        
        self.candidate_listbox = tk.Listbox(candidate_frame, height=4)
        self.candidate_listbox.pack(fill=tk.X, pady=(0, 5))
        
        candidate_button_frame = ttk.Frame(candidate_frame)
        candidate_button_frame.pack(fill=tk.X)
        
        ttk.Button(candidate_button_frame, text="添加选中",
                  command=self.add_selected_candidate, width=12).pack(side=tk.LEFT, padx=2)

        ttk.Button(candidate_button_frame, text="编辑",
                  command=self.edit_candidate, width=8).pack(side=tk.LEFT, padx=2)

        ttk.Button(candidate_button_frame, text="删除",
                  command=self.delete_candidate, width=8).pack(side=tk.LEFT, padx=2)

        ttk.Button(candidate_button_frame, text="清除全部",
                  command=self.clear_candidates, width=8).pack(side=tk.LEFT, padx=2)
        
        # 状态栏
        self.status_var = tk.StringVar(value="就绪 - 点击「开始选择」选择稳态区间")
        status_label = ttk.Label(main_frame, textvariable=self.status_var,
                                relief=tk.SUNKEN, anchor=tk.W)
        status_label.pack(fill=tk.X, padx=5, pady=(0, 5))
        
        # 图形区域
        fig_frame = ttk.Frame(main_frame)
        fig_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)
        
        # Matplotlib图形
        self.fig = Figure(figsize=(12, 8), dpi=100)
        self.ax = self.fig.add_subplot(111)
        
        # Canvas
        self.canvas = FigureCanvasTkAgg(self.fig, master=fig_frame)
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)
        
        # 工具栏
        self.toolbar = NavigationToolbar2Tk(self.canvas, fig_frame)
        self.toolbar.update()
        self.canvas.get_tk_widget().pack(fill=tk.BOTH, expand=True)

        self.quick_frame = ttk.LabelFrame(main_frame, text="添加区间", padding=8)

        qf = ttk.Frame(self.quick_frame)
        qf.pack(fill=tk.X)

        ttk.Label(qf, text="时间:", font=("Times New Roman", 10)).pack(side=tk.LEFT)
        self.ql_time = ttk.Label(qf, text="--", font=("Times New Roman", 10, "bold"),
                                  foreground="#2563eb")
        self.ql_time.pack(side=tk.LEFT, padx=(4, 16))

        ttk.Label(qf, text="平均电流:", font=("Times New Roman", 10)).pack(side=tk.LEFT)
        self.ql_mean = ttk.Label(qf, text="--", font=("Times New Roman", 10, "bold"),
                                  foreground="#2563eb")
        self.ql_mean.pack(side=tk.LEFT, padx=(4, 16))

        ttk.Label(qf, text="浓度:", font=("Times New Roman", 10)).pack(side=tk.LEFT)
        self.ql_conc = ttk.Entry(qf, width=10, font=("Times New Roman", 11))
        self.ql_conc.pack(side=tk.LEFT, padx=4)
        ttk.Label(qf, text="mM", foreground="gray",
                  font=("Times New Roman", 9)).pack(side=tk.LEFT, padx=(0, 12))
        self.ql_conc.bind('<Return>', lambda e: self._quick_confirm())

        ttk.Button(qf, text="添加", command=self._quick_confirm, width=6).pack(side=tk.LEFT, padx=2)
        ttk.Button(qf, text="取消", command=self._quick_cancel, width=6).pack(side=tk.LEFT, padx=2)

        self._ql_data = None  # pending selection data
    
    def plot_main_graph(self):
        self.ax.clear()
        self.ax.plot(self.time_data, self.current_data, 'b-',
                    linewidth=1.5, alpha=0.8, label='Original data')
        
        # 绘制已选区间
        colors = plt.cm.tab10(np.linspace(0, 1, 10))
        for i, region in enumerate(self.selected_regions):
            xmin, xmax = region['time_range']
            color = colors[i % len(colors)]
            
            # 绘制区间背景
            self.ax.axvspan(xmin, xmax, alpha=0.2, color=color,
                           label=f'Region {i+1} ({region["concentration"]} mM)')
            
            # 绘制平均值线
            self.ax.hlines(y=region['mean_current'], xmin=xmin, xmax=xmax,
                          colors=color, linewidth=2, linestyle='-')
            
            # 标注 — 放在图顶部，不挡曲线
            mean_val = region['mean_current']
            conc_val = region.get('concentration', '?')
            label_text = f'R{i+1}: {conc_val} mM, {mean_val:.2e} A'
            ylim = self.ax.get_ylim()
            label_y = ylim[1] - (ylim[1] - ylim[0]) * 0.05 * (i + 1)
            self.ax.text((xmin + xmax) / 2, label_y,
                        label_text, ha='center', va='top', fontsize=FONT['ui_normal'] - 1,
                        fontname='Times New Roman', color=color,
                        bbox=dict(boxstyle="round,pad=0.2", fc='white', ec=color, alpha=0.85))
        
        # 绘制候选区间
        for i, candidate in enumerate(self.candidate_regions):
            xmin, xmax = candidate['time_range']
            color = 'gray'
            
            # 绘制候选区间背景
            self.ax.axvspan(xmin, xmax, alpha=0.1, color=color,
                           label=f'Candidate {i+1}')
            
            # 绘制平均值线
            self.ax.hlines(y=candidate['mean_current'], xmin=xmin, xmax=xmax,
                          colors=color, linewidth=1, linestyle='-')
            
            # 标注
            candidate_text = f'Candidate {i+1}\n{candidate["mean_current"]:.2e} A'
            self.ax.text((xmin + xmax) / 2, candidate['mean_current'],
                        candidate_text, ha='center', va='top', fontsize=FONT['ui_normal'], fontname='Times New Roman', color='gray',
                        bbox=dict(boxstyle="round,pad=0.3", fc="white", alpha=0.7))
        
        self.ax.set_xlabel('Time (s)', fontsize=FONT['axis_label'], fontname='Times New Roman')
        self.ax.set_ylabel('Current (A)', fontsize=FONT['axis_label'], fontname='Times New Roman')
        self.ax.set_title(f'i-t Curve - {self.display_name}',
                         fontsize=FONT['title'], fontweight='bold', fontname='Times New Roman')
        self.ax.grid(True, alpha=0.3, linestyle='--')
        
        if self.selected_regions or self.candidate_regions:
            legend_handles = []
            if self.selected_regions:
                legend_handles.append(mpatches.Patch(color='blue', alpha=0.2,
                                                   label='Selected Regions'))
            if self.candidate_regions:
                legend_handles.append(mpatches.Patch(color='gray', alpha=0.2,
                                                   label='Candidate Regions'))
            
            legend = self.ax.legend(handles=legend_handles, loc='upper right',
                                  fontsize=FONT['ui_normal'], prop={'family': 'Times New Roman'})
            legend.set_draggable(True)
        
        # 字体
        for label in (self.ax.get_xticklabels() + self.ax.get_yticklabels()):
            label.set_fontname('Times New Roman')
            label.set_fontsize(10)
        
        def sci_formatter(x, p):
            if x == 0:
                return '0'
            exponent = int(np.floor(np.log10(abs(x))))
            coeff = x / 10 ** exponent
            if exponent == 0:
                return f'{coeff:.1f}'
            else:
                return f'{coeff:.1f}×10{superscript_number(exponent)}'
        
        self.ax.yaxis.set_major_formatter(FuncFormatter(sci_formatter))
        
        try:
            xs = self.x_start_var.get()
            xe = self.x_end_var.get()
            if xs and xe:
                xmin, xmax = float(xs), float(xe)
                if xmin < xmax:
                    self.ax.set_xlim(xmin, xmax)
        except (ValueError, TypeError, AttributeError):
            pass

        self.canvas.draw()

    def get_glucose_concentration(self, region_idx, time_range, is_candidate=False):
        dialog = tk.Toplevel(self.window)
        dialog.title(f"输入葡萄糖浓度")
        dialog.geometry("400x250")
        dialog.transient(self.window)
        dialog.grab_set()
        
        # 居中显示
        dialog.update_idletasks()
        width = dialog.winfo_width()
        height = dialog.winfo_height()
        x = (dialog.winfo_screenwidth() // 2) - (width // 2)
        y = (dialog.winfo_screenheight() // 2) - (height // 2)
        dialog.geometry(f'{width}x{height}+{x}+{y}')
        
        result = {"value": None}
        
        def on_ok():
            try:
                conc = float(entry.get())
                if conc < 0:
                    messagebox.showerror("错误", "浓度不能为负")
                    return
                result["value"] = conc
                dialog.destroy()
            except ValueError:
                messagebox.showerror("错误", "请输入有效数字")
        
        def on_cancel():
            result["value"] = None
            dialog.destroy()
        
        frame = ttk.Frame(dialog, padding=20)
        frame.pack(fill=tk.BOTH, expand=True)
        
        region_type = "Candidate" if is_candidate else "Region"
        label_text = (f"Add {region_type} #{region_idx}\n"
                      f"Time: {time_range[0]:.1f} ~ {time_range[1]:.1f} s\n"
                      f"Mean Current: {candidate['mean_current']:.2e} A\n" if is_candidate else "")

        ttk.Label(frame, text=label_text,
                  font=("Times New Roman", 10, "bold")).pack(pady=(0, 6))
        ttk.Label(frame, text="Input Glucose Concentration:",
                  font=("Times New Roman", 11)).pack(pady=(0, 4))
        ttk.Label(frame, text="(mM, millimolar)",
                  font=("Times New Roman", 8), foreground="gray").pack(pady=(0, 8))
        
        entry = ttk.Entry(frame, width=20, font=("Times New Roman", 12))
        entry.pack(pady=5)
        entry.insert(0, "0.0")
        
        button_frame = ttk.Frame(frame)
        button_frame.pack(pady=10)
        
        ttk.Button(button_frame, text="确定", command=on_ok, width=10).pack(side=tk.LEFT, padx=5)
        ttk.Button(button_frame, text="取消", command=on_cancel, width=10).pack(side=tk.LEFT, padx=5)
        
        # 绑定回车键
        dialog.bind('<Return>', lambda e: on_ok())
        dialog.bind('<Escape>', lambda e: on_cancel())
        
        # 设置焦点
        entry.focus_set()
        entry.select_range(0, tk.END)
        
        # 等待对话框关闭
        dialog.wait_window()
        
        return result["value"]
    
    def onselect(self, xmin, xmax):
        if xmax - xmin < 0.1:
            return

        i = len(self.candidate_regions) + 1
        mask = (self.time_data >= xmin) & (self.time_data <= xmax)
        if mask.sum() < 2:
            return
        optimal_start, optimal_end = xmin, xmax
        n_points = int(mask.sum())
        currents = self.current_data[mask]
        mean_current = float(np.mean(currents))
        std_current = float(np.std(currents))
        median_current = float(np.median(currents))
        mad_current = float(np.median(np.abs(currents - median_current)))

        if mean_current is not None:
            self._ql_data = {
                'time_range': (optimal_start, optimal_end),
                'mean_current': mean_current,
                'std_current': std_current,
                'median_current': median_current,
                'mad_current': mad_current,
                'n_points': n_points,
            }
            self.ql_time.config(text=f"{optimal_start:.1f} ~ {optimal_end:.1f} s")
            self.ql_mean.config(text=f"{mean_current:.2e} A")
            self.ql_conc.delete(0, tk.END)
            self.ql_conc.insert(0, "")
            self.quick_frame.pack(fill=tk.X, padx=5, pady=(0, 5), before=self.candidate_frame)
            self.ql_conc.focus_set()

    def _quick_confirm(self):
        if self._ql_data is None:
            return
        conc_str = self.ql_conc.get().strip()
        if not conc_str:
            return
        try:
            conc = float(conc_str)
        except ValueError:
            return

        d = self._ql_data
        region_idx = len(self.selected_regions) + 1
        region_data = {
            'index': region_idx,
            'time_range': d['time_range'],
            'mean_current': d['mean_current'],
            'std_current': d['std_current'],
            'median_current': d['median_current'],
            'mad_current': d['mad_current'],
            'n_points': d['n_points'],
            'concentration': conc,
            'transition_time': d['time_range'][0]
        }
        self.selected_regions.append(region_data)
        self.concentrations.append(conc)

        ci = len(self.candidate_regions) + 1
        self.candidate_regions.append({
            'index': ci,
            'time_range': d['time_range'],
            'mean_current': d['mean_current'],
            'std_current': d['std_current'],
            'median_current': d['median_current'],
            'mad_current': d['mad_current'],
            'n_points': d['n_points'],
            'concentration': conc
        })
        ct = f"Candidate {ci}: {d['time_range'][0]:.1f}-{d['time_range'][1]:.1f}s, {d['mean_current']:.2e}A, {conc} mM"
        self.candidate_listbox.insert(tk.END, ct)

        self._ql_data = None
        self.quick_frame.pack_forget()
        self.plot_main_graph()

    def _quick_cancel(self):
        self._ql_data = None
        self.quick_frame.pack_forget()
        self.plot_main_graph()

    def _get_xlim(self):
        try:
            xs = self.x_start_var.get()
            xe = self.x_end_var.get()
            if xs and xe:
                xmin, xmax = float(xs), float(xe)
                if xmin < xmax:
                    return (xmin, xmax)
        except (ValueError, TypeError):
            pass
        return None

    def _apply_x_range(self):
        xlim = self._get_xlim()
        if xlim:
            self.ax.set_xlim(*xlim)
            self.canvas.draw()

    def _reset_x_range(self):
        self.x_start_var.set("")
        self.x_end_var.set("")
        self.ax.set_xlim(self.time_data[0], self.time_data[-1])
        self.canvas.draw()

    def open_advanced_settings(self):
        def on_settings_applied(settings):
            self.advanced_settings.update(settings)

        AdvancedSettingsWindow(self.window, on_settings_applied)
    
    def auto_detect_regions(self):
        
        try:
            # 使用自动检测算法
            steady_intervals = find_steady_state_intervals_auto(
                self.time_data, self.current_data, min_interval_length=1.0
            )
            
            if not steady_intervals:
                messagebox.showinfo("自动检测", "未自动找到稳态区间。")
                return
            
            # 清空候选列表
            self.candidate_regions.clear()
            self.candidate_listbox.delete(0, tk.END)
            
            # 处理每个检测到的区间
            for i, (start_idx, end_idx) in enumerate(steady_intervals):
                start_time = self.time_data[start_idx]
                end_time = self.time_data[end_idx]
                
                currents = self.current_data[start_idx:end_idx+1]
                mean_current = np.mean(currents)
                std_current = np.std(currents)
                median_current = np.median(currents)
                mad_current = np.median(np.abs(currents - median_current))
                
                # 创建候选区间
                candidate = {
                    'index': i + 1,
                    'time_range': (start_time, end_time),
                    'mean_current': mean_current,
                    'std_current': std_current,
                    'median_current': median_current,
                    'mad_current': mad_current,
                    'n_points': end_idx - start_idx + 1
                }
                self.candidate_regions.append(candidate)
                
                # 添加到列表
                candidate_text = f"Candidate {i+1}: {start_time:.1f}-{end_time:.1f}s, {mean_current:.2e}A"
                self.candidate_listbox.insert(tk.END, candidate_text)
            
            # 重新绘制图形
            self.plot_main_graph()
            
            messagebox.showinfo("自动检测",
                              f"Found {len(steady_intervals)} candidate steady-state regions.\n"
                              f"Select candidates from the list and click 'Add Selected'.")
        except Exception as e:
            messagebox.showerror("Auto Detection Error", f"Error during auto-detection: {str(e)}")
    
    def add_selected_candidate(self):
        selection = self.candidate_listbox.curselection()
        if not selection:
            messagebox.showwarning("警告", "请先选择候选区间")
            return
        
        for idx in sorted(selection, reverse=True):
            if idx < len(self.candidate_regions):
                candidate = self.candidate_regions[idx]

                if candidate.get('concentration') is not None:
                    continue

                region_idx = len(self.selected_regions) + 1
                conc = self.get_glucose_concentration(region_idx, candidate['time_range'], is_candidate=True)
                if conc is None:
                    continue

                # 添加到已选区域
                region_data = {
                    'index': region_idx,
                    'time_range': candidate['time_range'],
                    'mean_current': candidate['mean_current'],
                    'std_current': candidate['std_current'],
                    'median_current': candidate.get('median_current', candidate['mean_current']),
                    'mad_current': candidate.get('mad_current', candidate['std_current']),
                    'n_points': candidate['n_points'],
                    'concentration': conc,
                    'transition_time': candidate['time_range'][0]
                }
                self.selected_regions.append(region_data)
                self.concentrations.append(conc)
                
                # 响应时间
                if len(self.selected_regions) > 1:
                    prev_region = self.selected_regions[-2]
                    resp_time = calculate_response_time(
                        self.time_data, self.current_data, candidate['time_range'][0]
                    )
                    if resp_time is not None:
                        self.response_times.append({
                            'from_region': prev_region['index'],
                            'to_region': region_idx,
                            'response_time': resp_time
                        })
                
                # 从候选列表中移除
                self.candidate_listbox.delete(idx)
        
        # 重新绘制图形
        self.plot_main_graph()

    def edit_candidate(self):
        sel = self.candidate_listbox.curselection()
        if not sel:
            messagebox.showwarning("警告", "请选择要编辑的候选。")
            return
        idx = sel[0]
        if idx >= len(self.candidate_regions):
            return
        c = self.candidate_regions[idx]

        dlg = tk.Toplevel(self.window)
        dlg.title(f"Edit Candidate {c['index']}")
        dlg.geometry("360x280")
        dlg.transient(self.window)
        dlg.grab_set()
        dlg.update_idletasks()
        w, h = dlg.winfo_width(), dlg.winfo_height()
        x = (dlg.winfo_screenwidth() // 2) - (w // 2)
        y = (dlg.winfo_screenheight() // 2) - (h // 2)
        dlg.geometry(f'+{x}+{y}')

        frame = ttk.Frame(dlg, padding=20)
        frame.pack(fill=tk.BOTH, expand=True)

        ttk.Label(frame, text="Time Range", font=("Times New Roman", 11, "bold")).pack(anchor=tk.W)
        tr_frame = ttk.Frame(frame)
        tr_frame.pack(fill=tk.X, pady=(4, 12))
        ttk.Label(tr_frame, text="Start (s):", font=("Times New Roman", 10)).pack(side=tk.LEFT)
        start_var = tk.StringVar(value=f"{c['time_range'][0]:.2f}")
        ttk.Entry(tr_frame, textvariable=start_var, width=10).pack(side=tk.LEFT, padx=4)
        ttk.Label(tr_frame, text="End (s):", font=("Times New Roman", 10)).pack(side=tk.LEFT, padx=(8, 0))
        end_var = tk.StringVar(value=f"{c['time_range'][1]:.2f}")
        ttk.Entry(tr_frame, textvariable=end_var, width=10).pack(side=tk.LEFT, padx=4)

        ttk.Label(frame, text="Glucose Concentration",
                  font=("Times New Roman", 11, "bold")).pack(anchor=tk.W, pady=(0, 4))
        conc_var = tk.StringVar(value=str(c.get('concentration', '')))
        ttk.Entry(frame, textvariable=conc_var, width=12,
                  font=("Times New Roman", 12)).pack(anchor=tk.W)
        ttk.Label(frame, text="mM", foreground="gray",
                  font=("Times New Roman", 9)).pack(anchor=tk.W)

        result = {"ok": False}

        def on_ok():
            try:
                ns, ne = float(start_var.get()), float(end_var.get())
                if ns >= ne:
                    messagebox.showerror("错误", "Start must be < end")
                    return
                conc_str = conc_var.get().strip()
                if conc_str:
                    c['concentration'] = float(conc_str)
                c['time_range'] = (ns, ne)
                mask = (self.time_data >= ns) & (self.time_data <= ne)
                if mask.sum() > 1:
                    c['mean_current'] = float(np.mean(self.current_data[mask]))
                    c['std_current'] = float(np.std(self.current_data[mask]))
                    c['n_points'] = int(mask.sum())
                result["ok"] = True
                dlg.destroy()
            except ValueError:
                messagebox.showerror("错误", "Invalid numeric value")

        btn_frame = ttk.Frame(frame)
        btn_frame.pack(pady=(16, 0))
        ttk.Button(btn_frame, text="确定", command=on_ok, width=8).pack(side=tk.LEFT, padx=4)
        ttk.Button(btn_frame, text="取消", command=dlg.destroy, width=8).pack(side=tk.LEFT, padx=4)

        self.window.wait_window(dlg)
        if result["ok"]:
            for r in self.selected_regions:
                if abs(r['time_range'][0] - c['time_range'][0]) < 0.01:
                    r['time_range'] = c['time_range']
                    r['mean_current'] = c['mean_current']
                    r['std_current'] = c['std_current']
                    r['concentration'] = c.get('concentration', r.get('concentration'))
                    break
            self._refresh_candidate_listbox()
            self.plot_main_graph()

    def delete_candidate(self):
        sel = self.candidate_listbox.curselection()
        if not sel:
            messagebox.showwarning("警告", "请选择要删除的候选。")
            return
        idx = sel[0]
        if idx >= len(self.candidate_regions):
            return
        removed = self.candidate_regions.pop(idx)
        t0 = removed['time_range'][0]
        for i, r in enumerate(self.selected_regions):
            if abs(r['time_range'][0] - t0) < 0.01:
                self.selected_regions.pop(i)
                if i < len(self.concentrations):
                    self.concentrations.pop(i)
                break
        self._refresh_candidate_listbox()
        self.plot_main_graph()
        self.status_var.set("候选已删除")

    def _refresh_candidate_listbox(self):
        self.candidate_listbox.delete(0, tk.END)
        for i, c in enumerate(self.candidate_regions):
            c['index'] = i + 1
            conc_str = f", {c['concentration']} mM" if c.get('concentration') is not None else ""
            t = f"Candidate {i+1}: {c['time_range'][0]:.1f}-{c['time_range'][1]:.1f}s, {c['mean_current']:.2e}A{conc_str}"
            self.candidate_listbox.insert(tk.END, t)

    def clear_candidates(self):
        if not self.candidate_regions:
            return
        if not messagebox.askyesno("Confirm", "Clear all candidates?"):
            return
        times = {c["time_range"][0] for c in self.candidate_regions}
        self.selected_regions[:] = [r for r in self.selected_regions if not any(abs(r["time_range"][0] - t) < 0.01 for t in times)]
        self.concentrations[:] = [r.get("concentration", 0) for r in self.selected_regions]
        self.candidate_regions.clear()
        self.candidate_listbox.delete(0, tk.END)
        self.plot_main_graph()
        self.status_var.set("所有候选已清除")
    def start_selection(self):
        
        # 重新绘制图形
        self.plot_main_graph()
        
        # 添加 SpanSelector
        try:
            self.span = SpanSelector(self.ax, self.onselect, 'horizontal',
                                   useblit=True, props=dict(alpha=0.5, facecolor='red'))
        except:
            self.span = SpanSelector(self.ax, self.onselect, 'horizontal',
                                   useblit=True,
                                   rectprops=dict(alpha=0.5, facecolor='red'))
        
        self.canvas.draw()
    
    def clear_selections(self):
        if hasattr(self, 'span'):
            self.span = None
        
        self.selected_regions.clear()
        self.concentrations.clear()
        self.response_times.clear()
        self.candidate_regions.clear()
        self.candidate_listbox.delete(0, tk.END)
        self.plot_main_graph()
        self.status_var.set("所有选择已清除")
    
    def show_main_plot(self):
        if 'main' in self.plot_windows and self.plot_windows['main'].window.winfo_exists():
            self.plot_windows['main'].window.lift()
        else:
            self.plot_windows['main'] = MainPlotWindow(
                self.window, self.time_data, self.current_data,
                self.display_name, self.selected_regions,
                xlim=self._get_xlim()
            )
    
    def show_bar_chart(self):
        if 'bar' in self.plot_windows and self.plot_windows['bar'].window.winfo_exists():
            self.plot_windows['bar'].window.lift()
        else:
            self.plot_windows['bar'] = BarPlotWindow(
                self.window, self.selected_regions, self.concentrations
            )
    
    def show_calibration_plot(self):
        if len(self.concentrations) < 2:
            messagebox.showwarning("警告", "至少需要2个浓度进行校准")
            return
        
        if 'calibration' in self.plot_windows and self.plot_windows['calibration'].window.winfo_exists():
            self.plot_windows['calibration'].window.lift()
        else:
            baseline = self.selected_regions[0]['mean_current']
            current_changes = [r['mean_current'] - baseline for r in self.selected_regions]
            current_stds = [r['std_current'] for r in self.selected_regions]
            baseline_std = self.selected_regions[0]['std_current']
            
            self.plot_windows['calibration'] = CalibrationPlotWindow(
                self.window, self.concentrations, current_changes, current_stds,
                self.electrode_area_cm2, baseline_std, self.time_data, self.current_data
            )
    
    def show_response_plot(self):
        if not self.response_times:
            messagebox.showwarning("警告", "无响应时间数据")
            return
        
        if 'response' in self.plot_windows and self.plot_windows['response'].window.winfo_exists():
            self.plot_windows['response'].window.lift()
        else:
            self.plot_windows['response'] = ResponseTimePlotWindow(
                self.window, self.response_times
            )
    
    def show_statistics(self):
        if 'statistics' in self.plot_windows and self.plot_windows['statistics'].window.winfo_exists():
            self.plot_windows['statistics'].window.lift()
        else:
            self.plot_windows['statistics'] = StatisticsWindow(
                self.window, self.time_data, self.current_data,
                self.selected_regions, self.concentrations,
                self.response_times, self.electrode_diameter_mm,
                self.electrode_area_cm2
            )
    
    def perform_analysis(self):
        try:
            self.show_main_plot()
            self.show_bar_chart()
            
            if len(self.concentrations) >= 2:
                self.show_calibration_plot()
            
            if self.response_times:
                self.show_response_plot()
            
            self.show_statistics()
            
            self.status_var.set("分析完成 - 所有图表已在独立窗口打开")
        except Exception as e:
            messagebox.showerror("错误", f"Error during analysis: {str(e)}")
    
    def save_results(self):
        self.save_all_results()
    
    def save_all_results(self):
        try:
            # 创建保存目录
            base_dir = filedialog.askdirectory(title="Select directory to save results")
            if not base_dir:
                return
            
            timestamp = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
            save_dir = os.path.join(base_dir, f"i-t_Analysis_{timestamp}")
            os.makedirs(save_dir, exist_ok=True)

            xlim = self._get_xlim()  # user-set X range

            # 保存所有图表为JPG
            chart_dir = os.path.join(save_dir, "Charts")
            os.makedirs(chart_dir, exist_ok=True)
            
            # 保存主图
            fig_main = Figure(figsize=(12, 8), dpi=100)
            ax_main = fig_main.add_subplot(111)
            ax_main.plot(self.time_data, self.current_data, 'b-',
                        linewidth=1.5, alpha=0.8, label='Original data')
            
            colors = plt.cm.tab10(np.linspace(0, 1, 10))
            for i, region in enumerate(self.selected_regions):
                xmin, xmax = region['time_range']
                color = colors[i % len(colors)]
                ax_main.axvspan(xmin, xmax, alpha=0.2, color=color)
                ax_main.hlines(y=region['mean_current'], xmin=xmin, xmax=xmax,
                              colors=color, linewidth=2, linestyle='-')
            
            ax_main.set_xlabel('Time (s)', fontsize=FONT['axis_label'], fontname='Times New Roman')
            ax_main.set_ylabel('Current (A)', fontsize=FONT['axis_label'], fontname='Times New Roman')
            ax_main.set_title(f'i-t Curve - {self.display_name}',
                             fontsize=FONT['title'], fontweight='bold', fontname='Times New Roman')
            ax_main.grid(True, alpha=0.3, linestyle='--')
            ax_main.legend(loc='upper right', fontsize=FONT['ui_normal'], prop={'family': 'Times New Roman'})
            
            for label in (ax_main.get_xticklabels() + ax_main.get_yticklabels()):
                label.set_fontname('Times New Roman')
                label.set_fontsize(10)

            if xlim:
                ax_main.set_xlim(*xlim)
            save_for_publication(fig_main, os.path.join(chart_dir, "i-t_Curve"))
            plt.close(fig_main)
            
            # 保存条形图
            fig_bar = Figure(figsize=(10, 6), dpi=100)
            ax_bar = fig_bar.add_subplot(111)
            mean_currents = [r['mean_current'] for r in self.selected_regions]
            colors = plt.cm.tab10(np.linspace(0, 1, len(self.selected_regions)))
            
            bar_labels = [f'R{i+1}\n({c} mM)' for i, c in enumerate(self.concentrations)]
            x_pos = np.arange(len(self.selected_regions))
            bar_width = 0.6
            
            bars = ax_bar.bar(x_pos, mean_currents, width=bar_width,
                            color=colors, alpha=0.7, edgecolor='black')
            
            for i, (bar, current) in enumerate(zip(bars, mean_currents)):
                height = bar.get_height()
                va = 'bottom' if height >= 0 else 'top'
                offset = 0.01 * abs(height) if height != 0 else 0.001
                y_pos = height + offset if height >= 0 else height - offset
                
                # 格式化电流值为科学计数法
                if current == 0:
                    current_str = '0'
                else:
                    exponent = int(np.floor(np.log10(abs(current))))
                    coeff = current / 10 ** exponent
                    if exponent == 0:
                        current_str = f'{coeff:.2f} A'
                    else:
                        current_str = f'{coeff:.2f}×10{superscript_number(exponent)} A'
                
                ax_bar.text(bar.get_x() + bar.get_width() / 2, y_pos,
                          current_str, ha='center', fontsize=FONT['ui_normal'], fontname='Times New Roman', va=va)
            
            ax_bar.set_xlabel('Region (Concentration mM)', fontsize=FONT['axis_label'], fontname='Times New Roman')
            ax_bar.set_ylabel('Average Current (A)', fontsize=FONT['axis_label'], fontname='Times New Roman')
            ax_bar.set_title('Average Current in Each Region',
                           fontsize=FONT['title'], fontweight='bold', fontname='Times New Roman')
            ax_bar.set_xticks(x_pos)
            ax_bar.set_xticklabels(bar_labels, fontsize=FONT['ui_normal'], fontname='Times New Roman')
            
            for label in (ax_bar.get_xticklabels() + ax_bar.get_yticklabels()):
                label.set_fontname('Times New Roman')
                label.set_fontsize(10)
            
            save_for_publication(fig_bar, os.path.join(chart_dir, "Average_Current_Bar_Chart"))
            plt.close(fig_bar)
            
            if len(self.concentrations) >= 2:
                baseline = self.selected_regions[0]['mean_current']
                current_changes = [r['mean_current'] - baseline for r in self.selected_regions]
                current_stds = [r['std_current'] for r in self.selected_regions]
                
                # 使用两段式线性拟合
                segment1, segment2 = calculate_two_segment_linear_fit(
                    self.concentrations, current_changes, r_squared_threshold=0.99
                )
                
                if segment1 is not None or segment2 is not None:
                    fig_cal = Figure(figsize=(12, 8), dpi=100)
                    gs = GridSpec(2, 2, height_ratios=[2, 1])
                    ax_cal = fig_cal.add_subplot(gs[0, :])
                    
                    # 绘制带误差棒的点
                    colors = ['blue', 'green']
                    
                    # 绘制第一段拟合的点
                    if segment1 is not None:
                        seg1_concentrations = segment1['concentrations']
                        seg1_currents = segment1['currents']
                        seg1_stds = [current_stds[i] for i in range(segment1['start_idx'],
                                                                  segment1['end_idx']+1)]
                        
                        ax_cal.errorbar(
                            seg1_concentrations,
                            seg1_currents,
                            yerr=seg1_stds,
                            fmt='s', color=colors[0], ecolor=colors[0], elinewidth=2, capsize=6,
                            markersize=8, markeredgewidth=1.5, markerfacecolor='white',
                            label='Segment 1 data', zorder=5
                        )
                        
                        # 绘制第一段拟合线
                        x_fit1 = np.linspace(min(seg1_concentrations),
                                           max(seg1_concentrations), 100)
                        y_fit1 = segment1['slope'] * x_fit1 + segment1['intercept']
                        ax_cal.plot(x_fit1, y_fit1, colors[0], linewidth=3, zorder=4,
                                  label=f'Segment 1: R²={segment1["r_squared"]:.4f}')
                    
                    # 绘制第二段拟合的点
                    if segment2 is not None:
                        seg2_concentrations = segment2['concentrations']
                        seg2_currents = segment2['currents']
                        seg2_stds = [current_stds[i] for i in range(segment2['start_idx'],
                                                                  segment2['end_idx']+1)]
                        
                        ax_cal.errorbar(
                            seg2_concentrations,
                            seg2_currents,
                            yerr=seg2_stds,
                            fmt='s', color=colors[1], ecolor=colors[1], elinewidth=2, capsize=6,
                            markersize=8, markeredgewidth=1.5, markerfacecolor='white',
                            label='Segment 2 data', zorder=5
                        )
                        
                        # 绘制第二段拟合线
                        x_fit2 = np.linspace(min(seg2_concentrations),
                                           max(seg2_concentrations), 100)
                        y_fit2 = segment2['slope'] * x_fit2 + segment2['intercept']
                        ax_cal.plot(x_fit2, y_fit2, colors[1], linewidth=3, zorder=4,
                                  label=f'Segment 2: R²={segment2["r_squared"]:.4f}')
                    
                    # 绘制未被拟合的点
                    fitted_indices = set()
                    if segment1 is not None:
                        fitted_indices.update(range(segment1['start_idx'], segment1['end_idx']+1))
                    if segment2 is not None:
                        fitted_indices.update(range(segment2['start_idx'], segment2['end_idx']+1))
                    
                    unfitted_concentrations = []
                    unfitted_currents = []
                    unfitted_stds = []
                    for i in range(len(self.concentrations)):
                        if i not in fitted_indices:
                            unfitted_concentrations.append(self.concentrations[i])
                            unfitted_currents.append(current_changes[i])
                            unfitted_stds.append(current_stds[i])
                    
                    if unfitted_concentrations:
                        ax_cal.errorbar(
                            unfitted_concentrations,
                            unfitted_currents,
                            yerr=unfitted_stds,
                            fmt='x', color='gray', ecolor='gray', elinewidth=1, capsize=4,
                            markersize=10, markeredgewidth=2,
                            label='Unfitted data', zorder=3, alpha=0.5
                        )
                    
                    # 灵敏度和LOD
                    sensitivities = []
                    for i in range(1, len(self.concentrations)):
                        sensitivity = calculate_sensitivity(
                            current_changes[i],
                            self.concentrations[i],
                            self.electrode_area_cm2
                        )
                        sensitivities.append(sensitivity)
                    
                    avg_sensitivity = np.mean(sensitivities) if sensitivities else 0
                    lod = calculate_lod(self.selected_regions[0]['std_current'], avg_sensitivity,
                                      self.electrode_area_cm2)
                    
                    # 添加统计信息
                    info_text = ""
                    if segment1 is not None:
                        slope_str = format_sci_notation(segment1['slope'], segment1['slope_std'])
                        intercept_str = format_sci_notation(segment1['intercept'], segment1['intercept_std'])
                        sensitivity_seg1 = calculate_sensitivity(segment1['slope'], 1.0, self.electrode_area_cm2)
                        lod_seg1 = calculate_lod(self.selected_regions[0]['std_current'], sensitivity_seg1, self.electrode_area_cm2)
                        
                        info_text += f'Segment 1: y = {slope_str}·x + {intercept_str}\n'
                        info_text += f'R² = {segment1["r_squared"]:.4f}\n'
                        info_text += f'Range: {segment1["concentrations"][0]:.1f} - {segment1["concentrations"][-1]:.1f} mM\n'
                        info_text += f'Sensitivity: {sensitivity_seg1:.1f} μA·mM⁻¹·cm⁻²\n'
                        info_text += f'LOD: {lod_seg1:.3f} mM\n\n'
                    
                    if segment2 is not None:
                        slope_str = format_sci_notation(segment2['slope'], segment2['slope_std'])
                        intercept_str = format_sci_notation(segment2['intercept'], segment2['intercept_std'])
                        sensitivity_seg2 = calculate_sensitivity(segment2['slope'], 1.0, self.electrode_area_cm2)
                        lod_seg2 = calculate_lod(self.selected_regions[0]['std_current'], sensitivity_seg2, self.electrode_area_cm2)
                        
                        info_text += f'Segment 2: y = {slope_str}·x + {intercept_str}\n'
                        info_text += f'R² = {segment2["r_squared"]:.4f}\n'
                        info_text += f'Range: {segment2["concentrations"][0]:.1f} - {segment2["concentrations"][-1]:.1f} mM\n'
                        info_text += f'Sensitivity: {sensitivity_seg2:.1f} μA·mM⁻¹·cm⁻²\n'
                        info_text += f'LOD: {lod_seg2:.3f} mM\n\n'
                    
                    info_text += f'Overall Sensitivity: {avg_sensitivity:.1f} μA·mM⁻¹·cm⁻²\n'
                    info_text += f'Overall LOD: {lod:.3f} mM'
                    
                    ax_cal.text(0.05, 0.95, info_text, transform=ax_cal.transAxes,
                              fontsize=FONT['ui_normal'], fontname='Times New Roman',
                              verticalalignment='top',
                              bbox=dict(boxstyle="round,pad=0.5", fc="lightyellow", alpha=0.8))
                    
                    ax_cal.set_xlabel('Glucose Concentration (mM)', fontsize=FONT['axis_label'], fontname='Times New Roman')
                    ax_cal.set_ylabel('Current Change ΔI (A)', fontsize=FONT['axis_label'], fontname='Times New Roman')
                    ax_cal.set_title('Calibration Curve', fontsize=FONT['title'], fontweight='bold',
                                   fontname='Times New Roman')
                    ax_cal.grid(True, alpha=0.3)
                    ax_cal.legend(loc='upper left', fontsize=FONT['ui_normal'], prop={'family': 'Times New Roman'})
                    
                    def sci_formatter(x, p):
                        if x == 0:
                            return '0'
                        exponent = int(np.floor(np.log10(abs(x))))
                        coeff = x / 10 ** exponent
                        if exponent == 0:
                            return f'{coeff:.1f}'
                        else:
                            return f'{coeff:.1f}×10{superscript_number(exponent)}'
                    
                    ax_cal.yaxis.set_major_formatter(FuncFormatter(sci_formatter))
                    
                    # 残差图
                    ax_res = fig_cal.add_subplot(gs[1, 0])
                    
                    # 残差
                    residuals = []
                    residual_concentrations = []
                    for i, (conc, current) in enumerate(zip(self.concentrations, current_changes)):
                        if segment1 and i <= segment1['end_idx']:
                            predicted = segment1['slope'] * conc + segment1['intercept']
                        elif segment2 and i >= segment2['start_idx'] and i <= segment2['end_idx']:
                            predicted = segment2['slope'] * conc + segment2['intercept']
                        else:
                            continue
                        residuals.append(current - predicted)
                        residual_concentrations.append(conc)
                    
                    if residuals:
                        residuals = np.array(residuals)
                        residual_concentrations = np.array(residual_concentrations)
                        
                        ax_res.scatter(residual_concentrations, residuals, color='green', s=40,
                                     label='Residuals')
                        ax_res.axhline(y=0, color='gray', linestyle='-', alpha=0.5)
                        
                        residual_mean = np.mean(residuals)
                        residual_std = np.std(residuals)
                        
                        ax_res.text(0.05, 0.95,
                                  f'Mean: {format_sci_notation(residual_mean)}\nStd: {format_sci_notation(residual_std)}',
                                  transform=ax_res.transAxes,
                                  fontsize=FONT['ui_normal'], fontname='Times New Roman',
                                  verticalalignment='top',
                                  bbox=dict(boxstyle="round,pad=0.3", fc="lightgreen", alpha=0.8))
                        
                        ax_res.set_xlabel('Glucose Concentration (mM)', fontsize=FONT['axis_label'], fontname='Times New Roman')
                        ax_res.set_ylabel('Residuals (A)', fontsize=FONT['axis_label'], fontname='Times New Roman')
                        ax_res.set_title('Residual Plot', fontsize=FONT['title'], fontweight='bold',
                                       fontname='Times New Roman')
                        ax_res.grid(True, alpha=0.3)
                        ax_res.yaxis.set_major_formatter(FuncFormatter(sci_formatter))
                    
                    # 残差直方图
                    ax_hist = fig_cal.add_subplot(gs[1, 1])
                    if residuals:
                        n, bins, patches = ax_hist.hist(residuals, bins=10, color='skyblue',
                                                       alpha=0.7, edgecolor='black', density=True)
                        
                        x = np.linspace(min(residuals), max(residuals), 100)
                        p = norm.pdf(x, residual_mean, residual_std)
                        ax_hist.plot(x, p, 'r-', linewidth=2, label='Normal Fit')
                        
                        ax_hist.set_xlabel('Residuals (A)', fontsize=FONT['axis_label'], fontname='Times New Roman')
                        ax_hist.set_ylabel('Density', fontsize=FONT['axis_label'], fontname='Times New Roman')
                        ax_hist.set_title('Residual Distribution', fontsize=FONT['title'], fontweight='bold',
                                        fontname='Times New Roman')
                        ax_hist.grid(True, alpha=0.3)
                        ax_hist.xaxis.set_major_formatter(FuncFormatter(sci_formatter))
                    
                    for ax in [ax_cal, ax_res, ax_hist]:
                        for label in (ax.get_xticklabels() + ax.get_yticklabels()):
                            label.set_fontname('Times New Roman')
                            label.set_fontsize(9)
                    
                    save_for_publication(fig_cal, os.path.join(chart_dir, "Calibration_Curve"))
                    plt.close(fig_cal)
            
            # 保存Excel数据
            excel_path = os.path.join(save_dir, "Analysis_Results.xlsx")
            with pd.ExcelWriter(excel_path, engine='xlsxwriter') as writer:
                # 保存基本统计数据
                basic_stats = {
                    'Parameter': ['File Name', 'Electrode Diameter (mm)', 'Electrode Area (cm²)',
                                'Time Range (s)', 'Data Points', 'Current Range (A)', 'Selected Regions',
                                'Concentration Range (mM)'],
                    'Value': [self.display_name, self.electrode_diameter_mm,
                            f"{self.electrode_area_cm2:.4f}",
                            f"{self.time_data[0]:.1f} - {self.time_data[-1]:.1f}",
                            len(self.time_data),
                            f"{np.min(self.current_data):.2e} - {np.max(self.current_data):.2e}",
                            len(self.selected_regions), ""]
                }
                
                if self.concentrations:
                    basic_stats['Value'][7] = f"{min(self.concentrations):.1f} - {max(self.concentrations):.1f}"
                
                if self.response_times:
                    avg_response = np.mean([r['response_time'] for r in self.response_times])
                    basic_stats['Parameter'].append('Average Response Time (s)')
                    basic_stats['Value'].append(f"{avg_response:.2f}")
                
                df_basic = pd.DataFrame(basic_stats)
                df_basic.to_excel(writer, sheet_name='Basic Statistics', index=False)
                
                df_original = pd.DataFrame({
                    'Time (s)': self.time_data,
                    'Current (A)': self.current_data
                })
                df_original.to_excel(writer, sheet_name='Original Data', index=False)
                
                if self.selected_regions:
                    region_data = []
                    for region in self.selected_regions:
                        region_data.append({
                            'Region': region['index'],
                            'Start Time (s)': region['time_range'][0],
                            'End Time (s)': region['time_range'][1],
                            'Concentration (mM)': region['concentration'],
                            'Mean Current (A)': region['mean_current'],
                            'Std Current (A)': region['std_current'],
                            'Median Current (A)': region.get('median_current', np.nan),
                            'MAD Current (A)': region.get('mad_current', np.nan),
                            'Number of Points': region['n_points']
                        })
                    
                    df_regions = pd.DataFrame(region_data)
                    df_regions.to_excel(writer, sheet_name='Steady State Regions', index=False)
                
                if len(self.concentrations) >= 2:
                    baseline = self.selected_regions[0]['mean_current']
                    current_changes = [r['mean_current'] - baseline for r in self.selected_regions]
                    current_stds = [r['std_current'] for r in self.selected_regions]
                    
                    df_calibration = pd.DataFrame({
                        'Concentration (mM)': self.concentrations,
                        'Current Change (A)': current_changes,
                        'Current Std (A)': current_stds
                    })
                    df_calibration.to_excel(writer, sheet_name='Calibration Data', index=False)
                    
                    # 使用两段式线性拟合
                    segment1, segment2 = calculate_two_segment_linear_fit(
                        self.concentrations, current_changes, r_squared_threshold=0.99
                    )
                    
                    if segment1 is not None or segment2 is not None:
                        # 残差
                        residuals = []
                        predicted_values = []
                        for i, (conc, current) in enumerate(zip(self.concentrations, current_changes)):
                            if segment1 and i <= segment1['end_idx']:
                                predicted = segment1['slope'] * conc + segment1['intercept']
                            elif segment2 and i >= segment2['start_idx'] and i <= segment2['end_idx']:
                                predicted = segment2['slope'] * conc + segment2['intercept']
                            else:
                                predicted = 0
                            residuals.append(current - predicted)
                            predicted_values.append(predicted)
                        
                        df_residuals = pd.DataFrame({
                            'Concentration (mM)': self.concentrations,
                            'Current Change (A)': current_changes,
                            'Current Std (A)': current_stds,
                            'Predicted (A)': predicted_values,
                            'Residuals (A)': residuals
                        })
                        df_residuals.to_excel(writer, sheet_name='Residuals', index=False)
                        
                        # 保存校准统计
                        sensitivities = []
                        for i in range(1, len(self.concentrations)):
                            sensitivity = calculate_sensitivity(
                                current_changes[i],
                                self.concentrations[i],
                                self.electrode_area_cm2
                            )
                            sensitivities.append(sensitivity)
                        
                        avg_sensitivity = np.mean(sensitivities) if sensitivities else 0
                        baseline_std = self.selected_regions[0]['std_current']
                        lod = calculate_lod(baseline_std, avg_sensitivity, self.electrode_area_cm2)
                        
                        cal_stats = []
                        if segment1 is not None:
                            sensitivity_seg1 = calculate_sensitivity(segment1['slope'], 1.0, self.electrode_area_cm2)
                            lod_seg1 = calculate_lod(baseline_std, sensitivity_seg1, self.electrode_area_cm2)
                            
                            cal_stats.append(['Segment 1 - Slope (A/mM)', segment1['slope']])
                            cal_stats.append(['Segment 1 - Slope Std', segment1['slope_std']])
                            cal_stats.append(['Segment 1 - Intercept (A)', segment1['intercept']])
                            cal_stats.append(['Segment 1 - Intercept Std', segment1['intercept_std']])
                            cal_stats.append(['Segment 1 - R²', segment1['r_squared']])
                            cal_stats.append(['Segment 1 - Std Error', segment1['std_err']])
                            cal_stats.append(['Segment 1 - Range (mM)',
                                            f"{segment1['concentrations'][0]:.1f} - {segment1['concentrations'][-1]:.1f}"])
                            cal_stats.append(['Segment 1 - Sensitivity (μA·mM⁻¹·cm⁻²)', sensitivity_seg1])
                            cal_stats.append(['Segment 1 - LOD (mM)', lod_seg1])
                        
                        if segment2 is not None:
                            sensitivity_seg2 = calculate_sensitivity(segment2['slope'], 1.0, self.electrode_area_cm2)
                            lod_seg2 = calculate_lod(baseline_std, sensitivity_seg2, self.electrode_area_cm2)
                            
                            cal_stats.append(['Segment 2 - Slope (A/mM)', segment2['slope']])
                            cal_stats.append(['Segment 2 - Slope Std', segment2['slope_std']])
                            cal_stats.append(['Segment 2 - Intercept (A)', segment2['intercept']])
                            cal_stats.append(['Segment 2 - Intercept Std', segment2['intercept_std']])
                            cal_stats.append(['Segment 2 - R²', segment2['r_squared']])
                            cal_stats.append(['Segment 2 - Std Error', segment2['std_err']])
                            cal_stats.append(['Segment 2 - Range (mM)',
                                            f"{segment2['concentrations'][0]:.1f} - {segment2['concentrations'][-1]:.1f}"])
                            cal_stats.append(['Segment 2 - Sensitivity (μA·mM⁻¹·cm⁻²)', sensitivity_seg2])
                            cal_stats.append(['Segment 2 - LOD (mM)', lod_seg2])
                        
                        cal_stats.append(['Overall Sensitivity (μA·mM⁻¹·cm⁻²)', avg_sensitivity])
                        cal_stats.append(['Overall LOD (mM)', lod])
                        
                        df_cal_stats = pd.DataFrame(cal_stats, columns=['Parameter', 'Value'])
                        df_cal_stats.to_excel(writer, sheet_name='Calibration Statistics', index=False)
                
                if self.response_times:
                    resp_data = []
                    for i, resp in enumerate(self.response_times):
                        resp_data.append({
                            'Transition': f'{resp["from_region"]}→{resp["to_region"]}',
                            'Response Time (s)': resp['response_time']
                        })
                    
                    avg_response = np.mean([r['response_time'] for r in self.response_times])
                    resp_data.append({
                        'Transition': 'Average',
                        'Response Time (s)': avg_response
                    })
                    
                    df_resp = pd.DataFrame(resp_data)
                    df_resp.to_excel(writer, sheet_name='Response Times', index=False)
            
            messagebox.showinfo("保存成功",
                              f"All results saved to:\n{save_dir}\n\n"
                              f"Charts saved to: {chart_dir}\n"
                              f"Excel data saved to: {excel_path}")
        except Exception as e:
            messagebox.showerror("错误", f"Error saving results: {str(e)}")
    
    def on_close(self):
        # 关闭所有子窗口
        import matplotlib.pyplot as plt
        for window_name, plot_window in self.plot_windows.items():
            if hasattr(plot_window, 'fig'):
                plt.close(plot_window.fig)
            if hasattr(plot_window, 'window') and plot_window.window.winfo_exists():
                plot_window.window.destroy()

        if messagebox.askokcancel("退出", "确定要退出分析窗口吗？"):
            if hasattr(self, 'fig'):
                plt.close(self.fig)
            self.window.destroy()


class ITDataAnalyzerApp:
    
    def __init__(self, root):
        self.root = root
        self._tk_root = root if isinstance(root, tk.Tk) else root.winfo_toplevel()
        tk._default_root = self._tk_root
        self.root.title("增强型i-t数据分析器 - 葡萄糖传感器")
        self.root.geometry("700x500")
        
        # 设置应用程序图标
        try:
            self.root.iconbitmap(default="")
        except:
            pass
        
        # 变量
        self.directory_path = tk.StringVar()
        self.selected_file = tk.StringVar()
        self.electrode_diameter = tk.StringVar(value="3.0")
        
        # 文件列表
        self.file_list = []
        
        self.create_widgets()
        
        # 绑定窗口关闭事件
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
    
    def create_widgets(self):
        # 主框架
        main_frame = ttk.Frame(self.root, padding="20")
        main_frame.pack(fill=tk.BOTH, expand=True)
        
        # 标题
        title_label = ttk.Label(main_frame, text="增强型葡萄糖传感器i-t数据分析器",
                              font=("Times New Roman", 16, "bold"))
        title_label.pack(pady=(0, 20))
        
        # 目录选择
        dir_frame = ttk.LabelFrame(main_frame, text="数据目录", padding="10")
        dir_frame.pack(fill=tk.X, pady=(0, 10))
        
        dir_label = ttk.Label(dir_frame, text="选择目录:",
                            font=("Times New Roman", 10))
        dir_label.pack(side=tk.LEFT, padx=(0, 10))
        
        dir_entry = ttk.Entry(dir_frame, textvariable=self.directory_path, width=50)
        dir_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 10))
        
        browse_button = ttk.Button(dir_frame, text="浏览",
                                  command=self.browse_directory, width=10)
        browse_button.pack(side=tk.RIGHT)
        
        # 文件列表
        file_frame = ttk.LabelFrame(main_frame, text="选择文件", padding="10")
        file_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))
        
        listbox_frame = ttk.Frame(file_frame)
        listbox_frame.pack(fill=tk.BOTH, expand=True)
        
        scrollbar = ttk.Scrollbar(listbox_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        
        self.file_listbox = tk.Listbox(listbox_frame, height=6, width=70,
                                     yscrollcommand=scrollbar.set)
        self.file_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.file_listbox.yview)
        
        # 绑定选择事件
        self.file_listbox.bind('<<ListboxSelect>>', self.on_file_select)
        
        param_frame = ttk.LabelFrame(main_frame, text="分析参数", padding="10")
        param_frame.pack(fill=tk.X, pady=(0, 10))
        
        # 电极直径
        diameter_label = ttk.Label(param_frame, text="电极直径 (mm):",
                                 font=("Times New Roman", 10))
        diameter_label.pack(side=tk.LEFT, padx=(0, 10))
        
        diameter_entry = ttk.Entry(param_frame, textvariable=self.electrode_diameter, width=10)
        diameter_entry.pack(side=tk.LEFT, padx=(0, 20))
        
        # 按钮框架
        button_frame = ttk.Frame(main_frame)
        button_frame.pack(pady=20)
        
        analyze_button = ttk.Button(button_frame, text="分析选中文件",
                                   command=self.analyze_selected_file, width=20)
        analyze_button.pack(side=tk.LEFT, padx=5)
        
        exit_button = ttk.Button(button_frame, text="退出",
                                command=self.on_closing, width=20)
        exit_button.pack(side=tk.LEFT, padx=5)
        
        # 状态标签
        self.status_label = ttk.Label(main_frame,
                                     text="请选择包含i-t数据文件的目录",
                                     relief=tk.SUNKEN, anchor=tk.W, padding=5,
                                     font=("Times New Roman", 9))
        self.status_label.pack(fill=tk.X, pady=(0, 20))
        
        # 使用说明
        instructions_frame = ttk.LabelFrame(main_frame, text="使用说明", padding="10")
        instructions_frame.pack(fill=tk.BOTH, expand=True)
        
        instructions_text = """Instructions:
1. Click "浏览" to select a directory containing i-t data files (.txt format)
2. Select a file from the list
3. Set electrode diameter (default 3.0 mm)
4. Click "分析选中文件" to start interactive analysis
5. In the new window, you can:
   - Click "高级设置" to configure interval selection parameters
   - Click "开始选择" to manually select steady-state regions
   - Click "自动检测" to automatically find candidate regions
   - Select candidates and click "添加选中" to convert them to regions
6. For each region, input glucose concentration (mM)
7. After selection, click "执行分析" to generate all charts
8. Click "保存结果" to save all charts and data

Enhanced Features:
- Optimized interval selection with limited expansion to prevent over-extension
- Export charts as JPG and data as Excel
- Improved bar chart display with less crowded X-axis labels
- Calibration curve with residual plots and linear equation with standard deviations
- Statistical information displayed as tables
- Each chart in a separate window with draggable legends
- All charts use Times New Roman font
- Scientific notation displayed as a×10^b format
- Error bars (standard deviations) shown on calibration curve
- Customizable minimum points for first segment linear fitting

Data format requirements:
- Files should be in .txt format
- Data should contain two columns: Time/sec and Current/A
- Supports comma, semicolon, or tab separation"""
        
        instructions_label = ttk.Label(instructions_frame, text=instructions_text,
                                     justify=tk.LEFT, font=("Times New Roman", 9))
        instructions_label.pack(anchor=tk.W)
    
    def browse_directory(self):
        directory = filedialog.askdirectory(title="Select i-t data directory")
        if directory:
            self.directory_path.set(directory)
            self.update_file_list(directory)
            self.update_status(f"Directory selected: {directory}")
    
    def update_file_list(self, directory):
        # 清空列表
        self.file_listbox.delete(0, tk.END)
        self.file_list = []
        
        # 获取所有txt文件
        txt_files = glob.glob(os.path.join(directory, "*.txt"))
        if txt_files:
            for file_path in txt_files:
                file_name = os.path.splitext(os.path.basename(file_path))[0]
                self.file_list.append(file_path)
                self.file_listbox.insert(tk.END, file_name)
            
            self.update_status(f"Found {len(txt_files)} txt files")
        else:
            self.update_status("目录中未找到txt文件")
    
    def on_file_select(self, event):
        selection = self.file_listbox.curselection()
        if selection:
            index = selection[0]
            if index < len(self.file_list):
                self.selected_file.set(self.file_list[index])
                self.update_status(f"Selected file: {os.path.splitext(os.path.basename(self.file_list[index]))[0]}")
    
    def update_status(self, message):
        self.status_label.config(text=message)
        self.root.update_idletasks()
    
    def analyze_selected_file(self):
        if not self.selected_file.get():
            messagebox.showerror("错误", "请先选择文件")
            return
        
        # 获取电极直径
        try:
            electrode_diameter = float(self.electrode_diameter.get())
            if electrode_diameter <= 0:
                messagebox.showerror("错误", "电极直径必须大于0")
                return
        except ValueError:
            messagebox.showerror("错误", "请输入有效的电极直径")
            return
        
        self.update_status(f"Analyzing file: {os.path.splitext(os.path.basename(self.selected_file.get()))[0]}")
        
        try:
            iw = InteractiveAnalysisWindow(self._tk_root, self.selected_file.get(), electrode_diameter)
            self.update_status(f"Opened analysis window: {os.path.splitext(os.path.basename(self.selected_file.get()))[0]}")
            # 确保窗口可见
            iw.window.deiconify()
            iw.window.lift()
        except Exception as e:
            error_msg = f"Error during analysis: {str(e)}"
            print(error_msg)
            messagebox.showerror("错误", error_msg)
            self.update_status("分析出错")
    
    def on_closing(self):
        if messagebox.askokcancel("退出", "确定要退出程序吗？"):
            self.root.destroy()
            sys.exit(0)


def main():
    
    
    
    # 检查必要的依赖
    try:
    
    # 创建并运行GUI应用程序
    root = tk.Tk()
    app = ITDataAnalyzerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()

