"""
rov_gui.py - Dashboard ROV bergaya taktis (hijau fosfor)

Dipanggil main.py:  ROVMainWindow(gui_controller)
Semua perintah tetap lewat gui_controller.py, jadi port dan joystick tidak berubah.

Pintasan keyboard: SPASI = STOP DARURAT
"""
import html
import math
import os
import sys
import time
from datetime import datetime

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

try:
    import cv2  # type: ignore[import-not-found]
except ImportError:
    cv2 = None

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer  # type: ignore[import-not-found]
from PyQt5.QtGui import (  # type: ignore[import-not-found]  # cspell:ignore QPixmap
    QBrush, QColor, QFont, QImage, QKeySequence, QPainter, QPainterPath, QPen, QPolygonF,
)
from PyQt5.QtWidgets import (  # type: ignore[import-not-found]
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QShortcut,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from backend.communication import PWM_MAX, PWM_NEUTRAL, THRUSTER_IDS, MoveDirection, ThrusterTelemetry, VisionResult
from gui.gui_controller import GUIController

# =============================================================================
# PENGATURAN (boleh diubah)
# =============================================================================
CAMERA_HFOV_DEG = 60.0     # sudut pandang horizontal kamera, untuk radar arah target
CAMERA_STALE_S = 1.0       # lebih dari ini tanpa frame -> "KAMERA PUTUS"
CHECKLIST_MISI = [
    "Pre-dive: baling-baling & kabel aman",
    "Tes ARM / DISARM / STOP di darat",
    "Menyelam ke titik start",
    "Lewati gerbang",
    "Temukan payload",
    "Kembali ke permukaan",
]
SAVE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "rekaman"))

# Warna tema
BG = "#020906"
PANEL = "#06150e"
LINE = "#1d5c3c"
GREEN = "#4dff9a"
DIM = "#7fc9a0"
AMBER = "#ffc247"
RED = "#ff5a4d"
INK = "#02100a"
MONO = "Consolas, 'DejaVu Sans Mono', 'Courier New', monospace"


def mono_font(size: int, bold: bool = False) -> QFont:
    f = QFont("Consolas", size)
    f.setStyleHint(QFont.Monospace)
    f.setBold(bold)
    return f


def fmt(value, unit="", digits=1):
    return "N/A" if value is None else f"{value:.{digits}f}{unit}"


# =============================================================================
# KOMPONEN
# =============================================================================
class Panel(QFrame):
    def __init__(self, title: str):
        super().__init__()
        self.setObjectName("panel")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(10, 6, 10, 10)
        self.body.setSpacing(6)
        lbl = QLabel(title)
        lbl.setObjectName("panelTitle")
        self.body.addWidget(lbl)


class Chip(QFrame):
    def __init__(self, key: str, value: str = "-"):
        super().__init__()
        self.setObjectName("chip")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 3, 12, 3)
        lay.setSpacing(0)
        k = QLabel(key)
        k.setObjectName("chipKey")
        self.val = QLabel(value)
        self.val.setObjectName("chipVal")
        lay.addWidget(k)
        lay.addWidget(self.val)

    def set(self, text: str, color: str = GREEN):
        self.val.setText(text)
        self.val.setStyleSheet(f"color: {color};")


def make_button(text: str, color: str = GREEN, filled: bool = False, height: int = 38, size: int = 11):
    b = QPushButton(text)
    b.setFocusPolicy(Qt.NoFocus)          # spasi hanya untuk STOP DARURAT
    b.setMinimumHeight(height)
    b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    style_button(b, color, filled, size)
    return b


def style_button(b: QPushButton, color: str, filled: bool, size: int = 11):
    bg, fg = (color, INK) if filled else ("transparent", color)
    b.setStyleSheet(
        f"QPushButton {{ background: {bg}; color: {fg}; border: 1px solid {color};"
        f" font: bold {size}pt {MONO}; letter-spacing: 2px; padding: 4px; }}"
        f"QPushButton:hover {{ background: {LINE if not filled else color}; }}"
        f"QPushButton:pressed {{ background: {color}; color: {INK}; }}")


