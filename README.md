# 电化学工具箱 · Electrochem Toolkit

用 Python 桌面界面批量处理循环伏安（CV）、电化学阻抗谱（EIS）和计时电流（i–t）数据。可以叠加多组曲线、提取峰值、统计指定时间段的电流，并导出图表和数据。

## 在 Windows 上运行

准备带有 Tkinter 的 Python 3.11。下载并解压仓库，或用 Git 克隆项目。

```powershell
git clone https://github.com/mnj999/electrochem-toolkit.git
cd electrochem-toolkit
```

在项目目录打开 PowerShell，创建虚拟环境并启动工具箱。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install numpy pandas scipy matplotlib ttkbootstrap
.\.venv\Scripts\python.exe electrochem_toolkit.py
```

下次启动只需执行最后一行。如果依赖装在系统默认的 Python 环境里，也可以双击 [启动工具.bat](启动工具.bat)。批处理文件不会自动切换到项目的虚拟环境。

## 选择工具

| 标签页 | 输入文件 | 主要功能 |
| --- | --- | --- |
| [EIS](eis_tool.py) | TXT，频率、阻抗实部和虚部 | 绘制 Nyquist 图和 Bode 图 |
| [IT](it_interval_average_tool.py) | TXT、CSV，时间和电流 | 统计区间均值、标准差和标准误，导出 CSV 与图表 |
| [IT Decay](it_decay_tool.py) | TXT、CSV、DAT | 拟合电流衰减曲线，导出拟合结果 |
| [Interference](it_interference_tool.py) | TXT、CSV | 标注干扰响应、测量时间差并导出记录 |
| [CV Basic](cv_data_organizer.py) | TXT，电位和电流 | 提取各文件最后一个完整循环，叠加绘图 |
| [CV Advanced](cv_tool.py) | TXT、CSV、DAT | 标记氧化峰和还原峰，拟合峰电流与扫描速率的关系 |

两个 CV 工具在独立窗口运行。选中标签页后，点击 **Launch Standalone Window**。

## 试算一段电流的平均值

1. 新建一个空目录，把以下模拟数据保存为 `demo.csv`。第一列是时间（秒），第二列是电流（安培）。

   ```csv
   Time/sec,Current/A
   0,0.000001
   1,0.000002
   2,0.000003
   3,0.000004
   4,0.000005
   ```

2. 打开 **IT** 标签页，点击 **浏览**，选择包含 `demo.csv` 的目录。
3. 把起始时间设为 `1`，结束时间设为 `3`，点击 **确认分析**。
4. 区间包含两个端点，共有 3 个采样点，平均电流应为 **3 µA**。点击 **导出CSV** 可保存统计结果。

## 数据与已知限制

- 部分工具会把结果写回输入目录。建议用原始数据的副本分析，每组实验单独放在一个目录中。
- CV Advanced 优先从文件头读取扫描速率，其次尝试文件名。如果两者都没有提供速率，程序会使用文件序号。解释拟合结果前请核对横轴。
- [Glucose](glucose_calibration_tool.py) 葡萄糖校准脚本目前存在缩进错误，暂时无法启动。该模块还依赖 `ruptures`、`seaborn` 和 `XlsxWriter`。
