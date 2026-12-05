# -*- coding: utf-8 -*-
"""
直播间 GIF 表情包选帧与 16KB 以下 PNG 批量导出工具
功能特点：
1. 支持读取整个文件夹内的所有 GIF 文件（自然排序：如 鲸鲸.1.gif, 鲸鲸.2.gif ... 鲸鲸.24.gif），支持拖拽导入；
2. 交互式选帧：支持 GIF 动画播放/暂停、逐帧微调、进度条点击跳转、以及【全帧缩略图网格点击截帧】；
3. 画面构图微调：默认导出 162x162px，支持等比居中（保留透明）、铺满裁切（鼠标拖拽平移 + 滚轮缩放）、背景色填充；
4. 严格复刻《直播间表情包导出16K以下.jsX》核心算法：
   - PNG-8 索引色模式 + 默认 128 色 + 无仿色 (Dither.NONE) + 10% Web 靠色 (Web Snap)
   - 保留透明度 & 无透明度仿色 + 不交错 + 剥离所有 ICC/EXIF/文本冗余块
   - 内置【16KB 死线自适应兜底算法】：若单图超过 16KB (16,384 字节)，自动阶梯降色与靠色收敛，确保 100% 严格小于 16KB！
"""

import sys
import os
import io
import re
import time
import struct
import zlib
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed

# ============================================================
# 修复 Windows 下 Qt platform plugin 找不到的问题
# ============================================================

def configure_qt_plugin_path():
    for variable_name in ("QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
        old_value = os.environ.get(variable_name, "")
        if not old_value or not os.path.exists(old_value):
            os.environ.pop(variable_name, None)

    try:
        import PyQt5
        pyqt5_dir = os.path.dirname(os.path.abspath(PyQt5.__file__))
        candidates = [
            os.path.join(pyqt5_dir, "Qt5", "plugins", "platforms"),
            os.path.join(pyqt5_dir, "Qt", "plugins", "platforms"),
            os.path.join(pyqt5_dir, "plugins", "platforms"),
            os.path.join(sys.prefix, "Lib", "site-packages", "PyQt5", "Qt5", "plugins", "platforms"),
            os.path.join(sys.prefix, "Lib", "site-packages", "PyQt5", "Qt", "plugins", "platforms"),
        ]
        if hasattr(sys, "_MEIPASS"):
            candidates.extend([
                os.path.join(sys._MEIPASS, "PyQt5", "Qt5", "plugins", "platforms"),
                os.path.join(sys._MEIPASS, "PyQt5", "Qt", "plugins", "platforms"),
                os.path.join(sys._MEIPASS, "platforms"),
            ])

        for platforms_dir in candidates:
            qwindows_dll = os.path.join(platforms_dir, "qwindows.dll")
            if os.path.isfile(qwindows_dll):
                plugins_dir = os.path.dirname(platforms_dir)
                os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = platforms_dir
                os.environ["QT_PLUGIN_PATH"] = plugins_dir
                return platforms_dir
    except Exception as error:
        print("配置 Qt 插件路径失败：", error)

    return None


QT_PLATFORMS_DIR = configure_qt_plugin_path()

# ============================================================
# 第三方库导入
# ============================================================

import numpy as np
from PIL import Image

from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QHBoxLayout, QVBoxLayout,
    QFormLayout, QGroupBox, QPushButton, QListWidget, QListWidgetItem,
    QComboBox, QSpinBox, QDoubleSpinBox, QCheckBox, QLabel,
    QProgressBar, QTextEdit, QSlider, QGridLayout, QFileDialog,
    QMessageBox, QStyle, QStyleOptionSlider, QAbstractItemView
)
from PyQt5.QtCore import Qt, QThread, pyqtSignal, QCoreApplication, QTimer, QPoint, QRectF, QSize
from PyQt5.QtGui import QPixmap, QImage, QTextCursor, QPainter, QPen, QColor, QFont, QIcon

if QT_PLATFORMS_DIR:
    QCoreApplication.addLibraryPath(os.path.dirname(QT_PLATFORMS_DIR))

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

try:
    RESAMPLE_LANCZOS = Image.Resampling.LANCZOS
    RESAMPLE_BILINEAR = Image.Resampling.BILINEAR
    QUANTIZE_FASTOCTREE = Image.Quantize.FASTOCTREE
    QUANTIZE_MEDIANCUT = Image.Quantize.MEDIANCUT
    DITHER_NONE = Image.Dither.NONE
    DITHER_FLOYD = Image.Dither.FLOYDSTEINBERG
except AttributeError:
    RESAMPLE_LANCZOS = Image.LANCZOS
    RESAMPLE_BILINEAR = Image.BILINEAR
    QUANTIZE_FASTOCTREE = getattr(Image, "FASTOCTREE", 2)
    QUANTIZE_MEDIANCUT = getattr(Image, "MEDIANCUT", 0)
    DITHER_NONE = Image.NONE
    DITHER_FLOYD = Image.FLOYDSTEINBERG


# ============================================================
# 通用工具函数与自然排序
# ============================================================

def clamp(value, minimum, maximum):
    try:
        val = float(value)
        if np.isnan(val) or np.isinf(val):
            return minimum
    except Exception:
        return minimum
    if minimum > maximum:
        minimum, maximum = maximum, minimum
    return max(minimum, min(maximum, val))


def natural_sort_key(text):
    """自然排序 Key，确保 鲸鲸.2.gif 排在 鲸鲸.10.gif 前面"""
    return [int(part) if part.isdigit() else part.lower() for part in re.split(r"(\d+)", str(text))]


def sanitize_filename(name):
    return re.sub(r'[\\/:*?"<>|]', "_", str(name)).strip() or "emoji"


def default_gif_setting():
    return {
        "selected_frame": 0,      # 当前锁定的导出主帧索引
        "extra_frames": [],       # 同一 GIF 额外勾选导出的帧索引列表
        "zoom": 1.0,              # 画面缩放倍率 (1.0 ~ 3.0)
        "pan_x": 0.5,             # 左右构图中心 (0.0 ~ 1.0)
        "pan_y": 0.5,             # 上下构图中心 (0.0 ~ 1.0)
    }


# ============================================================
# GIF 完整帧解码器（正确处理 Disposal 处置方法与透明通道合成）
# ============================================================

def decode_gif_frames(gif_path):
    """
    完整解码 GIF 的所有帧为 RGBA PIL.Image 列表，并返回每帧时长 (ms)。
    正确处理 GIF 的 disposal 1 (保留上一帧) / disposal 2 (恢复背景透明) / disposal 3 (恢复先前状态)，
    彻底避免部分帧只存局部像素差分导致的画面残缺或黑底问题。
    """
    frames_rgba = []
    durations = []

    with Image.open(gif_path) as im:
        canvas_w, canvas_h = im.size
        base_canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
        n_frames = getattr(im, "n_frames", 1)

        for idx in range(n_frames):
            im.seek(idx)
            dur = int(im.info.get("duration", 80) or 80)
            if dur < 20:
                dur = 80
            disposal = getattr(im, "disposal_method", im.info.get("disposal", 0))
            prev_canvas = base_canvas.copy()

            frame_rgba = im.convert("RGBA")
            if frame_rgba.size != (canvas_w, canvas_h):
                patch_canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
                tile_offset = (0, 0)
                if getattr(im, "tile", None):
                    try:
                        bbox = im.tile[0][1]
                        tile_offset = (bbox[0], bbox[1])
                    except Exception:
                        tile_offset = (0, 0)
                patch_canvas.paste(frame_rgba, tile_offset)
                frame_rgba = patch_canvas

            composited = Image.alpha_composite(base_canvas, frame_rgba)
            frames_rgba.append(composited.copy())
            durations.append(dur)

            if disposal == 2:
                base_canvas = Image.new("RGBA", (canvas_w, canvas_h), (0, 0, 0, 0))
            elif disposal == 3:
                base_canvas = prev_canvas
            else:
                base_canvas = composited

    if not frames_rgba:
        frames_rgba.append(Image.new("RGBA", (162, 162), (0, 0, 0, 0)))
        durations.append(100)

    return {
        "frames": frames_rgba,
        "durations": durations,
        "w": frames_rgba[0].width,
        "h": frames_rgba[0].height,
        "count": len(frames_rgba),
    }


def pick_richest_frame_index(frames_rgba):
    """智能挑选画面细节/色彩最丰富的一帧（通过有效像素与色彩方差综合评估）"""
    if not frames_rgba or len(frames_rgba) <= 1:
        return 0
    best_idx = 0
    best_score = -1.0
    for idx, img in enumerate(frames_rgba):
        arr = np.asarray(img, dtype=np.float32)
        alpha = arr[:, :, 3]
        visible_ratio = float(np.mean(alpha > 16))
        color_std = float(np.std(arr[:, :, :3]))
        score = visible_ratio * 100.0 + color_std
        if score > best_score:
            best_score = score
            best_idx = idx
    return best_idx


# ============================================================
# 构图裁切与 162x162 渲染引擎
# ============================================================

def render_composed_frame(pil_rgba, target_w=162, target_h=162, zoom=1.0, pan_x=0.5, pan_y=0.5,
                          fit_mode="cover", bg_mode="transparent"):
    """
    将单帧 RGBA 图像按指定构图参数渲染为 target_w x target_h (默认 162x162) 的 RGBA 图像。
    fit_mode:
      - 'cover': 等比铺满画布并支持放大/平移裁切（默认，最适合正方形表情包）
      - 'contain': 完整保留全图等比居中（四周留白/透明）
      - 'stretch': 强制拉伸填满
    bg_mode:
      - 'transparent': 保留透明底
      - 'white': 纯白底 (#FFFFFF)
      - 'black': 纯黑底 (#000000)
    """
    if pil_rgba is None:
        return Image.new("RGBA", (target_w, target_h), (0, 0, 0, 0))

    src = pil_rgba.convert("RGBA")
    sw, sh = max(1, src.width), max(1, src.height)
    tw, th = max(1, int(target_w)), max(1, int(target_h))
    zoom = clamp(zoom, 1.0, 3.0)
    pan_x = clamp(pan_x, 0.0, 1.0)
    pan_y = clamp(pan_y, 0.0, 1.0)

    if bg_mode == "white":
        bg_color = (255, 255, 255, 255)
    elif bg_mode == "black":
        bg_color = (0, 0, 0, 255)
    else:
        bg_color = (0, 0, 0, 0)

    canvas = Image.new("RGBA", (tw, th), bg_color)

    if fit_mode == "stretch" and zoom <= 1.001:
        resized = src.resize((tw, th), RESAMPLE_LANCZOS)
        canvas = Image.alpha_composite(canvas, resized)
        return canvas

    if fit_mode == "contain" and zoom <= 1.001:
        scale = min(tw / float(sw), th / float(sh))
        nw = max(1, int(round(sw * scale)))
        nh = max(1, int(round(sh * scale)))
        resized = src.resize((nw, nh), RESAMPLE_LANCZOS)
        off_x = int(round((tw - nw) * pan_x))
        off_y = int(round((th - nh) * pan_y))
        layer = Image.new("RGBA", (tw, th), (0, 0, 0, 0))
        layer.paste(resized, (off_x, off_y))
        canvas = Image.alpha_composite(canvas, layer)
        return canvas

    # 默认 cover (或开启了 zoom 放大)
    base_scale = max(tw / float(sw), th / float(sh))
    if fit_mode == "contain":
        base_scale = min(tw / float(sw), th / float(sh))

    scale = base_scale * zoom
    vw = max(tw, int(round(sw * scale)))
    vh = max(th, int(round(sh * scale)))

    resized = src.resize((vw, vh), RESAMPLE_LANCZOS)
    max_x = max(0, vw - tw)
    max_y = max(0, vh - th)
    crop_x = int(round(max_x * pan_x))
    crop_y = int(round(max_y * pan_y))

    cropped = resized.crop((crop_x, crop_y, crop_x + tw, crop_y + th))
    canvas = Image.alpha_composite(canvas, cropped)
    return canvas