class RadarWidget(QWidget):
    """Radar ARAH target dari kamera (bukan sonar, tidak ada jarak)."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(170, 170)
        self.angle = 0.0
        self.target = None    # (bearing_deg, label, conf)
        t = QTimer(self)
        t.timeout.connect(self._spin)
        t.start(40)

    def _spin(self):
        self.angle = (self.angle + 4) % 360
        self.update()

    def set_target(self, target):
        self.target = target

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height()) - 8
        c = QPointF(self.width() / 2, self.height() / 2)
        r = side / 2

        def at(bearing, rad):
            a = math.radians(bearing)
            return QPointF(c.x() + rad * math.sin(a), c.y() - rad * math.cos(a))

        line = QColor(LINE)
        p.setPen(QPen(line, 1))
        for f in (0.33, 0.66, 1.0):
            p.drawEllipse(c, r * f, r * f)
        p.drawLine(at(0, r), at(180, r))
        p.drawLine(at(90, r), at(270, r))
        p.setPen(QPen(QColor(DIM), 1))
        for b in range(0, 360, 15):
            p.drawLine(at(b, r), at(b, r - (8 if b % 90 == 0 else 4)))

        # batas sudut pandang kamera
        p.setPen(QPen(QColor(DIM), 1, Qt.DashLine))
        for b in (-CAMERA_HFOV_DEG / 2, CAMERA_HFOV_DEG / 2):
            p.drawLine(c, at(b, r))

        # sapuan
        rect = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
        sweep = QColor(GREEN)
        sweep.setAlpha(40)
        p.setPen(Qt.NoPen)
        p.setBrush(sweep)
        p.drawPie(rect, int((90 - self.angle) * 16), int(35 * 16))
        p.setPen(QPen(QColor(GREEN), 2))
        p.drawLine(c, at(self.angle, r))

        # kendaraan
        p.setBrush(QColor(GREEN))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(c.x(), c.y() - 9), QPointF(c.x() + 7, c.y() + 7),
                                 QPointF(c.x() - 7, c.y() + 7)]))

        p.setFont(mono_font(9, True))
        if self.target:
            bearing, label, conf = self.target
            pt = at(bearing, r * 0.72)
            p.setPen(QPen(QColor(AMBER), 2, Qt.DashLine))
            p.drawLine(c, pt)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(AMBER))
            p.drawEllipse(pt, 6, 6)
            p.setPen(QColor(AMBER))
            p.drawText(QRectF(pt.x() - 60, pt.y() - 26, 120, 16), Qt.AlignCenter, f"TGT {bearing:+.0f}°")
        p.end()


class AttitudeWidget(QWidget):
    """Horizon buatan dari data ATTITUDE Pixhawk."""

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(90)
        self.roll = None
        self.pitch = None

    def set_attitude(self, roll, pitch):
        self.roll, self.pitch = roll, pitch
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#020b07"))
        p.setPen(QPen(QColor(LINE), 1))
        p.drawRect(0, 0, w - 1, h - 1)
        if self.roll is None or self.pitch is None:
            p.setPen(QColor(DIM))
            p.setFont(mono_font(10))
            p.drawText(self.rect(), Qt.AlignCenter, "SIKAP: N/A\n(tunggu data Pixhawk)")
            p.end()
            return
        clip = QPainterPath()
        clip.addRect(QRectF(1, 1, w - 2, h - 2))
        p.setClipPath(clip)
        px_per_deg = h / 60.0
        p.translate(w / 2, h / 2)
        p.rotate(-self.roll)
        p.translate(0, self.pitch * px_per_deg)
        p.fillRect(QRectF(-w * 2, 0, w * 4, h * 3), QColor("#0d3a25"))
        p.setPen(QPen(QColor(GREEN), 2))
        p.drawLine(QPointF(-w * 2, 0), QPointF(w * 2, 0))
        p.setPen(QPen(QColor(DIM), 1))
        p.setFont(mono_font(7))
        for d in (-20, -10, 10, 20):
            y = -d * px_per_deg
            p.drawLine(QPointF(-25, y), QPointF(25, y))
            p.drawText(QPointF(28, y + 3), f"{d}")
        p.resetTransform()
        p.setClipping(False)
        p.setPen(QPen(QColor(AMBER), 3))
        cx, cy = w / 2, h / 2
        p.drawPolyline(QPolygonF([QPointF(cx - 40, cy), QPointF(cx - 12, cy), QPointF(cx, cy + 9),
                                  QPointF(cx + 12, cy), QPointF(cx + 40, cy)]))
        p.end()


class ThrusterBar(QWidget):
    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.pwm = PWM_NEUTRAL
        self.setMinimumHeight(20)

    def set_pwm(self, pwm: int):
        self.pwm = pwm
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.setFont(mono_font(9))
        p.setPen(QColor(DIM))
        p.drawText(QRectF(0, 0, 70, h), Qt.AlignVCenter | Qt.AlignLeft, self.name)
        off = self.pwm <= 0                      # 0 = sinyal motor dilepas (DISARMED / MATI TOTAL)
        p.setPen(QColor(DIM if off else GREEN))
        p.drawText(QRectF(w - 44, 0, 44, h), Qt.AlignVCenter | Qt.AlignRight, "OFF" if off else str(self.pwm))
        bar = QRectF(74, 3, max(10, w - 124), h - 6)
        p.setPen(QPen(QColor(LINE), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(bar)
        if off:
            p.setPen(QColor(DIM))
            p.drawLine(QPointF(bar.center().x(), bar.top()), QPointF(bar.center().x(), bar.bottom()))
            p.end()
            return
        v = max(-1.0, min(1.0, (self.pwm - PWM_NEUTRAL) / (PWM_MAX - PWM_NEUTRAL)))
        mid = bar.center().x()
        fill = QRectF(mid, bar.top() + 1, v * bar.width() / 2, bar.height() - 2).normalized()
        p.fillRect(fill, QColor(GREEN if v >= 0 else AMBER))
        p.setPen(QColor(DIM))
        p.drawLine(QPointF(mid, bar.top()), QPointF(mid, bar.bottom()))
        p.end()


class CameraView(QWidget):
    """Video kamera + HUD (kompas, crosshair, FPS, REC, peringatan kamera putus)."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 300)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.image = None
        self.last_frame_t = 0.0
        self.camera_connected = False
        self.video_fps = 0.0
        self.ai_fps = 0.0
        self.ai_enabled = False
        self.heading = None
        self.rec_start = None

    def set_frame(self, img: QImage):
        self.image = img
        self.last_frame_t = time.monotonic()
        self.update()

    def is_stale(self) -> bool:
        return (not self.camera_connected) or time.monotonic() - self.last_frame_t > CAMERA_STALE_S

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#020b07"))

        area = QRectF(0, 0, w, h)
        if self.image is not None:
            iw, ih = self.image.width(), self.image.height()
            s = min(w / iw, h / ih)
            area = QRectF((w - iw * s) / 2, (h - ih * s) / 2, iw * s, ih * s)
            p.drawImage(area, self.image)
        else:
            p.setPen(QPen(QColor("#0e3021"), 1))
            for x in range(0, w, 40):
                p.drawLine(x, 0, x, h)
            for y in range(0, h, 40):
                p.drawLine(0, y, w, y)

        green = QColor(GREEN)
        p.setPen(QPen(green, 2))
        # sudut bingkai
        L = 28
        for (x, y, dx, dy) in ((area.left() + 8, area.top() + 8, 1, 1), (area.right() - 8, area.top() + 8, -1, 1),
                               (area.left() + 8, area.bottom() - 8, 1, -1), (area.right() - 8, area.bottom() - 8, -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + dx * L, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + dy * L))
        # crosshair
        c = area.center()
        rr = min(area.width(), area.height()) * 0.07
        p.setPen(QPen(green, 1.5))
        p.drawEllipse(c, rr, rr)
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            p.drawLine(QPointF(c.x() + dx * rr * 0.4, c.y() + dy * rr * 0.4),
                       QPointF(c.x() + dx * rr * 1.6, c.y() + dy * rr * 1.6))

        self._draw_heading(p, area)

        # teks pojok
        p.setFont(mono_font(10, True))
        p.setPen(green)
        ai = f"AI   {self.ai_fps:4.1f} FPS" if self.ai_enabled else "AI   OFF (model tidak ada)"
        p.drawText(QPointF(area.left() + 14, area.bottom() - 34), f"VIDEO {self.video_fps:4.1f} FPS")
        p.drawText(QPointF(area.left() + 14, area.bottom() - 18), ai)
        if self.rec_start is not None:
            secs = int(time.monotonic() - self.rec_start)
            p.setPen(QColor(RED))
            dot = "●" if secs % 2 == 0 else "○"
            p.drawText(QRectF(area.right() - 170, area.top() + 42, 156, 18), Qt.AlignRight,
                       f"{dot} REC {secs // 60:02d}:{secs % 60:02d}")

        if self.is_stale():
            shade = QColor(0, 0, 0, 170)
            p.fillRect(area, shade)
            p.setPen(QColor(RED))
            p.setFont(mono_font(22, True))
            p.drawText(area, Qt.AlignCenter, "KAMERA PUTUS")
            p.setFont(mono_font(10))
            age = "belum ada frame" if self.last_frame_t == 0 else \
                f"frame terakhir {time.monotonic() - self.last_frame_t:.0f} detik lalu"
            p.drawText(area.adjusted(0, 60, 0, 0), Qt.AlignCenter, age)
        p.end()

    def _draw_heading(self, p: QPainter, area: QRectF):
        top = area.top() + 10
        cx = area.center().x()
        half_w = min(260.0, area.width() * 0.35)
        p.setFont(mono_font(9, True))
        if self.heading is None:
            p.setPen(QColor(DIM))
            p.drawText(QRectF(cx - 80, top, 160, 18), Qt.AlignCenter, "HDG N/A")
            return
        span = 40.0
        p.setPen(QPen(QColor(GREEN), 1))
        start = int(math.floor((self.heading - span) / 5) * 5)
        for d in range(start, int(self.heading + span) + 1, 5):
            x = cx + (d - self.heading) / span * half_w
            p.drawLine(QPointF(x, top + 18), QPointF(x, top + (24 if d % 15 else 30)))
            if d % 15 == 0:
                p.drawText(QRectF(x - 20, top + 30, 40, 14), Qt.AlignCenter, f"{d % 360:03d}")
        p.setPen(QColor(AMBER))
        p.setFont(mono_font(12, True))
        p.drawText(QRectF(cx - 40, top - 4, 80, 20), Qt.AlignCenter, f"{self.heading % 360:03.0f}°")


