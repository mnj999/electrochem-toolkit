import matplotlib
from matplotlib.font_manager import FontManager
import warnings

warnings.filterwarnings("ignore", category=UserWarning)


def setup_fonts():
    # CJK字体优先级: Win10/macOS/Linux中文/日文/韩文环境测试
    # 回退链避免实验室机器出现豆腐块
    font_manager = FontManager()
    all_fonts = [f.name for f in font_manager.ttflist]

    preferred_fonts = [
        'DejaVu Sans', 'DejaVu Serif', 'Arial Unicode MS',
        'Arial', 'Liberation Sans', 'Noto Sans',
        'Noto Sans CJK SC', 'Noto Sans CJK TC', 'Noto Sans CJK JP',
        'Noto Sans CJK KR', 'Source Han Sans SC', 'Source Han Sans TC',
        'Microsoft YaHei', 'SimHei', 'SimSun',
        'KaiTi', 'FangSong', 'STSong', 'STKaiti',
        'Times New Roman', 'Helvetica', 'Tahoma', 'Verdana',
        'Segoe UI', 'Meiryo', 'Malgun Gothic',
    ]

    available_fonts = []
    for font in preferred_fonts:
        if any(font.lower() in f.lower() for f in all_fonts):
            for f in all_fonts:
                if font.lower() in f.lower():
                    if f not in available_fonts:
                        available_fonts.append(f)
                    break

    if not available_fonts:
        available_fonts = ['DejaVu Sans']

    matplotlib.rcParams['font.sans-serif'] = available_fonts
    matplotlib.rcParams['font.family'] = 'sans-serif'
    matplotlib.rcParams['axes.unicode_minus'] = True
    matplotlib.rcParams['axes.formatter.use_mathtext'] = False
    matplotlib.rcParams['axes.formatter.useoffset'] = False
    matplotlib.rcParams['svg.fonttype'] = 'none'

    return available_fonts


setup_fonts()


# ── Font sizes — single source of truth for all tools ───────────────────
# (16pt轴标签在300dpi期刊图中测试良好)
FONT = {
    'axis_label': 16,
    'tick_label': 12,
    'title': 16,
    'legend': 10,
    'annotation': 16,       # 干扰工具箭头标签
    'ui_small': 9,
    'ui_normal': 10,
    'heading': 14,
}


def get_font(key, default=None):
    return FONT.get(key, default)

