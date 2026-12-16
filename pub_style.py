import matplotlib
import matplotlib.pyplot as plt
import numpy as np

from shared_config import FONT

# ── Figure sizes (inches) — Nature single 89mm, double 183mm ────────────
FIG_SINGLE = (3.5, 2.6)      # ~89 x 66 mm
FIG_DOUBLE = (7.2, 4.5)      # ~183 x 114 mm
FIG_SINGLE_SQUARE = (3.5, 3.2)
FIG_DOUBLE_TALL = (7.2, 3.0)  # dual panels side-by-side
FIG_HALF_PAGE = (5.5, 4.0)

# Okabe-Ito palette — safe for deuteranopia/protanopia
CB_COLORS = [
    '#0072B2',  # Blue
    '#D55E00',  # Vermillion
    '#009E73',  # Bluish green
    '#CC79A7',  # Reddish purple
    '#F0E442',  # Yellow
    '#56B4E9',  # Sky blue
    '#E69F00',  # Orange
    '#000000',  # Black
]


def get_cb_cycle(n):
    return [CB_COLORS[i % len(CB_COLORS)] for i in range(n)]


def apply_pub_style(ax, *, tick_size=None, label_size=None, title_size=None,
                     line_width=0.6, tick_length=3.5, tick_width=0.6):
    if tick_size is None:
        tick_size = FONT['tick_label']
    if label_size is None:
        label_size = FONT['axis_label']
    if title_size is None:
        title_size = FONT['title']

    for spine in ax.spines.values():
        spine.set_linewidth(line_width)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)

    ax.tick_params(
        direction='in',
        length=tick_length,
        width=tick_width,
        labelsize=tick_size,
        pad=3,
        top=False,
        right=False,
    )

    from matplotlib.ticker import ScalarFormatter
    ax.yaxis.set_major_formatter(ScalarFormatter(useMathText=True))
    ax.ticklabel_format(axis='y', style='scientific', scilimits=(-2, 4))
    offset_text = ax.yaxis.get_offset_text()
    if offset_text:
        offset_text.set_fontsize(tick_size)

    if ax.get_xlabel():
        ax.set_xlabel(ax.get_xlabel(), fontsize=label_size, fontfamily='sans-serif')
    if ax.get_ylabel():
        ax.set_ylabel(ax.get_ylabel(), fontsize=label_size, fontfamily='sans-serif')

    # Nature通常不加图标题 — 仅多面板布局保留
    if title_size and title_size > 0 and ax.get_title():
        ax.set_title(ax.get_title(), fontsize=title_size, fontfamily='sans-serif',
                     fontweight='bold', pad=8)
    else:
        ax.set_title('')

    ax.grid(False)

    legend = ax.get_legend()
    if legend is not None:
        legend.set_frame_on(False)
        legend.get_frame().set_alpha(0)
        for text in legend.get_texts():
            text.set_fontsize(FONT['legend'])

    return ax


def style_legend(ax, *, fontsize=None, loc='best', ncol=1, draggable=True):
    if fontsize is None:
        fontsize = FONT['legend']
    handles, labels = ax.get_legend_handles_labels()
    if not handles:
        return None
    legend = ax.legend(handles, labels, loc=loc, fontsize=fontsize,
                       ncol=ncol, frameon=False, handlelength=1.5,
                       handletextpad=0.5, borderpad=0.2, labelspacing=0.3)
    if draggable:
        legend.set_draggable(True)
    return legend


def add_zero_lines(ax, *, x=True, y=True, color='black', lw=0.5,
                    linestyle='-', alpha=0.6, zorder=0):
    # 零交叉参考线 — CV氧化还原峰/EIS实轴
    if x:
        ax.axhline(y=0, color=color, linewidth=lw, linestyle=linestyle,
                   alpha=alpha, zorder=zorder)
    if y:
        ax.axvline(x=0, color=color, linewidth=lw, linestyle=linestyle,
                   alpha=alpha, zorder=zorder)


def finalize_figure(fig, tight=True, pad=0.5):
    fig.patch.set_facecolor('white')
    if tight:
        fig.tight_layout(pad=pad)
    return fig


def save_for_publication(fig, base_path, *, dpi=600, formats=('pdf', 'png')):
    # pdf/svg: 矢量, dpi忽略; png: 按指定dpi栅格化
    paths = []
    for fmt in formats:
        path = f"{base_path}.{fmt}"
        fig.savefig(path, format=fmt, dpi=dpi if fmt not in ('pdf', 'svg', 'eps') else None,
                   facecolor='white', edgecolor='none')
        paths.append(path)
        
    return paths


# ── Global rcParams (Nature/Science defaults) ──────────────────────────────
# pdf.fonttype=42 → TrueType嵌入, Illustrator可编辑
matplotlib.rcParams.update({
    'font.family': 'sans-serif',
    'font.sans-serif': ['Arial', 'Helvetica', 'DejaVu Sans', 'Liberation Sans'],
    'font.size': FONT['ui_normal'],
    'axes.titlesize': FONT['title'],
    'axes.labelsize': FONT['axis_label'],
    'axes.linewidth': 0.6,
    'xtick.labelsize': FONT['tick_label'],
    'ytick.labelsize': FONT['tick_label'],
    'xtick.major.size': 3.5,
    'ytick.major.size': 3.5,
    'xtick.major.width': 0.6,
    'ytick.major.width': 0.6,
    'xtick.direction': 'in',
    'ytick.direction': 'in',
    'lines.linewidth': 1.2,
    'lines.markersize': 4,
    'axes.spines.top': False,
    'axes.spines.right': False,
    'legend.frameon': False,
    'legend.fontsize': FONT['legend'],
    'figure.facecolor': 'white',
    'axes.facecolor': 'white',
    'savefig.bbox': 'tight',
    'savefig.pad_inches': 0.05,
    'axes.grid': False,
    'grid.alpha': 0.15,
    'pdf.fonttype': 42,
    'ps.fonttype': 42,
    'svg.fonttype': 'none',
})