# =============================================================================
# JENDELA UTAMA
# =============================================================================
class ROVMainWindow(QMainWindow):
    def __init__(self, controller: GUIController):
        super().__init__()
        self.ctrl = controller
        self.setWindowTitle("ROV COMMAND // TAKTIS")
        self.setMinimumSize(1180, 720)

        self._mission_running = False
        self._mission_t0 = 0.0
        self._mission_acc = 0.0
        self._writer = None
        self._writer_size = None
        self._last_frame = None

        # 1. Atur Tampilan
        self._apply_style()
        self._build_ui()

        # 2. Hubungkan signal dari Controller ke fungsi UI (Thread-Safe)
        self.ctrl.sig_telemetry.connect(self._update_ui_telemetry)
        self.ctrl.sig_vision.connect(self._update_ui_vision)
        if hasattr(self.ctrl, "sig_log"):
            self.ctrl.sig_log.connect(self.add_log)

        # 3. Timer: perintah joystick 20Hz, status Pixhawk 5Hz, tampilan 4Hz
        self.joy_timer = QTimer(self)
        self.joy_timer.timeout.connect(self.ctrl.send_vector_move)
        self.joy_timer.start(50)

        self.status_timer = QTimer(self)
        self.status_timer.timeout.connect(self.ctrl.poll_status)
        self.status_timer.start(200)

        self.ui_timer = QTimer(self)
        self.ui_timer.timeout.connect(self._tick)
        self.ui_timer.start(250)

        # 4. SPASI = STOP DARURAT
        sc = QShortcut(QKeySequence(Qt.Key_Space), self)
        sc.setContext(Qt.ApplicationShortcut)
        sc.activated.connect(self.ctrl.send_emergency_stop)

        self.add_log("INFO", "Dashboard siap. SPASI = STOP DARURAT")

    # ------------------------------------------------------------------
    def _apply_style(self):
        self.setStyleSheet(f"""
            QMainWindow, QWidget#root {{ background: {BG}; }}
            QLabel {{ color: {GREEN}; font: 10pt {MONO}; }}
            QFrame#panel {{ background: {PANEL}; border: 1px solid {LINE}; }}
            QLabel#panelTitle {{ color: {GREEN}; font: bold 10pt {MONO}; letter-spacing: 3px;
                                 border-bottom: 1px solid {LINE}; padding-bottom: 4px; }}
            QFrame#chip {{ border: 1px solid {LINE}; background: {PANEL}; }}
            QLabel#chipKey {{ color: {DIM}; font: 8pt {MONO}; letter-spacing: 2px; }}
            QLabel#chipVal {{ font: bold 13pt {MONO}; }}
            QLabel#dim {{ color: {DIM}; font: 9pt {MONO}; }}
            QPlainTextEdit, QListWidget {{ background: #020b07; color: {GREEN}; border: 1px solid {LINE};
                                          font: 9pt {MONO}; }}
            QListWidget::item {{ padding: 2px; }}
            QListWidget::indicator {{ width: 14px; height: 14px; border: 1px solid {GREEN}; }}
            QListWidget::indicator:checked {{ background: {GREEN}; }}
            QScrollBar:vertical {{ background: #020b07; width: 10px; border: none; }}
            QScrollBar::handle:vertical {{ background: {LINE}; min-height: 20px; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
            QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
        """)

    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(8)

        outer.addLayout(self._build_header())

        mid = QHBoxLayout()
        mid.setSpacing(8)
        mid.addLayout(self._build_left(), 0)
        mid.addWidget(self._build_camera(), 1)
        mid.addLayout(self._build_right(), 0)
        outer.addLayout(mid, 1)

        outer.addLayout(self._build_bottom())

    def _build_header(self):
        lay = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        t = QLabel("ROV COMMAND // TAKTIS")
        t.setStyleSheet(f"font: bold 18pt {MONO}; letter-spacing: 4px; color: {GREEN};")
        sub = QLabel("SPASI = STOP DARURAT  ·  MAVLink udpin:0.0.0.0:14550")
        sub.setObjectName("dim")
        title_box.addWidget(t)
        title_box.addWidget(sub)
        lay.addLayout(title_box)
        lay.addStretch(1)

        self.chip_time = Chip("WAKTU MISI", "00:00")
        self.btn_timer = make_button("MULAI", GREEN, False, 30, 9)
        self.btn_timer.setFixedWidth(80)
        self.btn_timer.clicked.connect(self._toggle_timer)
        btn_reset = make_button("RESET", DIM, False, 30, 9)
        btn_reset.setFixedWidth(80)
        btn_reset.clicked.connect(self._reset_timer)
        tb = QVBoxLayout()
        tb.setSpacing(2)
        tb.addWidget(self.btn_timer)
        tb.addWidget(btn_reset)

        self.chip_mode = Chip("MODE", "-")
        self.chip_arm = Chip("STATUS", "DISARMED")
        self.chip_link = Chip("LINK PIXHAWK", "-")
        self.chip_joy = Chip("JOYSTICK", "-")
        self.chip_gain = Chip("GAIN", "-")
        lay.addWidget(self.chip_time)
        lay.addLayout(tb)
        for c in (self.chip_mode, self.chip_arm, self.chip_link, self.chip_joy, self.chip_gain):
            lay.addWidget(c)
        return lay

    def _build_left(self):
        col = QVBoxLayout()
        col.setSpacing(8)
        radar = Panel("RADAR ARAH TARGET")
        self.radar = RadarWidget()
        radar.body.addWidget(self.radar, 1)
        self.lbl_target = QLabel("Tidak ada target")
        self.lbl_target.setAlignment(Qt.AlignCenter)
        self.lbl_target.setWordWrap(True)
        radar.body.addWidget(self.lbl_target)
        note = QLabel("arah dari kamera, tanpa jarak")
        note.setObjectName("dim")
        note.setAlignment(Qt.AlignCenter)
        radar.body.addWidget(note)
        radar.setFixedWidth(260)
        col.addWidget(radar, 3)

        att = Panel("SIKAP KENDARAAN")
        self.attitude = AttitudeWidget()
        att.body.addWidget(self.attitude, 1)
        grid = QGridLayout()
        grid.setVerticalSpacing(2)
        self.val_roll = self._stat_row(grid, 0, "ROLL / PITCH")
        self.val_heading = self._stat_row(grid, 1, "HEADING")
        self.val_depth = self._stat_row(grid, 2, "KEDALAMAN")
        self.val_batt = self._stat_row(grid, 3, "BATERAI")
        att.body.addLayout(grid)
        att.setFixedWidth(260)
        col.addWidget(att, 2)
        return col

    def _stat_row(self, grid, row, key):
        k = QLabel(key)
        k.setObjectName("dim")
        v = QLabel("N/A")
        v.setAlignment(Qt.AlignRight)
        grid.addWidget(k, row, 0)
        grid.addWidget(v, row, 1)
        return v

    def _build_camera(self):
        cam = Panel("KAMERA UTAMA // HUD")
        self.cam = CameraView()
        cam.body.addWidget(self.cam, 1)
        row = QHBoxLayout()
        self.btn_snap = make_button("SNAPSHOT", GREEN)
        self.btn_rec = make_button("REKAM", GREEN)
        self.btn_snap.clicked.connect(self._snapshot)
        self.btn_rec.clicked.connect(self._toggle_record)
        row.addWidget(self.btn_snap)
        row.addWidget(self.btn_rec)
        cam.body.addLayout(row)
        return cam

    def _build_right(self):
        col = QVBoxLayout()
        col.setSpacing(8)

        ctl = Panel("KENDALI")
        armrow = QHBoxLayout()
        self.btn_arm = make_button("ARM", GREEN, True, 46, 13)
        self.btn_disarm = make_button("DISARM", AMBER, False, 46, 13)
        self.btn_arm.clicked.connect(self.ctrl.arm_driver)
        self.btn_disarm.clicked.connect(self.ctrl.disarm_driver)
        armrow.addWidget(self.btn_arm)
        armrow.addWidget(self.btn_disarm)
        ctl.body.addLayout(armrow)

        pad = QGridLayout()
        pad.setSpacing(5)
        moves = [("MAJU", MoveDirection.MAJU, 0, 1), ("NAIK", MoveDirection.NAIK, 0, 3),
                 ("KIRI", MoveDirection.KIRI, 1, 0), ("KANAN", MoveDirection.KANAN, 1, 2),
                 ("MUNDUR", MoveDirection.MUNDUR, 2, 1), ("TURUN", MoveDirection.TURUN, 2, 3)]
        for text, direction, r, c in moves:
            b = make_button(text, GREEN, False, 38, 10)
            b.pressed.connect(lambda d=direction: self.ctrl.press_move(d))
            b.released.connect(self.ctrl.release_move)
            pad.addWidget(b, r, c)
        stop = make_button("STOP", AMBER, False, 38, 10)
        stop.clicked.connect(self.ctrl.soft_stop)
        pad.addWidget(stop, 1, 1)
        ctl.body.addLayout(pad)
        hint = QLabel("tahan tombol untuk bergerak")
        hint.setObjectName("dim")
        ctl.body.addWidget(hint)

        gainrow = QHBoxLayout()
        g_down = make_button("GAIN −", DIM, False, 32, 10)
        g_up = make_button("GAIN +", DIM, False, 32, 10)
        g_down.clicked.connect(lambda: self.ctrl.change_gain(-5))
        g_up.clicked.connect(lambda: self.ctrl.change_gain(5))
        gainrow.addWidget(g_down)
        gainrow.addWidget(g_up)
        ctl.body.addLayout(gainrow)

        estop = make_button("STOP DARURAT", RED, True, 54, 15)
        estop.clicked.connect(self.ctrl.send_emergency_stop)
        ctl.body.addWidget(estop)

        # MATI TOTAL: kunci semua motor mati (sinyal dilepas). Klik lagi untuk RESET.
        self._killed_ui = False
        self.btn_kill = make_button("MATI TOTAL", RED, False, 40, 12)
        self.btn_kill.clicked.connect(self._on_kill_clicked)
        ctl.body.addWidget(self.btn_kill)
        ctl.setFixedWidth(330)
        col.addWidget(ctl)

        thr = Panel("THRUSTER (PWM TERKIRIM)")
        self.bars = {k: ThrusterBar(k.replace("_", "-")) for k in THRUSTER_IDS}
        for b in self.bars.values():
            thr.body.addWidget(b)
        self.lbl_cmd = QLabel("Perintah: STOP")
        self.lbl_cmd.setObjectName("dim")
        thr.body.addWidget(self.lbl_cmd)
        thr.body.addStretch(1)
        thr.setFixedWidth(330)
        col.addWidget(thr, 1)
        return col

    def _build_bottom(self):
        row = QHBoxLayout()
        row.setSpacing(8)

        chk = Panel("CHECKLIST MISI")
        self.checklist = QListWidget()
        self.checklist.setFocusPolicy(Qt.NoFocus)
        self.checklist.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.checklist.setWordWrap(True)
        for i, text in enumerate(CHECKLIST_MISI, 1):
            it = QListWidgetItem(f"{i}. {text}")
            it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked)
            self.checklist.addItem(it)
        chk.body.addWidget(self.checklist)
        chk.setFixedHeight(170)
        row.addWidget(chk, 3)

        logp = Panel("LOG KEJADIAN")
        self.log_box = QPlainTextEdit()
        self.log_box.setReadOnly(True)
        self.log_box.setFocusPolicy(Qt.NoFocus)
        self.log_box.setMaximumBlockCount(400)
        logp.body.addWidget(self.log_box)
        logp.setFixedHeight(170)
        row.addWidget(logp, 5)

        sysp = Panel("STATUS SISTEM")
        grid = QGridLayout()
        grid.setVerticalSpacing(2)
        self.st_pix = self._stat_row(grid, 0, "PIXHAWK")
        self.st_cam = self._stat_row(grid, 1, "KAMERA")
        self.st_ai = self._stat_row(grid, 2, "AI / YOLO")
        self.st_joy = self._stat_row(grid, 3, "JOYSTICK")
        sysp.body.addLayout(grid)
        btn_re = make_button("KONEK ULANG PIXHAWK", DIM, False, 30, 9)
        btn_re.clicked.connect(self.ctrl.reconnect_driver)
        sysp.body.addWidget(btn_re)
        sysp.setFixedHeight(170)
        row.addWidget(sysp, 3)
        return row

    # ================= LOG =================
    def add_log(self, level: str, text: str):
        color = {"WARN": AMBER, "ERROR": RED}.get(level, GREEN)
        stamp = datetime.now().strftime("%H:%M:%S")
        self.log_box.appendHtml(
            f'<span style="color:{DIM}">{stamp}</span>&nbsp;&nbsp;'
            f'<span style="color:{color}">{html.escape(text)}</span>')

    # ================= FUNGSI UPDATE UI =================
    def _on_kill_clicked(self):
        self._killed_ui = self.ctrl.toggle_kill_total()
        self._apply_kill_style()

    def _apply_kill_style(self):
        if self._killed_ui:
            style_button(self.btn_kill, RED, True, 12)
            self.btn_kill.setText("MATI TOTAL AKTIF - KLIK UNTUK RESET")
            self.chip_arm.set("MATI TOTAL", RED)
        else:
            style_button(self.btn_kill, RED, False, 12)
            self.btn_kill.setText("MATI TOTAL")

    def _update_ui_telemetry(self, tel: ThrusterTelemetry):
        """Menerima data dari GUI Controller (sudah thread-safe)"""
        self.chip_mode.set(tel.mode.value)
        if tel.armed:
            self.chip_arm.set("ARMED", AMBER)
            style_button(self.btn_arm, AMBER, True, 13)
            self.btn_arm.setText("ARMED")
        else:
            self.chip_arm.set("DISARMED", GREEN)
            style_button(self.btn_arm, GREEN, True, 13)
            self.btn_arm.setText("ARM")
        if self._killed_ui:
            self.chip_arm.set("MATI TOTAL", RED)

        if tel.mode.value == "SIMULASI":
            self.chip_link.set("SIMULASI", AMBER)
            self.st_pix.setText("SIMULASI")
            self.st_pix.setStyleSheet(f"color: {AMBER};")
        elif tel.hardware_connected:
            self.chip_link.set("TERHUBUNG", GREEN)
            self.st_pix.setText("ONLINE")
            self.st_pix.setStyleSheet(f"color: {GREEN};")
        else:
            self.chip_link.set("PUTUS", RED)
            self.st_pix.setText("OFFLINE")
            self.st_pix.setStyleSheet(f"color: {RED};")

        self.chip_gain.set(f"{tel.gain * 100:.0f}%")
        for k, bar in self.bars.items():
            bar.set_pwm(tel.out_pwm.get(k, PWM_NEUTRAL))
        self.lbl_cmd.setText(f"Perintah: {tel.active_command}")

        self.attitude.set_attitude(tel.roll_deg, tel.pitch_deg)
        if tel.roll_deg is None or tel.pitch_deg is None:
            self.val_roll.setText("N/A")
        else:
            self.val_roll.setText(f"{tel.roll_deg:+.1f}° / {tel.pitch_deg:+.1f}°")
        self.val_heading.setText(fmt(tel.heading_deg, "°", 0))
        self.val_depth.setText(fmt(tel.depth_m, " m", 2))
        self.val_batt.setText(fmt(tel.battery_v, " V", 1))
        self.cam.heading = tel.heading_deg

    def _update_ui_vision(self, vis: VisionResult):
        """Menerima frame dari GUI Controller"""
        self.cam.camera_connected = vis.camera_connected
        self.cam.video_fps = vis.fps
        self.cam.ai_fps = vis.ai_fps
        self.cam.ai_enabled = vis.ai_enabled

        frame = vis.annotated_frame
        if vis.camera_connected and frame is not None:
            h, w = frame.shape[:2]
            # Konversi OpenCV (BGR) ke PyQt (RGB); rgbSwapped() membuat salinan
            img = QImage(frame.data, w, h, frame.strides[0], QImage.Format_RGB888).rgbSwapped()
            self.cam.set_frame(img)
            self._last_frame = frame
            if self._writer is not None:
                if (w, h) != self._writer_size:
                    frame = cv2.resize(frame, self._writer_size)
                self._writer.write(frame)
        else:
            self.cam.update()

        if vis.detections:
            best = max(vis.detections, key=lambda d: d.confidence)
            bearing = best.center_offset[0] * CAMERA_HFOV_DEG / 2
            self.radar.set_target((bearing, best.label, best.confidence))
            self.lbl_target.setText(f"{best.label} {best.confidence:.0%}\narah {bearing:+.0f}°")
            self.lbl_target.setStyleSheet(f"color: {AMBER};")
        else:
            self.radar.set_target(None)
            self.lbl_target.setText("Tidak ada target")
            self.lbl_target.setStyleSheet(f"color: {DIM};")

    def _tick(self):
        # waktu misi
        elapsed = self._mission_acc + (time.monotonic() - self._mission_t0 if self._mission_running else 0)
        m, s = divmod(int(elapsed), 60)
        self.chip_time.set(f"{m:02d}:{s:02d}", AMBER if self._mission_running else GREEN)

        # kamera
        if self.cam.is_stale():
            self.st_cam.setText("PUTUS")
            self.st_cam.setStyleSheet(f"color: {RED};")
            self.cam.update()
        else:
            self.st_cam.setText(f"ONLINE {self.cam.video_fps:.0f} FPS")
            self.st_cam.setStyleSheet(f"color: {GREEN};")
        if self.cam.ai_enabled:
            self.st_ai.setText(f"ON {self.cam.ai_fps:.1f} FPS")
            self.st_ai.setStyleSheet(f"color: {GREEN};")
        else:
            self.st_ai.setText("OFF")
            self.st_ai.setStyleSheet(f"color: {AMBER};")

        # joystick
        name = getattr(self.ctrl, "joystick_name", None)
        if name:
            self.chip_joy.set("ON", GREEN)
            self.st_joy.setText(name[:22])
            self.st_joy.setStyleSheet(f"color: {GREEN};")
        else:
            self.chip_joy.set("OFF", AMBER)
            self.st_joy.setText("TIDAK ADA")
            self.st_joy.setStyleSheet(f"color: {AMBER};")

    # ================= WAKTU MISI =================
    def _toggle_timer(self):
        if self._mission_running:
            self._mission_acc += time.monotonic() - self._mission_t0
            self._mission_running = False
            self.btn_timer.setText("LANJUT")
            self.add_log("INFO", "Waktu misi dijeda")
        else:
            self._mission_t0 = time.monotonic()
            self._mission_running = True
            self.btn_timer.setText("JEDA")
            self.add_log("INFO", "Waktu misi berjalan")

    def _reset_timer(self):
        self._mission_running = False
        self._mission_acc = 0.0
        self.btn_timer.setText("MULAI")
        self.add_log("INFO", "Waktu misi direset")

    # ================= SNAPSHOT / REKAM =================
    def _snapshot(self):
        if cv2 is None or self._last_frame is None or self.cam.is_stale():
            self.add_log("WARN", "Snapshot gagal: belum ada gambar kamera")
            return
        os.makedirs(SAVE_DIR, exist_ok=True)
        path = os.path.join(SAVE_DIR, datetime.now().strftime("snapshot_%Y%m%d_%H%M%S.jpg"))
        if cv2.imwrite(path, self._last_frame):
            self.add_log("INFO", f"Snapshot disimpan: rekaman/{os.path.basename(path)}")
        else:
            self.add_log("ERROR", "Snapshot gagal disimpan")

    def _toggle_record(self):
        if self._writer is not None:
            self._stop_record()
            return
        if cv2 is None or self._last_frame is None:
            self.add_log("WARN", "Rekam gagal: belum ada gambar kamera")
            return
        os.makedirs(SAVE_DIR, exist_ok=True)
        h, w = self._last_frame.shape[:2]
        fps = max(5.0, min(30.0, self.cam.video_fps or 20.0))
        path = os.path.join(SAVE_DIR, datetime.now().strftime("video_%Y%m%d_%H%M%S.mp4"))
        writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
        if not writer.isOpened():
            self.add_log("ERROR", "Rekam gagal: file video tidak bisa dibuat")
            return
        self._writer, self._writer_size, self._rec_path = writer, (w, h), path
        self.cam.rec_start = time.monotonic()
        self.btn_rec.setText("STOP REKAM")
        style_button(self.btn_rec, RED, True)
        self.add_log("INFO", f"Mulai merekam: rekaman/{os.path.basename(path)}")

    def _stop_record(self):
        if self._writer is None:
            return
        self._writer.release()
        self._writer = None
        self.cam.rec_start = None
        self.btn_rec.setText("REKAM")
        style_button(self.btn_rec, GREEN, False)
        self.add_log("INFO", f"Rekaman disimpan: rekaman/{os.path.basename(self._rec_path)}")

    # ================= TUTUP =================
    def closeEvent(self, event):
        """Dipanggil saat jendela GUI ditutup"""
        self.joy_timer.stop()
        self.status_timer.stop()
        self.ui_timer.stop()
        self._stop_record()
        self.ctrl.shutdown()
        event.accept()