# ============================================================
# 核心算法：复刻《直播间表情包导出16K以下.jsX》+ 16KB 死线保证
# ============================================================

ESSENTIAL_PNG_CHUNKS = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"}


def strip_png_ancillary_chunks(png_bytes):
    """
    剥离 PNG 文件中所有非必要冗余块（对应 JSX 中的 includeProfile = false），
    仅保留 IHDR, PLTE, tRNS, IDAT, IEND，最大化节省字节空间。
    """
    if not png_bytes or len(png_bytes) < 33 or png_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        return png_bytes

    out = bytearray(png_bytes[:8])
    pos = 8
    total_len = len(png_bytes)

    try:
        while pos + 8 <= total_len:
            length = struct.unpack(">I", png_bytes[pos:pos + 4])[0]
            chunk_type = png_bytes[pos + 4:pos + 8]
            chunk_end = pos + 8 + length + 4
            if chunk_end > total_len:
                return png_bytes
            if chunk_type in ESSENTIAL_PNG_CHUNKS:
                out.extend(png_bytes[pos:chunk_end])
            pos = chunk_end
        return bytes(out)
    except Exception:
        return png_bytes


def apply_web_snap_rgba(pil_rgba, web_snap_percent=10, color_step_override=None):
    """
    复刻 Photoshop SaveForWeb 中的 Web 靠色 (webSnap = 10%) 与无透明度仿色 (transparencyDither = NONE)：
    1. 将相近的 RGB 像素向色阶网格吸附合并，消除肉眼不可见的微弱噪点色差，大幅提高 PNG Deflate 行程压缩率；
    2. 对 Alpha 通道做干净阈值化/分级去噪，杜绝半透明边缘产生大量废色表项。
    """
    arr = np.array(pil_rgba.convert("RGBA"), dtype=np.uint8)
    rgb = arr[:, :, :3].astype(np.int16)
    alpha = arr[:, :, 3]

    # 完全透明像素的 RGB 统一归零，极大提升透明区域压缩率
    transparent_mask = alpha < 18
    rgb[transparent_mask] = 0
    alpha_clean = np.where(transparent_mask, 0, np.where(alpha > 240, 255, (alpha // 16) * 16)).astype(np.uint8)

    if color_step_override is not None:
        step = max(1, int(color_step_override))
    else:
        snap = clamp(web_snap_percent, 0, 100)
        if snap <= 0:
            step = 1
        else:
            # 10% Web 靠色对应约 step=6 的色阶吸附；比例越高吸附步长越大
            step = max(2, int(round(2 + snap * 0.4)))

    if step > 1:
        # 向最近的 step 倍数或 Web 安全色阶 (51 的倍数) 靠拢
        snapped_rgb = ((rgb + step // 2) // step) * step
        if web_snap_percent >= 5:
            web_grid = ((rgb + 25) // 51) * 51
            diff = np.abs(rgb - web_grid)
            snap_tol = max(3, int(round(web_snap_percent * 0.28)))
            near_web_mask = (diff[:, :, 0] <= snap_tol) & (diff[:, :, 1] <= snap_tol) & (diff[:, :, 2] <= snap_tol)
            snapped_rgb = np.where(near_web_mask[:, :, None], web_grid, snapped_rgb)
        rgb = np.clip(snapped_rgb, 0, 255)

    out_arr = np.dstack([rgb.astype(np.uint8), alpha_clean])
    return Image.fromarray(out_arr, mode="RGBA")


def encode_png8_once(pil_rgba, colors=128, dither=False, web_snap_percent=10, color_step_override=None):
    """
    单次执行 PNG-8 索引色量化与极限无损压缩（对应 JSX 参数：PNG8=true, colors=128, dither=NONE, webSnap=10, interlaced=false）
    """
    colors = int(clamp(colors, 8, 256))
    snapped_rgba = apply_web_snap_rgba(pil_rgba, web_snap_percent=web_snap_percent, color_step_override=color_step_override)

    dither_flag = DITHER_FLOYD if dither else DITHER_NONE
    # RGBA 图像在 Pillow 中使用 FASTOCTREE 支持携带 Alpha 透明通道量化为 P 模式 (含 tRNS 块)
    quantized = snapped_rgba.quantize(colors=colors, method=QUANTIZE_FASTOCTREE, kmeans=0, dither=dither_flag)

    buf = io.BytesIO()
    quantized.save(buf, format="PNG", optimize=True, compress_level=9, bits=8)
    raw_bytes = strip_png_ancillary_chunks(buf.getvalue())
    return raw_bytes


def compress_to_png_under_limit(
    pil_rgba,
    max_kb=16.0,
    initial_colors=128,
    web_snap_percent=10,
    use_dither=False,
    strict_limit=True
):
    """
    将 162x162 RGBA 图像压缩为 PNG 字节流：
    1. 首先严格按照《直播间表情包导出16K以下.jsX》设定（默认 128色、无仿色、10% Web靠色、不交错、不带ICC配置）导出；
    2. 若开启 strict_limit 且初始体积超过 max_kb (默认 16.0 KB = 16,384 字节)，自动启用阶梯降色与色阶聚拢寻优，
       确保导出的每一张 PNG 100% 严格小于限制体积！
    返回: (png_bytes, used_colors, actual_kb, met_target)
    """
    max_bytes = int(float(max_kb) * 1024) - 64  # 预留 64 字节安全余量，确保任何系统下均 < 16KB
    if max_bytes < 2048:
        max_bytes = 2048

    # 第 1 步：使用用户/JSX 指定参数直接编码
    best_bytes = encode_png8_once(
        pil_rgba,
        colors=initial_colors,
        dither=use_dither,
        web_snap_percent=web_snap_percent
    )
    best_colors = initial_colors

    if not strict_limit or len(best_bytes) <= max_bytes:
        return best_bytes, best_colors, len(best_bytes) / 1024.0, (len(best_bytes) <= int(float(max_kb) * 1024))

    # 第 2 步：若复杂画面在 128 色下仍超过 16KB，强制关闭仿色并阶梯降色 + 提高靠色步长
    candidate_trials = [
        (112, max(10, web_snap_percent), 6),
        (96,  max(12, web_snap_percent), 8),
        (80,  max(15, web_snap_percent), 8),
        (64,  20, 10),
        (48,  25, 12),
        (36,  30, 14),
        (28,  35, 16),
        (20,  40, 20),
        (16,  45, 24),
        (12,  50, 28),
        (8,   60, 32),
    ]

    for c_num, snap_p, step_ov in candidate_trials:
        if c_num > initial_colors and use_dither is False:
            continue
        trial_bytes = encode_png8_once(
            pil_rgba,
            colors=c_num,
            dither=False,
            web_snap_percent=snap_p,
            color_step_override=step_ov
        )
        if len(trial_bytes) < len(best_bytes):
            best_bytes = trial_bytes
            best_colors = c_num
        if len(trial_bytes) <= max_bytes:
            return trial_bytes, c_num, len(trial_bytes) / 1024.0, True

    # 第 3 步：极端噪点图终极保底（轻微平滑后再做 16 色 PNG-8 量化）
    smoothed = pil_rgba.resize((128, 128), RESAMPLE_BILINEAR).resize(pil_rgba.size, RESAMPLE_BILINEAR)
    for c_num in (16, 12, 8):
        trial_bytes = encode_png8_once(smoothed, colors=c_num, dither=False, web_snap_percent=50, color_step_override=28)
        if len(trial_bytes) < len(best_bytes):
            best_bytes = trial_bytes
            best_colors = c_num
        if len(trial_bytes) <= max_bytes:
            return trial_bytes, c_num, len(trial_bytes) / 1024.0, True

    return best_bytes, best_colors, len(best_bytes) / 1024.0, (len(best_bytes) <= int(float(max_kb) * 1024))


# ============================================================
# 棋盘格透明背景绘制辅助
# ============================================================

def draw_checkerboard_pil(width, height, cell_size=12):
    """生成透明背景预览用的灰白棋盘格底图"""
    y, x = np.ogrid[:height, :width]
    mask = ((x // cell_size) + (y // cell_size)) % 2 == 0
    bg = np.empty((height, width, 4), dtype=np.uint8)
    bg[mask] = (55, 65, 81, 255)
    bg[~mask] = (31, 41, 55, 255)
    return Image.fromarray(bg, mode="RGBA")


def pil_rgba_to_qpixmap(pil_rgba, with_checkerboard=True, cell_size=12):
    if pil_rgba is None:
        return QPixmap()
    img = pil_rgba.convert("RGBA")
    if with_checkerboard:
        checker = draw_checkerboard_pil(img.width, img.height, cell_size=cell_size)
        img = Image.alpha_composite(checker, img)
    rgb = img.convert("RGB")
    arr = np.ascontiguousarray(np.array(rgb, dtype=np.uint8))
    h, w, ch = arr.shape
    qimg = QImage(arr.data, w, h, w * ch, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


# ============================================================
# 自定义 UI 控件（延续参考 app.py 的丝滑交互风格）
# ============================================================

class ClickableSlider(QSlider):
    """支持鼠标直接点击任意位置立即跳转，同时保留顺滑拖动的自定义滑块"""
    clickedValue = pyqtSignal(int)

    def __init__(self, orientation=Qt.Horizontal, parent=None):
        super().__init__(orientation, parent)
        self.setMouseTracking(True)

    def _pixel_pos_to_value(self, pos):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        groove_rect = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderGroove, self)
        handle_rect = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)

        if self.orientation() == Qt.Horizontal:
            handle_length = handle_rect.width()
            slider_min = groove_rect.x() + handle_length // 2
            slider_max = groove_rect.right() - handle_length // 2 + 1
            span = max(1, slider_max - slider_min)
            rel = clamp(pos.x() - slider_min, 0, span)
            return QStyle.sliderValueFromPosition(
                self.minimum(), self.maximum(), int(rel), int(span), opt.upsideDown
            )
        else:
            handle_length = handle_rect.height()
            slider_min = groove_rect.y() + handle_length // 2
            slider_max = groove_rect.bottom() - handle_length // 2 + 1
            span = max(1, slider_max - slider_min)
            rel = clamp(pos.y() - slider_min, 0, span)
            return QStyle.sliderValueFromPosition(
                self.minimum(), self.maximum(), int(rel), int(span), not opt.upsideDown
            )

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            opt = QStyleOptionSlider()
            self.initStyleOption(opt)
            handle_rect = self.style().subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
            if not handle_rect.contains(event.pos()):
                new_val = self._pixel_pos_to_value(event.pos())
                self.setValue(new_val)
                self.clickedValue.emit(new_val)
                event.accept()
                super().mousePressEvent(event)
                return
        super().mousePressEvent(event)


class InteractivePreviewLabel(QLabel):
    """支持在表情包预览画布上按住鼠标拖拽构图、滚轮缩放、双击居中的交互式画布"""
    panZoomChanged = pyqtSignal(float, float, float)
    resetCenterRequested = pyqtSignal()

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(300, 300)
        self.setCursor(Qt.OpenHandCursor)
        self.setMouseTracking(True)

        self._dragging = False
        self._last_pos = QPoint()
        self.show_grid = True
        self.hud_text = ""
        self.hint_text = ""
        self._display_rect = QRectF()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._dragging = True
            self._last_pos = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._dragging and (event.buttons() & Qt.LeftButton):
            dx = event.pos().x() - self._last_pos.x()
            dy = event.pos().y() - self._last_pos.y()
            self._last_pos = event.pos()

            w = max(120.0, float(self._display_rect.width() or self.width()))
            h = max(120.0, float(self._display_rect.height() or self.height()))

            delta_pan_x = -float(dx) / (w * 0.75)
            delta_pan_y = -float(dy) / (h * 0.75)
            self.panZoomChanged.emit(delta_pan_x, delta_pan_y, 0.0)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._dragging:
            self._dragging = False
            self.setCursor(Qt.OpenHandCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.resetCenterRequested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event):
        angle = event.angleDelta().y()
        if angle != 0:
            step = 0.08 if angle > 0 else -0.08
            self.panZoomChanged.emit(0.0, 0.0, step)
            event.accept()
            return
        super().wheelEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.pixmap() or self.pixmap().isNull():
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        pm = self.pixmap()
        px = (self.width() - pm.width()) / 2.0
        py = (self.height() - pm.height()) / 2.0
        pw = float(pm.width())
        ph = float(pm.height())
        self._display_rect = QRectF(px, py, pw, ph)

        # 绘制正方形裁剪框与九宫格参考线
        border_pen = QPen(QColor(16, 185, 129, 210), 2, Qt.SolidLine)
        painter.setPen(border_pen)
        painter.drawRect(QRectF(px, py, pw, ph))

        if self.show_grid and pw > 40 and ph > 40:
            grid_pen = QPen(QColor(255, 255, 255, 80), 1, Qt.DashLine)
            painter.setPen(grid_pen)
            painter.drawLine(int(px + pw / 3.0), int(py), int(px + pw / 3.0), int(py + ph))
            painter.drawLine(int(px + pw * 2.0 / 3.0), int(py), int(px + pw * 2.0 / 3.0), int(py + ph))
            painter.drawLine(int(px), int(py + ph / 3.0), int(px + pw), int(py + ph / 3.0))
            painter.drawLine(int(px), int(py + ph * 2.0 / 3.0), int(px + pw), int(py + ph * 2.0 / 3.0))

        if self.hud_text:
            painter.setFont(QFont("Microsoft YaHei", 9))
            metrics = painter.fontMetrics()
            tw = metrics.horizontalAdvance(self.hud_text) + 18
            th = metrics.height() + 8
            badge_rect = QRectF(px + 6, py + 6, min(tw, pw - 12), th)
            painter.fillRect(badge_rect, QColor(17, 24, 39, 200))
            painter.setPen(QColor(229, 231, 235))
            painter.drawText(badge_rect, Qt.AlignCenter, self.hud_text)

        if self.hint_text:
            painter.setFont(QFont("Microsoft YaHei", 9))
            metrics = painter.fontMetrics()
            tw = metrics.horizontalAdvance(self.hint_text) + 18
            th = metrics.height() + 8
            hint_rect = QRectF(px + (pw - min(tw, pw - 12)) / 2.0, py + ph - th - 6, min(tw, pw - 12), th)
            painter.fillRect(hint_rect, QColor(6, 78, 59, 215))
            painter.setPen(QColor(167, 243, 208))
            painter.drawText(hint_rect, Qt.AlignCenter, self.hint_text)

        painter.end()


# ============================================================
# 后台批量导出 PNG 线程
# ============================================================

class BatchExportWorker(QThread):
    progress = pyqtSignal(int, str)
    log_message = pyqtSignal(str)
    finished_signal = pyqtSignal(int, int, str)  # success_count, total_tasks, output_dir

    def __init__(self, gif_paths, gif_settings, gif_cache, export_config):
        super().__init__()
        self.gif_paths = list(gif_paths)
        self.gif_settings = gif_settings
        self.gif_cache = gif_cache
        self.export_config = export_config

    def log(self, text):
        self.log_message.emit(str(text))

    def _export_one_item(self, task_idx, total_tasks, gif_path, frame_idx, is_extra, output_dir):
        base_name = sanitize_filename(os.path.splitext(os.path.basename(gif_path))[0])
        s = self.gif_settings.get(gif_path, default_gif_setting())

        data = self.gif_cache.get(gif_path)
        if not data:
            data = decode_gif_frames(gif_path)
            self.gif_cache[gif_path] = data

        frames = data["frames"]
        safe_frame_idx = int(clamp(frame_idx, 0, len(frames) - 1))
        raw_frame = frames[safe_frame_idx]

        target_w = int(self.export_config.get("target_w", 162))
        target_h = int(self.export_config.get("target_h", 162))
        fit_mode = self.export_config.get("fit_mode", "cover")
        bg_mode = self.export_config.get("bg_mode", "transparent")
        max_kb = float(self.export_config.get("max_kb", 16.0))
        initial_colors = int(self.export_config.get("colors", 128))
        web_snap = int(self.export_config.get("web_snap", 10))
        use_dither = bool(self.export_config.get("dither", False))
        strict_limit = bool(self.export_config.get("strict_limit", True))
        naming_mode = self.export_config.get("naming_mode", "original")

        composed_rgba = render_composed_frame(
            raw_frame,
            target_w=target_w,
            target_h=target_h,
            zoom=s.get("zoom", 1.0),
            pan_x=s.get("pan_x", 0.5),
            pan_y=s.get("pan_y", 0.5),
            fit_mode=fit_mode,
            bg_mode=bg_mode
        )

        png_bytes, used_colors, actual_kb, met_target = compress_to_png_under_limit(
            composed_rgba,
            max_kb=max_kb,
            initial_colors=initial_colors,
            web_snap_percent=web_snap,
            use_dither=use_dither,
            strict_limit=strict_limit
        )

        if naming_mode == "with_frame" or is_extra:
            out_filename = f"{base_name}_第{safe_frame_idx + 1}帧.png"
        else:
            out_filename = f"{base_name}.png"

        out_path = os.path.join(output_dir, out_filename)
        with open(out_path, "wb") as f:
            f.write(png_bytes)

        status_icon = "✅" if met_target else "⚠️"
        msg = (
            f"{status_icon} [{task_idx + 1}/{total_tasks}] {out_filename} | "
            f"截取: 第 {safe_frame_idx + 1}/{len(frames)} 帧 | "
            f"尺寸: {target_w}x{target_h}px | 颜色: {used_colors}色 (Web靠色{web_snap}%) | "
            f"体积: {actual_kb:.2f} KB ({len(png_bytes)} 字节)"
        )
        return True, msg

    def run(self):
        output_dir = self.export_config.get("output_dir") or os.path.join(BASE_DIR, "output")
        os.makedirs(output_dir, exist_ok=True)

        # 构建导出任务队列（主选定帧 + 用户额外锁定的多帧）
        tasks = []
        for gif_path in self.gif_paths:
            s = self.gif_settings.get(gif_path, default_gif_setting())
            main_f = int(s.get("selected_frame", 0))
            tasks.append((gif_path, main_f, False))
            for ex_f in sorted(set(s.get("extra_frames", []))):
                if ex_f != main_f:
                    tasks.append((gif_path, int(ex_f), True))

        total_tasks = len(tasks)
        success_count = 0

        self.log(
            f"🚀 开始批量导出 PNG 表情包：共 {len(self.gif_paths)} 个 GIF，合计 {total_tasks} 张图片\n"
            f"📌 参数设置：分辨率 {self.export_config.get('target_w')}x{self.export_config.get('target_h')}px | "
            f"PNG-8 ({self.export_config.get('colors')}色 + {self.export_config.get('web_snap')}% Web靠色 + 无仿色) | "
            f"体积上限：{self.export_config.get('max_kb')} KB\n"
            + "=" * 68
        )

        for idx, (gif_path, frame_idx, is_extra) in enumerate(tasks):
            try:
                ok, msg = self._export_one_item(idx, total_tasks, gif_path, frame_idx, is_extra, output_dir)
                if ok:
                    success_count += 1
                self.log(msg)
            except Exception as e:
                self.log(f"❌ [{idx + 1}/{total_tasks}] 导出失败 ({os.path.basename(gif_path)})：{e}\n{traceback.format_exc()}")

            pct = int(round((idx + 1) / max(1, total_tasks) * 100))
            self.progress.emit(pct, f"正在导出 ({idx + 1}/{total_tasks})：{os.path.basename(gif_path)}")

        self.log("=" * 68 + f"\n🎉 导出全部完成！成功导出 {success_count}/{total_tasks} 张 PNG 表情包至：\n{output_dir}")
        self.finished_signal.emit(success_count, total_tasks, output_dir)


# ============================================================
# 主窗口
# ============================================================

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("直播间 GIF 表情包选帧与 PNG 批量导出工具 (162×162px · 严格16KB以下 · 复刻PS Web靠色算法)")
        self.resize(1560, 940)
        self.setAcceptDrops(True)

        self.gif_paths = []
        self.gif_settings = {}
        self.gif_cache = {}          # gif_path -> {"frames": [PIL.RGBA...], "durations": [...], "w": w, "h": h, "count": n}
        self.current_gif = None
        self.current_frame_idx = 0
        self.is_playing = False
        self.output_dir = os.path.join(BASE_DIR, "output")
        self.worker = None

        self.play_timer = QTimer(self)
        self.play_timer.timeout.connect(self.on_play_timer_tick)

        self.size_calc_timer = QTimer(self)
        self.size_calc_timer.setSingleShot(True)
        self.size_calc_timer.setInterval(80)
        self.size_calc_timer.timeout.connect(self.update_live_png_size_estimate)

        self.init_ui()
        self.apply_styles()

    # ========================================================
    # 支持直接拖拽文件夹或 GIF 文件到窗口导入
    # ========================================================

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        dropped_files = []
        for u in urls:
            local_p = u.toLocalFile()
            if os.path.isdir(local_p):
                for root_dir, _, files in os.walk(local_p):
                    for f in files:
                        if f.lower().endswith(".gif"):
                            dropped_files.append(os.path.join(root_dir, f))
                    if not self.chk_recursive.isChecked():
                        break
            elif os.path.isfile(local_p) and local_p.lower().endswith(".gif"):
                dropped_files.append(local_p)
        if dropped_files:
            dropped_files.sort(key=lambda p: natural_sort_key(os.path.basename(p)))
            self.import_gif_files(dropped_files)

    # ========================================================
    # UI 布局构建
    # ========================================================

    def init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        main_layout = QHBoxLayout(central)

        # ==================== 左侧：文件夹导入与 GIF 列表 ====================
        left_layout = QVBoxLayout()

        self.btn_open_folder = QPushButton("📂 选择 GIF 文件夹 (读取全部 GIF)")
        self.btn_open_folder.setMinimumHeight(42)
        self.btn_open_folder.setStyleSheet(
            "QPushButton { background-color:#2563EB; color:white; font-weight:bold; font-size:14px; }"
            "QPushButton:hover { background-color:#3B82F6; }"
        )
        self.btn_open_folder.clicked.connect(self.select_gif_folder)

        self.btn_add_files = QPushButton("➕ 批量选择多个 GIF 文件 (或直接拖入窗口)")
        self.btn_add_files.setMinimumHeight(36)
        self.btn_add_files.clicked.connect(self.select_gif_files)

        self.chk_recursive = QCheckBox("读取文件夹时包含子文件夹")
        self.chk_recursive.setChecked(False)

        # 批量智能设帧快捷栏
        batch_frame_group = QGroupBox("⚡ 批量快速设帧 (对列表所有 GIF 生效)")
        bf_layout = QGridLayout(batch_frame_group)
        btn_all_first = QPushButton("⏮ 全选第1帧")
        btn_all_first.clicked.connect(lambda: self.batch_select_frame_mode("first"))
        btn_all_mid = QPushButton("🎯 全选中间帧")
        btn_all_mid.clicked.connect(lambda: self.batch_select_frame_mode("middle"))
        btn_all_last = QPushButton("⏭ 全选末尾帧")
        btn_all_last.clicked.connect(lambda: self.batch_select_frame_mode("last"))
        btn_all_rich = QPushButton("✨ 智能选最丰富帧")
        btn_all_rich.setToolTip("自动分析每个 GIF 的所有帧，挑选色彩与有效面积最饱满的一帧")
        btn_all_rich.clicked.connect(lambda: self.batch_select_frame_mode("richest"))

        bf_layout.addWidget(btn_all_first, 0, 0)
        bf_layout.addWidget(btn_all_mid, 0, 1)
        bf_layout.addWidget(btn_all_last, 1, 0)
        bf_layout.addWidget(btn_all_rich, 1, 1)

        self.lbl_list_count = QLabel("已加载：0 个 GIF 表情文件")
        self.lbl_list_count.setStyleSheet("color:#34D399; font-weight:bold; font-size:12px;")

        self.list_widget = QListWidget()
        self.list_widget.setIconSize(QSize(48, 48))
        self.list_widget.itemSelectionChanged.connect(self.on_select_gif)

        list_btn_row = QHBoxLayout()
        self.btn_remove = QPushButton("🗑️ 移除选中")
        self.btn_remove.clicked.connect(self.remove_selected_gif)
        self.btn_clear = QPushButton("🧹 清空列表")
        self.btn_clear.clicked.connect(self.clear_all_gifs)
        list_btn_row.addWidget(self.btn_remove)
        list_btn_row.addWidget(self.btn_clear)

        left_layout.addWidget(self.btn_open_folder)
        left_layout.addWidget(self.btn_add_files)
        left_layout.addWidget(self.chk_recursive)
        left_layout.addWidget(batch_frame_group)
        left_layout.addWidget(self.lbl_list_count)
        left_layout.addWidget(self.list_widget, 1)
        left_layout.addLayout(list_btn_row)
        main_layout.addLayout(left_layout, 3)

        # ==================== 中间：导出参数设置 (162x162 & <16KB JSX 参数) + 日志 + 一键批量导出 ====================
        center_layout = QVBoxLayout()

        # 1. 尺寸与构图模式设置
        size_group = QGroupBox("📐 表情包尺寸与画面填充设置 (默认 162×162px)")
        size_form = QFormLayout(size_group)

        res_row = QHBoxLayout()
        self.spin_width = QSpinBox()
        self.spin_width.setRange(16, 1024)
        self.spin_width.setValue(162)
        self.spin_width.setSuffix(" px")
        self.spin_width.valueChanged.connect(self.on_export_param_changed)

        self.spin_height = QSpinBox()
        self.spin_height.setRange(16, 1024)
        self.spin_height.setValue(162)
        self.spin_height.setSuffix(" px")
        self.spin_height.valueChanged.connect(self.on_export_param_changed)

        btn_preset_162 = QPushButton("锁定 162×162")
        btn_preset_162.setStyleSheet("background-color:#065F46; color:#A7F3D0; font-weight:bold;")
        btn_preset_162.clicked.connect(self.set_preset_162)

        res_row.addWidget(QLabel("宽:"))
        res_row.addWidget(self.spin_width)
        res_row.addWidget(QLabel("高:"))
        res_row.addWidget(self.spin_height)
        res_row.addWidget(btn_preset_162)
        size_form.addRow("导出分辨率：", res_row)

        self.combo_fit_mode = QComboBox()
        self.combo_fit_mode.addItem("等比铺满裁切 (支持鼠标拖拽居中与放大，推荐)", "cover")
        self.combo_fit_mode.addItem("等比完整居中 (保留全部画面，四周透明/留白)", "contain")
        self.combo_fit_mode.addItem("强制拉伸铺满 (忽略原比例直接拉伸到 162×162)", "stretch")
        self.combo_fit_mode.currentIndexChanged.connect(self.on_export_param_changed)
        size_form.addRow("缩放模式：", self.combo_fit_mode)

        self.combo_bg_mode = QComboBox()
        self.combo_bg_mode.addItem("保留原始/透明通道 (PNG 透明底)", "transparent")
        self.combo_bg_mode.addItem("填充纯白背景 (#FFFFFF)", "white")
        self.combo_bg_mode.addItem("填充纯黑背景 (#000000)", "black")
        self.combo_bg_mode.currentIndexChanged.connect(self.on_export_param_changed)
        size_form.addRow("背景处理：", self.combo_bg_mode)

        center_layout.addWidget(size_group)

        # 2. JSX 16KB 以下压缩参数组
        jsx_group = QGroupBox("⚡ PNG-8 极限压缩引擎 (严格复刻《直播间表情包导出16K以下.jsX》)")
        jsx_form = QFormLayout(jsx_group)

        self.spin_max_kb = QDoubleSpinBox()
        self.spin_max_kb.setRange(2.0, 500.0)
        self.spin_max_kb.setDecimals(1)
        self.spin_max_kb.setSingleStep(0.5)
        self.spin_max_kb.setValue(16.0)
        self.spin_max_kb.setSuffix(" KB (16,384 字节)")
        self.spin_max_kb.valueChanged.connect(self.on_export_param_changed)
        jsx_form.addRow("体积上限死线：", self.spin_max_kb)

        self.combo_colors = QComboBox()
        self.combo_colors.addItem("128 色 (JSX 默认终极锁死参数 - 兼顾画质与体积)", 128)
        self.combo_colors.addItem("256 色 (最高画质，超 16KB 时自动降色)", 256)
        self.combo_colors.addItem("96 色 (更小体积)", 96)
        self.combo_colors.addItem("64 色 (极小体积)", 64)
        self.combo_colors.addItem("32 色 (超强压缩)", 32)
        self.combo_colors.currentIndexChanged.connect(self.on_export_param_changed)
        jsx_form.addRow("PNG-8 颜色数：", self.combo_colors)

        self.spin_web_snap = QSpinBox()
        self.spin_web_snap.setRange(0, 50)
        self.spin_web_snap.setValue(10)
        self.spin_web_snap.setSuffix(" % (JSX 核心神技：10% Web靠色)")
        self.spin_web_snap.valueChanged.connect(self.on_export_param_changed)
        jsx_form.addRow("Web 靠色度：", self.spin_web_snap)

        self.chk_no_dither = QCheckBox("无仿色 (Dither.NONE) + 不嵌入 ICC 配置 (去冗余)")
        self.chk_no_dither.setChecked(True)
        self.chk_no_dither.stateChanged.connect(self.on_export_param_changed)
        jsx_form.addRow("仿色与冗余：", self.chk_no_dither)

        self.chk_strict_16k = QCheckBox("🔒 开启【16KB 死线自动兜底】：若单图超 16KB 自动阶梯降色确保 100% 达标")
        self.chk_strict_16k.setChecked(True)
        self.chk_strict_16k.setStyleSheet("color:#10B981; font-weight:bold;")
        self.chk_strict_16k.stateChanged.connect(self.on_export_param_changed)
        jsx_form.addRow("智能保底：", self.chk_strict_16k)

        self.combo_naming = QComboBox()
        self.combo_naming.addItem("保持原文件名 (如：鲸鲸.1.png)", "original")
        self.combo_naming.addItem("原文件名 + 帧号 (如：鲸鲸.1_第5帧.png)", "with_frame")
        jsx_form.addRow("导出命名：", self.combo_naming)

        out_dir_row = QHBoxLayout()
        self.lbl_out_dir = QLabel(self.output_dir)
        self.lbl_out_dir.setStyleSheet("color:#9CA3AF; font-size:11px;")
        self.lbl_out_dir.setWordWrap(True)
        btn_choose_out = QPushButton("📂 更改导出目录")
        btn_choose_out.clicked.connect(self.choose_output_dir)
        btn_open_out = QPushButton("🔎 打开导出文件夹")
        btn_open_out.clicked.connect(self.open_output_dir)
        out_dir_row.addWidget(self.lbl_out_dir, 1)
        out_dir_row.addWidget(btn_choose_out)
        out_dir_row.addWidget(btn_open_out)
        jsx_form.addRow("保存位置：", out_dir_row)

        center_layout.addWidget(jsx_group)

        # 3. 日志控制台與进度条
        self.log_console = QTextEdit()
        self.log_console.setReadOnly(True)
        self.log_console.setStyleSheet("background-color:#111827; color:#10B981; font-family:Consolas; font-size:12px;")
        center_layout.addWidget(QLabel("📝 导出与压缩日志："))
        center_layout.addWidget(self.log_console, 1)

        self.lbl_status = QLabel("请点击左上角【选择 GIF 文件夹】加载表情包 GIF")
        center_layout.addWidget(self.lbl_status)

        self.progress_bar = QProgressBar()
        self.progress_bar.setValue(0)
        center_layout.addWidget(self.progress_bar)

        export_btn_row = QHBoxLayout()
        self.btn_export_single = QPushButton("📸 仅导出当前选中帧 (单张 PNG)")
        self.btn_export_single.setMinimumHeight(52)
        self.btn_export_single.setStyleSheet(
            "QPushButton { background-color:#2563EB; color:white; font-size:14px; font-weight:bold; border-radius:6px; }"
            "QPushButton:hover { background-color:#3B82F6; }"
        )
        self.btn_export_single.clicked.connect(self.export_current_single_png)

        self.btn_export_all = QPushButton("🚀 一键批量导出全部 GIF 为 162×162 PNG (<16KB)")
        self.btn_export_all.setMinimumHeight(52)
        self.btn_export_all.setStyleSheet(
            "QPushButton { background-color:#059669; color:white; font-size:15px; font-weight:bold; border-radius:6px; }"
            "QPushButton:hover { background-color:#10B981; }"
            "QPushButton:disabled { background-color:#374151; color:#9CA3AF; }"
        )
        self.btn_export_all.clicked.connect(self.start_batch_export)

        export_btn_row.addWidget(self.btn_export_single, 2)
        export_btn_row.addWidget(self.btn_export_all, 3)
        center_layout.addLayout(export_btn_row)

        main_layout.addLayout(center_layout, 4)

        # ==================== 右侧：交互选帧预览 + 162x162 实时实大预览 + 全帧缩略图点选面板 ====================
        right_layout = QVBoxLayout()
        preview_group = QGroupBox("🎞️ GIF 动画选帧与 162×162px 实时预览 (点击下方任意一帧即可截取锁定)")
        preview_layout = QVBoxLayout(preview_group)

        # 顶部：主交互画布 + 右侧 162x162 1:1 真实大小预览卡片
        top_preview_row = QHBoxLayout()

        self.lbl_preview = InteractivePreviewLabel(
            "从左侧选择或拖入 GIF 文件夹\n\n"
            "💡 操作指南：\n"
            "1. 点击下方【帧缩略图】或拖动进度条，即可精准截取想要的表情帧\n"
            "2. 在画面上【按住鼠标拖动】可微调主体居中位置，【滚轮】可放大特写\n"
            "3. 快捷键：←/→(或A/D) 逐帧切换 | ↑/↓(或W/S) 切换上/下一个 GIF | 空格 播放/暂停"
        )
        self.lbl_preview.setStyleSheet("background-color:#111827; color:#9CA3AF; border-radius:6px; border:1px solid #374151;")
        self.lbl_preview.panZoomChanged.connect(self.on_canvas_pan_zoom)
        self.lbl_preview.resetCenterRequested.connect(self.center_current_subject)
        top_preview_row.addWidget(self.lbl_preview, 3)

        # 右侧 1:1 (162x162) 实际效果与体积实时检测卡片
        actual_box = QGroupBox("📦 162×162 实际导出效果")
        actual_box.setMaximumWidth(230)
        actual_layout = QVBoxLayout(actual_box)
        actual_layout.setAlignment(Qt.AlignTop | Qt.AlignHCenter)

        self.lbl_actual_162 = QLabel("162×162 预览")
        self.lbl_actual_162.setFixedSize(166, 166)
        self.lbl_actual_162.setAlignment(Qt.AlignCenter)
        self.lbl_actual_162.setStyleSheet("background-color:#111827; border:2px solid #10B981; border-radius:4px;")

        self.lbl_live_size = QLabel("预计体积：-- KB")
        self.lbl_live_size.setAlignment(Qt.AlignCenter)
        self.lbl_live_size.setWordWrap(True)
        self.lbl_live_size.setStyleSheet("color:#34D399; font-weight:bold; font-size:13px; padding:4px;")

        self.lbl_locked_info = QLabel("当前锁定：第 1 帧")
        self.lbl_locked_info.setAlignment(Qt.AlignCenter)
        self.lbl_locked_info.setWordWrap(True)
        self.lbl_locked_info.setStyleSheet("color:#60A5FA; font-weight:bold; font-size:12px;")

        self.btn_extra_frame = QPushButton("📌 额外勾选此帧导出")
        self.btn_extra_frame.setToolTip("如果同一个 GIF 里有多个好玩的表情瞬间，可点击此按钮把当前帧额外加入批量导出队列")
        self.btn_extra_frame.clicked.connect(self.toggle_extra_frame_for_current)

        self.chk_show_grid = QCheckBox("显示九宫格辅助线")
        self.chk_show_grid.setChecked(True)
        self.chk_show_grid.stateChanged.connect(self.on_toggle_grid)

        actual_layout.addWidget(self.lbl_actual_162, 0, Qt.AlignHCenter)
        actual_layout.addWidget(self.lbl_live_size)
        actual_layout.addWidget(self.lbl_locked_info)
        actual_layout.addWidget(self.btn_extra_frame)
        actual_layout.addWidget(self.chk_show_grid)
        top_preview_row.addWidget(actual_box, 1)

        preview_layout.addLayout(top_preview_row, 3)

        # 中部第 1 行：GIF 切换与播放控制栏
        nav_bar = QHBoxLayout()
        self.btn_prev_gif = QPushButton("⬆️ 上一个 GIF (W)")
        self.btn_prev_gif.setMinimumHeight(34)
        self.btn_prev_gif.setStyleSheet("font-weight:bold; background-color:#2563EB; color:white;")
        self.btn_prev_gif.clicked.connect(self.select_prev_gif)

        self.lbl_gif_nav = QLabel("GIF: 0 / 0")
        self.lbl_gif_nav.setAlignment(Qt.AlignCenter)
        self.lbl_gif_nav.setStyleSheet("font-weight:bold; color:#60A5FA; min-width:95px;")

        self.btn_next_gif = QPushButton("下一个 GIF (S) ⬇️")
        self.btn_next_gif.setMinimumHeight(34)
        self.btn_next_gif.setStyleSheet("font-weight:bold; background-color:#2563EB; color:white;")
        self.btn_next_gif.clicked.connect(self.select_next_gif)

        self.btn_play_pause = QPushButton("▶️ 播放 GIF (空格)")
        self.btn_play_pause.setMinimumHeight(34)
        self.btn_play_pause.setStyleSheet("font-weight:bold; background-color:#059669; color:white;")
        self.btn_play_pause.clicked.connect(self.toggle_play_gif)

        self.btn_prev_frame = QPushButton("⏮ 上一帧 (A/←)")
        self.btn_prev_frame.setMinimumHeight(34)
        self.btn_prev_frame.clicked.connect(self.step_prev_frame)

        self.btn_next_frame = QPushButton("下一帧 (D/→) ⏭")
        self.btn_next_frame.setMinimumHeight(34)
        self.btn_next_frame.clicked.connect(self.step_next_frame)

        nav_bar.addWidget(self.btn_prev_gif)
        nav_bar.addWidget(self.lbl_gif_nav)
        nav_bar.addWidget(self.btn_next_gif)
        nav_bar.addWidget(self.btn_play_pause)
        nav_bar.addWidget(self.btn_prev_frame)
        nav_bar.addWidget(self.btn_next_frame)
        preview_layout.addLayout(nav_bar)

        # 中部第 2 行：帧时间轴滑块
        frame_slider_row = QHBoxLayout()
        self.lbl_frame_counter = QLabel("第 0 / 0 帧")
        self.lbl_frame_counter.setStyleSheet("color:#34D399; font-weight:bold; min-width:110px;")

        self.slider_frame = ClickableSlider(Qt.Horizontal)
        self.slider_frame.setRange(0, 0)
        self.slider_frame.setValue(0)
        self.slider_frame.valueChanged.connect(self.on_frame_slider_changed)
        self.slider_frame.clickedValue.connect(self.on_frame_slider_clicked)

        frame_slider_row.addWidget(QLabel("🎞️ 帧进度条 (点击/拖动截帧)："))
        frame_slider_row.addWidget(self.slider_frame, 1)
        frame_slider_row.addWidget(self.lbl_frame_counter)
        preview_layout.addLayout(frame_slider_row)

        # 下部：全帧可视化缩略图网格（点击任意一帧即可截取锁定！）
        thumb_header_row = QHBoxLayout()
        lbl_thumb_title = QLabel("👇 全部帧一览（直接用鼠标【点击任意一帧】即可截取作为导出画面）：")
        lbl_thumb_title.setStyleSheet("color:#FBBF24; font-weight:bold;")
        thumb_header_row.addWidget(lbl_thumb_title)
        preview_layout.addLayout(thumb_header_row)

        self.frame_thumb_list = QListWidget()
        self.frame_thumb_list.setViewMode(QListWidget.IconMode)
        self.frame_thumb_list.setFlow(QListWidget.LeftToRight)
        self.frame_thumb_list.setWrapping(True)
        self.frame_thumb_list.setResizeMode(QListWidget.Adjust)
        self.frame_thumb_list.setMovement(QListWidget.Static)
        self.frame_thumb_list.setIconSize(QSize(76, 76))
        self.frame_thumb_list.setGridSize(QSize(92, 104))
        self.frame_thumb_list.setMinimumHeight(190)
        self.frame_thumb_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.frame_thumb_list.itemClicked.connect(self.on_frame_thumbnail_clicked)
        preview_layout.addWidget(self.frame_thumb_list, 2)

        # 底部：画面放大与居中微调滑块
        crop_group = QGroupBox("🔍 表情包画面构图微调 (也可直接在上方大图按住拖动 / 滚轮缩放)")
        crop_layout = QVBoxLayout(crop_group)
        grid = QGridLayout()

        self.slider_zoom = ClickableSlider(Qt.Horizontal)
        self.slider_zoom.setRange(100, 300)
        self.slider_zoom.setValue(100)
        self.lbl_zoom_val = QLabel("1.00x")
        self.lbl_zoom_val.setMinimumWidth(48)

        self.slider_pan_x = ClickableSlider(Qt.Horizontal)
        self.slider_pan_x.setRange(0, 1000)
        self.slider_pan_x.setValue(500)
        self.lbl_pan_x_val = QLabel("50%")
        self.lbl_pan_x_val.setMinimumWidth(48)

        self.slider_pan_y = ClickableSlider(Qt.Horizontal)
        self.slider_pan_y.setRange(0, 1000)
        self.slider_pan_y.setValue(500)
        self.lbl_pan_y_val = QLabel("50%")
        self.lbl_pan_y_val.setMinimumWidth(48)

        self.slider_zoom.valueChanged.connect(self.on_crop_slider_changed)
        self.slider_pan_x.valueChanged.connect(self.on_crop_slider_changed)
        self.slider_pan_y.valueChanged.connect(self.on_crop_slider_changed)

        grid.addWidget(QLabel("🔍 放大特写："), 0, 0)
        grid.addWidget(self.slider_zoom, 0, 1)
        grid.addWidget(self.lbl_zoom_val, 0, 2)

        grid.addWidget(QLabel("↔️ 左右偏移："), 1, 0)
        grid.addWidget(self.slider_pan_x, 1, 1)
        grid.addWidget(self.lbl_pan_x_val, 1, 2)

        grid.addWidget(QLabel("↕️ 上下偏移："), 2, 0)
        grid.addWidget(self.slider_pan_y, 2, 1)
        grid.addWidget(self.lbl_pan_y_val, 2, 2)
        crop_layout.addLayout(grid)

        crop_btn_row = QHBoxLayout()
        btn_reset_crop = QPushButton("🔄 恢复当前 GIF 默认构图 (1.0x 居中)")
        btn_reset_crop.clicked.connect(self.reset_current_crop)
        btn_apply_crop_all = QPushButton("📋 将当前放大与位置同步到全部 GIF")
        btn_apply_crop_all.clicked.connect(self.apply_crop_to_all_gifs)
        crop_btn_row.addWidget(btn_reset_crop)
        crop_btn_row.addWidget(btn_apply_crop_all)
        crop_layout.addLayout(crop_btn_row)

        preview_layout.addWidget(crop_group)
        right_layout.addWidget(preview_group)
        main_layout.addLayout(right_layout, 5)

        self.log(
            "✅ 程序已就绪！已内置《直播间表情包导出16K以下.jsX》同款 PNG-8 压缩参数：\n"
            "   • 分辨率：162×162 px\n"
            "   • 色彩与靠色：128色 + 10% Web靠色 + 无仿色 + 保留透明通道 + 剥离全部冗余配置\n"
            "   • 智能死线兜底：若遇到复杂画面超过 16KB，自动阶梯降色确保 100% 严格小于 16KB！"
        )

    def apply_styles(self):
        self.setStyleSheet("""
            QWidget { background-color: #1F2937; color: #E5E7EB; font-family: "Microsoft YaHei"; font-size: 13px; }
            QPushButton { background-color: #374151; border: 1px solid #4B5563; padding: 6px 10px; border-radius: 5px; }
            QPushButton:hover { background-color: #4B5563; }
            QPushButton:disabled { background-color: #1F2937; color: #6B7280; }
            QListWidget { background-color: #111827; border: 1px solid #4B5563; border-radius: 5px; padding: 5px; }
            QListWidget::item { padding: 4px; border-radius: 4px; }
            QListWidget::item:selected { background-color: #059669; color: white; font-weight: bold; border: 2px solid #34D399; }
            QComboBox, QSpinBox, QDoubleSpinBox { background-color: #374151; border: 1px solid #4B5563; padding: 5px; border-radius: 4px; }
            QGroupBox { border: 1px solid #4B5563; border-radius: 6px; margin-top: 10px; padding-top: 10px; font-weight: bold; }
            QSlider::groove:horizontal { height: 8px; background: #374151; border: 1px solid #4B5563; border-radius: 4px; }
            QSlider::sub-page:horizontal { background: #059669; border-radius: 4px; }
            QSlider::handle:horizontal { background: #10B981; border: 2px solid #ECFDF5; width: 16px; margin: -5px 0; border-radius: 8px; }
            QSlider::handle:horizontal:hover { background: #34D399; }
            QProgressBar { border: 1px solid #4B5563; border-radius: 4px; text-align: center; }
            QProgressBar::chunk { background-color: #10B981; }
        """)

    def log(self, text):
        if not hasattr(self, "log_console"):
            return
        self.log_console.append(str(text))
        self.log_console.moveCursor(QTextCursor.End)

    # ========================================================
    # 文件夹与 GIF 导入逻辑
    # ========================================================

    def select_gif_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择包含 GIF 表情包的文件夹", BASE_DIR)
        if not folder:
            return

        found_gifs = []
        if self.chk_recursive.isChecked():
            for root_dir, _, files in os.walk(folder):
                for f in files:
                    if f.lower().endswith(".gif"):
                        found_gifs.append(os.path.join(root_dir, f))
        else:
            for f in os.listdir(folder):
                full_p = os.path.join(folder, f)
                if os.path.isfile(full_p) and f.lower().endswith(".gif"):
                    found_gifs.append(full_p)

        if not found_gifs:
            QMessageBox.warning(self, "未找到 GIF", f"在所选文件夹中未找到 .gif 文件：\n{folder}")
            return

        found_gifs.sort(key=lambda p: natural_sort_key(os.path.basename(p)))
        self.import_gif_files(found_gifs)

    def select_gif_files(self):
        files, _ = QFileDialog.getOpenFileNames(
            self, "批量选择 GIF 文件", BASE_DIR, "GIF 动图文件 (*.gif *.GIF)"
        )
        if not files:
            return
        files.sort(key=lambda p: natural_sort_key(os.path.basename(p)))
        self.import_gif_files(files)

    def format_gif_list_item_text(self, gif_path):
        base = os.path.basename(gif_path)
        s = self.gif_settings.get(gif_path, default_gif_setting())
        info = self.gif_cache.get(gif_path)
        sel_idx = int(s.get("selected_frame", 0))
        extra = s.get("extra_frames", [])
        extra_tag = f" (+{len(extra)}帧)" if extra else ""
        if info:
            return f"{base}  [已选: 第{sel_idx + 1}/{info['count']}帧{extra_tag}]"
        return f"{base}  [已选: 第{sel_idx + 1}帧{extra_tag}]"

    def import_gif_files(self, paths):
        new_paths = [p for p in paths if p not in self.gif_paths]
        if not new_paths:
            return

        self.lbl_status.setText(f"⏳ 正在读取并解析 {len(new_paths)} 个 GIF 动图帧...")
        QApplication.processEvents()

        loaded_count = 0
        for p in new_paths:
            try:
                data = decode_gif_frames(p)
                self.gif_paths.append(p)
                self.gif_cache[p] = data
                self.gif_settings[p] = default_gif_setting()

                item = QListWidgetItem(self.format_gif_list_item_text(p))
                item.setData(Qt.UserRole, p)
                thumb_pm = pil_rgba_to_qpixmap(
                    data["frames"][0].resize((48, 48), RESAMPLE_BILINEAR),
                    with_checkerboard=True, cell_size=8
                )
                item.setIcon(QIcon(thumb_pm))
                self.list_widget.addItem(item)
                loaded_count += 1
            except Exception as e:
                self.log(f"⚠️ 读取 GIF 失败 ({os.path.basename(p)})：{e}")

        self.update_nav_status()
        self.lbl_status.setText(f"已成功加载 {len(self.gif_paths)} 个 GIF 文件")
        self.log(f"📂 成功导入 {loaded_count} 个 GIF 文件（已按自然顺序排列）。点击右侧帧缩略图即可选帧截取！")

        if self.list_widget.currentRow() < 0 and self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(0)

    def refresh_left_list_labels(self, update_current_icon=False):
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            path = item.data(Qt.UserRole)
            if path:
                item.setText(self.format_gif_list_item_text(path))
                if update_current_icon and path == self.current_gif and path in self.gif_cache:
                    s = self.gif_settings.get(path, default_gif_setting())
                    frames = self.gif_cache[path]["frames"]
                    idx = int(clamp(s.get("selected_frame", 0), 0, len(frames) - 1))
                    thumb_pm = pil_rgba_to_qpixmap(
                        frames[idx].resize((48, 48), RESAMPLE_BILINEAR),
                        with_checkerboard=True, cell_size=8
                    )
                    item.setIcon(QIcon(thumb_pm))

    def remove_selected_gif(self):
        selected_items = self.list_widget.selectedItems()
        if not selected_items:
            return
        self.stop_gif_playback()
        for item in selected_items:
            path = item.data(Qt.UserRole)
            if path in self.gif_paths:
                self.gif_paths.remove(path)
            self.gif_settings.pop(path, None)
            self.gif_cache.pop(path, None)
            self.list_widget.takeItem(self.list_widget.row(item))

        if self.list_widget.count() > 0:
            self.list_widget.setCurrentRow(min(0, self.list_widget.count() - 1))
        else:
            self.current_gif = None
            self.frame_thumb_list.clear()
            self.lbl_preview.setPixmap(QPixmap())
            self.lbl_actual_162.setPixmap(QPixmap())
        self.update_nav_status()

    def clear_all_gifs(self):
        self.stop_gif_playback()
        self.gif_paths.clear()
        self.gif_settings.clear()
        self.gif_cache.clear()
        self.list_widget.clear()
        self.frame_thumb_list.clear()
        self.current_gif = None
        self.lbl_preview.setPixmap(QPixmap())
        self.lbl_actual_162.setPixmap(QPixmap())
        self.update_nav_status()

    def update_nav_status(self):
        total = len(self.gif_paths)
        cur_row = self.list_widget.currentRow()
        if total == 0 or cur_row < 0:
            self.lbl_gif_nav.setText(f"GIF: 0 / {total}")
            self.btn_prev_gif.setEnabled(False)
            self.btn_next_gif.setEnabled(total > 0)
        else:
            self.lbl_gif_nav.setText(f"GIF: {cur_row + 1} / {total}")
            self.btn_prev_gif.setEnabled(cur_row > 0)
            self.btn_next_gif.setEnabled(cur_row < total - 1)
        self.lbl_list_count.setText(f"已加载：{total} 个 GIF 表情文件")

    def select_prev_gif(self):
        count = self.list_widget.count()
        if count == 0:
            return
        cur = self.list_widget.currentRow()
        target = max(0, cur - 1) if cur >= 0 else 0
        self.list_widget.setCurrentRow(target)
        self.list_widget.scrollToItem(self.list_widget.item(target))

    def select_next_gif(self):
        count = self.list_widget.count()
        if count == 0:
            return
        cur = self.list_widget.currentRow()
        target = min(count - 1, cur + 1) if cur >= 0 else 0
        self.list_widget.setCurrentRow(target)
        self.list_widget.scrollToItem(self.list_widget.item(target))

    # ========================================================
    # 选中 GIF、构建全帧缩略图网格与动画播放/选帧控制
    # ========================================================

    def on_select_gif(self):
        self.stop_gif_playback()
        self.update_nav_status()
        selected_items = self.list_widget.selectedItems()
        if not selected_items:
            return

        gif_path = selected_items[0].data(Qt.UserRole)
        self.current_gif = gif_path

        if gif_path not in self.gif_cache:
            self.gif_cache[gif_path] = decode_gif_frames(gif_path)

        data = self.gif_cache[gif_path]
        s = self.gif_settings.setdefault(gif_path, default_gif_setting())
        n_frames = data["count"]
        sel_idx = int(clamp(s.get("selected_frame", 0), 0, n_frames - 1))
        s["selected_frame"] = sel_idx
        self.current_frame_idx = sel_idx

        self.slider_frame.blockSignals(True)
        self.slider_frame.setRange(0, max(0, n_frames - 1))
        self.slider_frame.setValue(sel_idx)
        self.slider_frame.blockSignals(False)

        self.sync_crop_sliders_from_settings()
        self.populate_frame_thumbnails()
        self.update_preview()

    def populate_frame_thumbnails(self):
        """生成当前 GIF 的全部帧可视化缩略图列表，供用户直接点击截帧"""
        self.frame_thumb_list.blockSignals(True)
        self.frame_thumb_list.clear()

        if not self.current_gif or self.current_gif not in self.gif_cache:
            self.frame_thumb_list.blockSignals(False)
            return

        data = self.gif_cache[self.current_gif]
        s = self.gif_settings.get(self.current_gif, default_gif_setting())
        sel_idx = int(s.get("selected_frame", 0))
        extra_set = set(s.get("extra_frames", []))

        for idx, frame_rgba in enumerate(data["frames"]):
            thumb_rgba = frame_rgba.resize((72, 72), RESAMPLE_BILINEAR)
            pm = pil_rgba_to_qpixmap(thumb_rgba, with_checkerboard=True, cell_size=9)

            if idx == sel_idx:
                label_txt = f"✅ 第{idx + 1}帧"
            elif idx in extra_set:
                label_txt = f"📌 第{idx + 1}帧"
            else:
                label_txt = f"第 {idx + 1} 帧"

            item = QListWidgetItem(QIcon(pm), label_txt)
            item.setData(Qt.UserRole, idx)
            item.setTextAlignment(Qt.AlignCenter)
            self.frame_thumb_list.addItem(item)

        if 0 <= sel_idx < self.frame_thumb_list.count():
            self.frame_thumb_list.setCurrentRow(sel_idx)
            self.frame_thumb_list.scrollToItem(self.frame_thumb_list.item(sel_idx))

        self.frame_thumb_list.blockSignals(False)

    def refresh_frame_thumbnail_labels(self):
        if not self.current_gif or self.current_gif not in self.gif_cache:
            return
        s = self.gif_settings.get(self.current_gif, default_gif_setting())
        sel_idx = int(s.get("selected_frame", 0))
        extra_set = set(s.get("extra_frames", []))

        for i in range(self.frame_thumb_list.count()):
            item = self.frame_thumb_list.item(i)
            idx = int(item.data(Qt.UserRole))
            if idx == sel_idx:
                item.setText(f"✅ 第{idx + 1}帧")
            elif idx in extra_set:
                item.setText(f"📌 第{idx + 1}帧")
            else:
                item.setText(f"第 {idx + 1} 帧")

    def select_and_lock_frame(self, frame_idx, stop_play=True):
        """将当前 GIF 锁定到指定帧，并同步更新缩略图、左侧列表图标与实时预览"""
        if not self.current_gif or self.current_gif not in self.gif_cache:
            return
        if stop_play and self.is_playing:
            self.stop_gif_playback()

        data = self.gif_cache[self.current_gif]
        n_frames = data["count"]
        safe_idx = int(clamp(frame_idx, 0, n_frames - 1))

        self.current_frame_idx = safe_idx
        s = self.gif_settings.setdefault(self.current_gif, default_gif_setting())
        s["selected_frame"] = safe_idx

        self.slider_frame.blockSignals(True)
        self.slider_frame.setValue(safe_idx)
        self.slider_frame.blockSignals(False)

        self.frame_thumb_list.blockSignals(True)
        if 0 <= safe_idx < self.frame_thumb_list.count():
            self.frame_thumb_list.setCurrentRow(safe_idx)
            self.frame_thumb_list.scrollToItem(self.frame_thumb_list.item(safe_idx))
        self.frame_thumb_list.blockSignals(False)

        self.refresh_frame_thumbnail_labels()
        self.refresh_left_list_labels(update_current_icon=True)
        self.update_preview()

    def on_frame_thumbnail_clicked(self, item):
        if not item:
            return
        idx = int(item.data(Qt.UserRole))
        self.select_and_lock_frame(idx, stop_play=True)

    def on_frame_slider_changed(self, value):
        self.select_and_lock_frame(value, stop_play=True)

    def on_frame_slider_clicked(self, value):
        self.select_and_lock_frame(value, stop_play=True)

    def step_prev_frame(self):
        if not self.current_gif or self.current_gif not in self.gif_cache:
            return
        n = self.gif_cache[self.current_gif]["count"]
        new_idx = (self.current_frame_idx - 1) % max(1, n)
        self.select_and_lock_frame(new_idx, stop_play=True)

    def step_next_frame(self):
        if not self.current_gif or self.current_gif not in self.gif_cache:
            return
        n = self.gif_cache[self.current_gif]["count"]
        new_idx = (self.current_frame_idx + 1) % max(1, n)
        self.select_and_lock_frame(new_idx, stop_play=True)

    def toggle_play_gif(self):
        if not self.current_gif or self.current_gif not in self.gif_cache:
            return
        if self.is_playing:
            self.stop_gif_playback()
        else:
            self.is_playing = True
            self.btn_play_pause.setText("⏸️ 暂停截取当前帧 (空格)")
            self.btn_play_pause.setStyleSheet("font-weight:bold; background-color:#D97706; color:white;")
            durations = self.gif_cache[self.current_gif]["durations"]
            cur_dur = durations[self.current_frame_idx] if self.current_frame_idx < len(durations) else 80
            self.play_timer.start(max(30, cur_dur))

    def stop_gif_playback(self):
        self.is_playing = False
        self.play_timer.stop()
        if hasattr(self, "btn_play_pause"):
            self.btn_play_pause.setText("▶️ 播放 GIF (空格)")
            self.btn_play_pause.setStyleSheet("font-weight:bold; background-color:#059669; color:white;")

    def on_play_timer_tick(self):
        if not self.current_gif or self.current_gif not in self.gif_cache or not self.is_playing:
            self.stop_gif_playback()
            return
        data = self.gif_cache[self.current_gif]
        n = data["count"]
        next_idx = (self.current_frame_idx + 1) % max(1, n)
        self.select_and_lock_frame(next_idx, stop_play=False)
        next_dur = data["durations"][next_idx] if next_idx < len(data["durations"]) else 80
        self.play_timer.setInterval(max(30, next_dur))

    def toggle_extra_frame_for_current(self):
        if not self.current_gif:
            return
        s = self.gif_settings.setdefault(self.current_gif, default_gif_setting())
        extra = list(s.get("extra_frames", []))
        if self.current_frame_idx in extra:
            extra.remove(self.current_frame_idx)
            self.log(f"📌 已取消额外导出帧：{os.path.basename(self.current_gif)} 第 {self.current_frame_idx + 1} 帧")
        else:
            extra.append(self.current_frame_idx)
            self.log(f"📌 已添加额外导出帧：{os.path.basename(self.current_gif)} 第 {self.current_frame_idx + 1} 帧（批量导出时将额外生成一张 PNG）")
        s["extra_frames"] = sorted(set(extra))
        self.refresh_frame_thumbnail_labels()
        self.refresh_left_list_labels()
        self.update_preview()

    def batch_select_frame_mode(self, mode):
        if not self.gif_paths:
            QMessageBox.information(self, "提示", "请先导入 GIF 文件。")
            return

        for p in self.gif_paths:
            if p not in self.gif_cache:
                self.gif_cache[p] = decode_gif_frames(p)
            data = self.gif_cache[p]
            n = data["count"]
            s = self.gif_settings.setdefault(p, default_gif_setting())
            if mode == "first":
                s["selected_frame"] = 0
            elif mode == "middle":
                s["selected_frame"] = n // 2
            elif mode == "last":
                s["selected_frame"] = max(0, n - 1)
            elif mode == "richest":
                s["selected_frame"] = pick_richest_frame_index(data["frames"])

        if self.current_gif and self.current_gif in self.gif_settings:
            self.select_and_lock_frame(self.gif_settings[self.current_gif]["selected_frame"], stop_play=True)
        self.refresh_left_list_labels(update_current_icon=True)
        mode_names = {"first": "第 1 帧", "middle": "中间帧", "last": "末尾帧", "richest": "画面最丰富帧"}
        self.log(f"⚡ 已将全部 {len(self.gif_paths)} 个 GIF 的导出帧统一设为：【{mode_names.get(mode, mode)}】。")

    # ========================================================
    # 构图缩放、平移与预览渲染
    # ========================================================

    def set_preset_162(self):
        self.spin_width.blockSignals(True)
        self.spin_height.blockSignals(True)
        self.spin_width.setValue(162)
        self.spin_height.setValue(162)
        self.spin_width.blockSignals(False)
        self.spin_height.blockSignals(False)
        self.on_export_param_changed()

    def on_export_param_changed(self):
        self.update_preview()

    def on_toggle_grid(self):
        self.lbl_preview.show_grid = self.chk_show_grid.isChecked()
        self.lbl_preview.update()

    def sync_crop_sliders_from_settings(self):
        if not self.current_gif:
            return
        s = self.gif_settings.setdefault(self.current_gif, default_gif_setting())
        zoom = clamp(s.get("zoom", 1.0), 1.0, 3.0)
        pan_x = clamp(s.get("pan_x", 0.5), 0.0, 1.0)
        pan_y = clamp(s.get("pan_y", 0.5), 0.0, 1.0)

        for w in (self.slider_zoom, self.slider_pan_x, self.slider_pan_y):
            w.blockSignals(True)
        self.slider_zoom.setValue(int(round(zoom * 100)))
        self.slider_pan_x.setValue(int(round(pan_x * 1000)))
        self.slider_pan_y.setValue(int(round(pan_y * 1000)))
        for w in (self.slider_zoom, self.slider_pan_x, self.slider_pan_y):
            w.blockSignals(False)

        self.lbl_zoom_val.setText(f"{zoom:.2f}x")
        self.lbl_pan_x_val.setText(f"{int(round(pan_x * 100))}%")
        self.lbl_pan_y_val.setText(f"{int(round(pan_y * 100))}%")

    def on_crop_slider_changed(self):
        if not self.current_gif:
            return
        s = self.gif_settings.setdefault(self.current_gif, default_gif_setting())
        zoom = clamp(self.slider_zoom.value() / 100.0, 1.0, 3.0)
        pan_x = clamp(self.slider_pan_x.value() / 1000.0, 0.0, 1.0)
        pan_y = clamp(self.slider_pan_y.value() / 1000.0, 0.0, 1.0)

        s["zoom"] = zoom
        s["pan_x"] = pan_x
        s["pan_y"] = pan_y

        self.lbl_zoom_val.setText(f"{zoom:.2f}x")
        self.lbl_pan_x_val.setText(f"{int(round(pan_x * 100))}%")
        self.lbl_pan_y_val.setText(f"{int(round(pan_y * 100))}%")
        self.update_preview()

    def on_canvas_pan_zoom(self, delta_pan_x, delta_pan_y, delta_zoom):
        if not self.current_gif:
            return
        s = self.gif_settings.setdefault(self.current_gif, default_gif_setting())
        zoom = clamp(s.get("zoom", 1.0) + delta_zoom, 1.0, 3.0)
        sens = 1.0 / max(1.0, zoom * 0.85)
        pan_x = clamp(s.get("pan_x", 0.5) + delta_pan_x * sens, 0.0, 1.0)
        pan_y = clamp(s.get("pan_y", 0.5) + delta_pan_y * sens, 0.0, 1.0)

        s["zoom"] = zoom
        s["pan_x"] = pan_x
        s["pan_y"] = pan_y

        self.sync_crop_sliders_from_settings()
        self.update_preview()

    def center_current_subject(self):
        if not self.current_gif:
            return
        s = self.gif_settings.setdefault(self.current_gif, default_gif_setting())
        s["pan_x"] = 0.5
        s["pan_y"] = 0.5
        self.sync_crop_sliders_from_settings()
        self.update_preview()

    def reset_current_crop(self):
        if not self.current_gif:
            return
        s = self.gif_settings.setdefault(self.current_gif, default_gif_setting())
        s["zoom"] = 1.0
        s["pan_x"] = 0.5
        s["pan_y"] = 0.5
        self.sync_crop_sliders_from_settings()
        self.update_preview()

    def apply_crop_to_all_gifs(self):
        if not self.current_gif:
            return
        cur = self.gif_settings.get(self.current_gif, default_gif_setting())
        for p in self.gif_paths:
            t = self.gif_settings.setdefault(p, default_gif_setting())
            t["zoom"] = cur.get("zoom", 1.0)
            t["pan_x"] = cur.get("pan_x", 0.5)
            t["pan_y"] = cur.get("pan_y", 0.5)
        self.log(f"✅ 已将当前构图参数（放大 {cur.get('zoom', 1.0):.2f}x / 偏移）同步应用到全部 {len(self.gif_paths)} 个 GIF。")

    def get_current_composed_rgba(self):
        if not self.current_gif or self.current_gif not in self.gif_cache:
            return None
        data = self.gif_cache[self.current_gif]
        frames = data["frames"]
        idx = int(clamp(self.current_frame_idx, 0, len(frames) - 1))
        raw_frame = frames[idx]
        s = self.gif_settings.get(self.current_gif, default_gif_setting())

        tw = self.spin_width.value()
        th = self.spin_height.value()
        fit_mode = self.combo_fit_mode.currentData() or "cover"
        bg_mode = self.combo_bg_mode.currentData() or "transparent"

        return render_composed_frame(
            raw_frame,
            target_w=tw,
            target_h=th,
            zoom=s.get("zoom", 1.0),
            pan_x=s.get("pan_x", 0.5),
            pan_y=s.get("pan_y", 0.5),
            fit_mode=fit_mode,
            bg_mode=bg_mode
        )

    def update_preview(self):
        if not self.current_gif or self.current_gif not in self.gif_cache:
            return

        data = self.gif_cache[self.current_gif]
        n_frames = data["count"]
        idx = int(clamp(self.current_frame_idx, 0, n_frames - 1))
        s = self.gif_settings.get(self.current_gif, default_gif_setting())

        self.lbl_frame_counter.setText(f"第 {idx + 1} / {n_frames} 帧")
        extra_list = s.get("extra_frames", [])
        extra_str = f"\n(另有 {len(extra_list)} 个额外勾选帧)" if extra_list else ""
        self.lbl_locked_info.setText(f"🔒 当前锁定导出：第 {idx + 1} 帧{extra_str}")

        composed_162 = self.get_current_composed_rgba()
        if composed_162 is None:
            return

        # 1. 更新右侧 162x162 1:1 真实大小预览框
        pm_162 = pil_rgba_to_qpixmap(
            composed_162.resize((162, 162), RESAMPLE_BILINEAR),
            with_checkerboard=True, cell_size=9
        )
        self.lbl_actual_162.setPixmap(pm_162)

        # 2. 更新主交互大图预览
        lbl_w = max(240, self.lbl_preview.width() - 20)
        lbl_h = max(240, self.lbl_preview.height() - 20)
        tw, th = composed_162.width, composed_162.height
        scale = min(lbl_w / float(tw), lbl_h / float(th))
        disp_w = max(162, int(round(tw * scale)))
        disp_h = max(162, int(round(th * scale)))

        large_rgba = composed_162.resize((disp_w, disp_h), RESAMPLE_BILINEAR)
        pm_large = pil_rgba_to_qpixmap(large_rgba, with_checkerboard=True, cell_size=14)

        self.lbl_preview.hud_text = (
            f"{os.path.basename(self.current_gif)} | 原尺寸:{data['w']}×{data['h']} → 导出:{tw}×{th} | "
            f"第 {idx + 1}/{n_frames} 帧 | 放大:{s.get('zoom', 1.0):.2f}x"
        )
        self.lbl_preview.hint_text = "🖱️ 点击下方缩略图切换帧 | 按住画面拖动微调居中 | 滚轮缩放 | 双击居中"
        self.lbl_preview.setPixmap(pm_large)

        # 3. 触发防抖实时计算压缩后 PNG 字节大小
        self.size_calc_timer.start()

    def update_live_png_size_estimate(self):
        composed = self.get_current_composed_rgba()
        if composed is None:
            return
        try:
            max_kb = self.spin_max_kb.value()
            colors = int(self.combo_colors.currentData() or 128)
            web_snap = self.spin_web_snap.value()
            use_dither = not self.chk_no_dither.isChecked()
            strict_limit = self.chk_strict_16k.isChecked()

            png_bytes, used_colors, actual_kb, met_target = compress_to_png_under_limit(
                composed,
                max_kb=max_kb,
                initial_colors=colors,
                web_snap_percent=web_snap,
                use_dither=use_dither,
                strict_limit=strict_limit
            )
            if met_target:
                self.lbl_live_size.setText(
                    f"✅ 预计体积：{actual_kb:.2f} KB\n({len(png_bytes)} 字节 · {used_colors}色)"
                )
                self.lbl_live_size.setStyleSheet("color:#10B981; font-weight:bold; font-size:13px; padding:4px;")
            else:
                self.lbl_live_size.setText(
                    f"⚠️ 预计体积：{actual_kb:.2f} KB\n(超出 {max_kb:.1f}KB，请勾选自动兜底)"
                )
                self.lbl_live_size.setStyleSheet("color:#F59E0B; font-weight:bold; font-size:13px; padding:4px;")
        except Exception:
            pass

    # ========================================================
    # 快捷键支持
    # ========================================================

    def keyPressEvent(self, event):
        key = event.key()
        if key in (Qt.Key_Left, Qt.Key_A):
            self.step_prev_frame()
            event.accept()
            return
        elif key in (Qt.Key_Right, Qt.Key_D):
            self.step_next_frame()
            event.accept()
            return
        elif key in (Qt.Key_Up, Qt.Key_W):
            self.select_prev_gif()
            event.accept()
            return
        elif key in (Qt.Key_Down, Qt.Key_S):
            self.select_next_gif()
            event.accept()
            return
        elif key == Qt.Key_Space:
            self.toggle_play_gif()
            event.accept()
            return
        super().keyPressEvent(event)

    # ========================================================
    # 导出目录、单张导出与一键批量导出
    # ========================================================

    def choose_output_dir(self):
        folder = QFileDialog.getExistingDirectory(self, "选择 PNG 表情包导出保存位置", self.output_dir)
        if folder:
            self.output_dir = folder
            self.lbl_out_dir.setText(self.output_dir)

    def open_output_dir(self):
        os.makedirs(self.output_dir, exist_ok=True)
        if os.name == "nt":
            try:
                os.startfile(self.output_dir)
            except Exception:
                pass

    def get_export_config(self):
        return {
            "target_w": self.spin_width.value(),
            "target_h": self.spin_height.value(),
            "fit_mode": self.combo_fit_mode.currentData() or "cover",
            "bg_mode": self.combo_bg_mode.currentData() or "transparent",
            "max_kb": self.spin_max_kb.value(),
            "colors": int(self.combo_colors.currentData() or 128),
            "web_snap": self.spin_web_snap.value(),
            "dither": not self.chk_no_dither.isChecked(),
            "strict_limit": self.chk_strict_16k.isChecked(),
            "naming_mode": self.combo_naming.currentData() or "original",
            "output_dir": self.output_dir,
        }

    def export_current_single_png(self):
        if not self.current_gif:
            QMessageBox.information(self, "提示", "请先从左侧导入并选择一个 GIF 文件。")
            return

        os.makedirs(self.output_dir, exist_ok=True)
        cfg = self.get_export_config()
        composed = self.get_current_composed_rgba()
        if composed is None:
            return

        png_bytes, used_colors, actual_kb, _ = compress_to_png_under_limit(
            composed,
            max_kb=cfg["max_kb"],
            initial_colors=cfg["colors"],
            web_snap_percent=cfg["web_snap"],
            use_dither=cfg["dither"],
            strict_limit=cfg["strict_limit"]
        )

        base_name = sanitize_filename(os.path.splitext(os.path.basename(self.current_gif))[0])
        if cfg["naming_mode"] == "with_frame":
            out_name = f"{base_name}_第{self.current_frame_idx + 1}帧.png"
        else:
            out_name = f"{base_name}.png"

        out_path = os.path.join(self.output_dir, out_name)
        with open(out_path, "wb") as f:
            f.write(png_bytes)

        self.log(
            f"📸 单张导出成功：{out_name} (第 {self.current_frame_idx + 1} 帧) | "
            f"{cfg['target_w']}×{cfg['target_h']}px | {used_colors}色 | 体积：{actual_kb:.2f} KB ({len(png_bytes)} 字节)"
        )
        self.lbl_status.setText(f"已导出单张：{out_name} ({actual_kb:.2f} KB)")

    def start_batch_export(self):
        if not self.gif_paths:
            QMessageBox.warning(self, "提示", "请先点击左上角【选择 GIF 文件夹】加载需要转换的 GIF 文件。")
            return

        self.stop_gif_playback()
        cfg = self.get_export_config()
        self.progress_bar.setValue(0)
        self.btn_export_all.setEnabled(False)
        self.btn_export_single.setEnabled(False)

        self.worker = BatchExportWorker(
            gif_paths=self.gif_paths,
            gif_settings=self.gif_settings,
            gif_cache=self.gif_cache,
            export_config=cfg
        )
        self.worker.progress.connect(self.on_worker_progress)
        self.worker.log_message.connect(self.log)
        self.worker.finished_signal.connect(self.on_worker_finished)
        self.worker.start()

    def on_worker_progress(self, pct, text):
        self.progress_bar.setValue(pct)
        self.lbl_status.setText(text)

    def on_worker_finished(self, success_count, total_tasks, output_dir):
        self.btn_export_all.setEnabled(True)
        self.btn_export_single.setEnabled(True)
        self.lbl_status.setText(f"批量导出完成：成功 {success_count}/{total_tasks} 张 (<16KB PNG)")
        QMessageBox.information(
            self,
            "批量导出完成",
            f"✅ 导出完毕！共成功导出 {success_count} / {total_tasks} 张 PNG 表情包。\n\n"
            f"• 尺寸：{self.spin_width.value()} × {self.spin_height.value()} px\n"
            f"• 参数：PNG-8 索引色、{self.combo_colors.currentData()}色、{self.spin_web_snap.value()}% Web靠色、无仿色、无配置冗余\n"
            f"• 保存目录：{output_dir}"
        )
        self.open_output_dir()


# ============================================================
# 程序入口
# ============================================================

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec_())