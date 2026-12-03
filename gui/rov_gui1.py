import os
import sys
import time

sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from PyQt5.QtCore import QObject, QPointF, QRectF, Qt, QTimer, pyqtSignal  # type: ignore[import-not-found]
from PyQt5.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap  # type: ignore[import-not-found]
from PyQt5.QtWidgets import (  # type: ignore[import-not-found]
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from backend.communication import ThrusterTelemetry, VisionResult
from gui.gui_controller import GUIController

PWM_NEUTRAL = 1500
PWM_RANGE = 400  # 1500 +/- 400 -> +/-100 %
THRUSTER_NAMES = ("T1", "T2", "T3", "T4")


# ============================================================
# Widget kecil: bar kecepatan thruster (nol di tengah)
# ============================================================
class CenterBar(QWidget):
    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.percent = 0.0
        self.peak = 0.0
        self.setMinimumHeight(34)

    def set_percent(self, p: float):
        self.percent = max(-100.0, min(100.0, p))
        if abs(self.percent) > abs(self.peak):
            self.peak = self.percent
        self.update()

    def reset(self):
        self.percent = 0.0
        self.peak = 0.0
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        label_w = 34
        bar = QRectF(label_w, 6, w - label_w - 70, h - 12)
        mid = bar.center().x()

        p.setPen(QColor("#e0e0e0"))
        p.setFont(QFont("Consolas", 10, QFont.Bold))
        p.drawText(QRectF(0, 0, label_w, h), Qt.AlignVCenter | Qt.AlignLeft, self.name)

        p.setPen(QPen(QColor("#2d3748"), 1))
        p.setBrush(QColor("#10131a"))
        p.drawRoundedRect(bar, 4, 4)

        half = bar.width() / 2
        fill_w = half * abs(self.percent) / 100.0
        color = QColor("#00ff88") if self.percent >= 0 else QColor("#f59e0b")
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        if self.percent >= 0:
            p.drawRect(QRectF(mid, bar.top() + 2, fill_w, bar.height() - 4))
        else:
            p.drawRect(QRectF(mid - fill_w, bar.top() + 2, fill_w, bar.height() - 4))

        # garis tengah + penanda peak
        p.setPen(QPen(QColor("#94a3b8"), 1))
        p.drawLine(QPointF(mid, bar.top()), QPointF(mid, bar.bottom()))
        px = mid + half * self.peak / 100.0
        p.setPen(QPen(QColor("#ff4757"), 2))
        p.drawLine(QPointF(px, bar.top()), QPointF(px, bar.bottom()))

        p.setPen(QColor("#e0e0e0"))
        p.setFont(QFont("Consolas", 10))
        p.drawText(QRectF(bar.right() + 6, 0, 64, h), Qt.AlignVCenter | Qt.AlignLeft,
                   f"{self.percent:+.0f}%")


# ============================================================
# Widget: penunjuk arah joystick (X/Y + bar Z)
# ============================================================
class JoystickIndicator(QWidget):
    def __init__(self):
        super().__init__()
        self.x = 0.0  # kanan (+) / kiri (-)
        self.y = 0.0  # maju (+) / mundur (-)
        self.z = 0.0  # naik (+) / turun (-)
        self.setMinimumSize(200, 200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_vector(self, x: float, y: float, z: float = 0.0):
        self.x = max(-1.0, min(1.0, x))
        self.y = max(-1.0, min(1.0, y))
        self.z = max(-1.0, min(1.0, z))
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        zone_w = 30
        side = min(w - zone_w - 20, h - 30)
        cx = (w - zone_w) / 2
        cy = h / 2
        r = side / 2

        # lingkaran + crosshair
        p.setPen(QPen(QColor("#2d3748"), 2))
        p.setBrush(QColor("#10131a"))
        p.drawEllipse(QPointF(cx, cy), r, r)
        p.drawLine(QPointF(cx - r, cy), QPointF(cx + r, cy))
        p.drawLine(QPointF(cx, cy - r), QPointF(cx, cy + r))

        p.setPen(QColor("#94a3b8"))
        p.setFont(QFont("Segoe UI", 8))
        p.drawText(QRectF(cx - 30, cy - r - 16, 60, 14), Qt.AlignCenter, "MAJU")
        p.drawText(QRectF(cx - 30, cy + r + 2, 60, 14), Qt.AlignCenter, "MUNDUR")
        p.drawText(QRectF(cx - r - 34, cy - 7, 32, 14), Qt.AlignCenter, "KIRI")
        p.drawText(QRectF(cx + r + 2, cy - 7, 36, 14), Qt.AlignCenter, "KANAN")

        # titik joystick
        dot = QPointF(cx + self.x * r, cy - self.y * r)
        active = abs(self.x) > 0.02 or abs(self.y) > 0.02
        p.setPen(QPen(QColor("#00d4ff"), 2))
        if active:
            p.drawLine(QPointF(cx, cy), dot)
        p.setBrush(QColor("#00ff88") if active else QColor("#4a5568"))
        p.drawEllipse(dot, 9, 9)

        # bar vertikal Z (naik/turun)
        bx = w - zone_w + 6
        bar = QRectF(bx, cy - r, 16, 2 * r)
        p.setPen(QPen(QColor("#2d3748"), 1))
        p.setBrush(QColor("#10131a"))
        p.drawRoundedRect(bar, 4, 4)
        fill = r * abs(self.z)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#00d4ff"))
        if self.z >= 0:
            p.drawRect(QRectF(bx + 2, cy - fill, 12, fill))
        else:
            p.drawRect(QRectF(bx + 2, cy, 12, fill))
        p.setPen(QColor("#94a3b8"))
        p.drawText(QRectF(bx - 10, cy - r - 16, 36, 14), Qt.AlignCenter, "NAIK")
        p.drawText(QRectF(bx - 12, cy + r + 2, 40, 14), Qt.AlignCenter, "TURUN")


# ============================================================
# Redirect print() ke panel terminal
# ============================================================
class StreamRedirect(QObject):
    sig_text = pyqtSignal(str)

    def __init__(self, original):
        super().__init__()
        self.original = original

    def write(self, text):
        if self.original is not None:
            self.original.write(text)
        if text.strip():
            self.sig_text.emit(text.rstrip())

    def flush(self):
        if self.original is not None:
            self.original.flush()


# ============================================================
# Window utama
# ============================================================
class ROVMainWindow(QMainWindow):
    def __init__(self, controller: GUIController):
        super().__init__()
        self.ctrl = controller
        self.setWindowTitle("ROV Dashboard (Direct MAVProxy)")
        self.setMinimumSize(1200, 700)

        self._apply_style()
        self._build_ui()

        # Signal dari controller (thread-safe)
        self.ctrl.sig_telemetry.connect(self._update_ui_telemetry)
        self.ctrl.sig_vision.connect(self._update_ui_vision)
        # Opsional: kalau controller punya signal joystick (x, y, z) -> indikator
        if hasattr(self.ctrl, "sig_joystick"):
            self.ctrl.sig_joystick.connect(self.joy_indicator.set_vector)

        # print() ke terminal panel
        self._redirect = StreamRedirect(sys.stdout)
        self._redirect.sig_text.connect(self.log)
        sys.stdout = self._redirect

        # Timer joystick analog kontinu (20 Hz)
        self.joy_timer = QTimer(self)
        self.joy_timer.timeout.connect(self.ctrl.send_vector_move)
        self.joy_timer.start(50)

        self.log("Dashboard siap.")

    # ---------------- style ----------------
    def _apply_style(self):
        self.setStyleSheet("""
            QMainWindow { background-color: #1a1d23; }
            QLabel { color: #e0e0e0; }
            QGroupBox {
                color: #00d4ff;
                border: 1px solid #2d3748;
                border-radius: 8px;
                margin-top: 10px;
                font-weight: bold;
            }
            QGroupBox::title {
                subcontrol-origin: margin;
                left: 10px;
                padding: 0 5px;
            }
            QPushButton {
                background-color: #2d3748;
                color: white;
                border: 1px solid #4a5568;
                border-radius: 6px;
                padding: 8px;
                font-weight: bold;
            }
            QPushButton:hover { background-color: #3a4558; }
            QPushButton:pressed { background-color: #00d4ff; color: black; }
            QPlainTextEdit {
                background-color: #0b0d11;
                color: #00ff88;
                border: 1px solid #2d3748;
                border-radius: 6px;
                font-family: Consolas;
                font-size: 10pt;
            }
        """)

    # ---------------- layout ----------------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        grid = QGridLayout(central)
        grid.setSpacing(10)
        grid.setColumnStretch(0, 2)
        grid.setColumnStretch(1, 4)
        grid.setColumnStretch(2, 2)
        grid.setRowStretch(0, 3)
        grid.setRowStretch(1, 2)

        grid.addWidget(self._build_coord_panel(),    0, 0)  # kiri atas
        grid.addWidget(self._build_camera_panel(),   0, 1)  # tengah atas
        grid.addWidget(self._build_thruster_panel(), 0, 2)  # kanan atas
        grid.addWidget(self._build_terminal_panel(), 1, 0)  # kiri bawah
        grid.addWidget(self._build_status_panel(),   1, 1)  # tengah bawah
        grid.addWidget(self._build_joystick_panel(), 1, 2)  # kanan bawah

    def _build_coord_panel(self) -> QGroupBox:
        box = QGroupBox("Koordinat")
        lay = QVBoxLayout(box)
        self.coord_labels = {}
        for key, text in (("x", "X"), ("y", "Y"), ("depth", "Depth"), ("yaw", "Yaw")):
            lbl = QLabel(f"{text}: -")
            lbl.setStyleSheet("font-family: Consolas; font-size: 13pt; color: #00ff88;")
            lay.addWidget(lbl)
            self.coord_labels[key] = (text, lbl)
        lay.addStretch()
        return box

    def _build_camera_panel(self) -> QGroupBox:
        box = QGroupBox("Kamera")
        lay = QVBoxLayout(box)
        self.lbl_camera = QLabel("Menunggu Stream Kamera...")
        self.lbl_camera.setAlignment(Qt.AlignCenter)
        self.lbl_camera.setStyleSheet(
            "background: black; color: gray; font-size: 16pt; border-radius: 6px;")
        self.lbl_camera.setMinimumSize(480, 300)
        self.lbl_camera.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        lay.addWidget(self.lbl_camera, 1)

        self.lbl_fps = QLabel("FPS: 0.0")
        self.lbl_fps.setStyleSheet("color: #00ff88; font-family: Consolas;")
        lay.addWidget(self.lbl_fps)
        return box

    def _build_thruster_panel(self) -> QGroupBox:
        box = QGroupBox("Kecepatan Thruster")
        lay = QVBoxLayout(box)

        top = QHBoxLayout()
        top.addStretch()
        btn_reset = QPushButton("reset")
        btn_reset.setFixedWidth(70)
        btn_reset.clicked.connect(self._reset_thrusters)
        top.addWidget(btn_reset)
        lay.addLayout(top)

        self.thruster_bars = []
        for name in THRUSTER_NAMES:
            bar = CenterBar(name)
            self.thruster_bars.append(bar)
            lay.addWidget(bar)
        lay.addStretch()
        return box

    def _build_terminal_panel(self) -> QGroupBox:
        box = QGroupBox("Terminal Output")
        lay = QVBoxLayout(box)
        self.terminal = QPlainTextEdit()
        self.terminal.setReadOnly(True)
        self.terminal.setMaximumBlockCount(500)
        lay.addWidget(self.terminal)
        return box

    def _build_status_panel(self) -> QGroupBox:
        box = QGroupBox("Status")
        lay = QVBoxLayout(box)

        btns = QHBoxLayout()
        self.btn_arm = QPushButton("🔓 ARM")
        self.btn_arm.setStyleSheet("background-color: #27ae60; color: white; font-size: 14pt;")
        self.btn_disarm = QPushButton("🔒 DISARM")
        self.btn_disarm.setStyleSheet("background-color: #7f8c8d; color: white; font-size: 14pt;")
        self.btn_stop = QPushButton("⏹ EMERGENCY STOP")
        self.btn_stop.setStyleSheet("background-color: #c0392b; color: white; font-size: 14pt;")

        self.btn_arm.clicked.connect(self._on_arm)
        self.btn_disarm.clicked.connect(self._on_disarm)
        self.btn_stop.clicked.connect(self._on_stop)
        for b in (self.btn_arm, self.btn_disarm, self.btn_stop):
            b.setMinimumHeight(48)
            btns.addWidget(b)
        lay.addLayout(btns)

        self.lbl_armed = QLabel("Status: DISARMED")
        self.lbl_mode = QLabel("Mode: -")
        self.lbl_cmd = QLabel("Perintah: -")
        self.lbl_pwm = QLabel("PWM: -")
        for lbl in (self.lbl_armed, self.lbl_mode, self.lbl_cmd, self.lbl_pwm):
            lbl.setStyleSheet("font-family: Consolas; font-size: 12pt; color: #00ff88;")
            lay.addWidget(lbl)
        lay.addStretch()
        return box

    def _build_joystick_panel(self) -> QGroupBox:
        box = QGroupBox("Arah Joystick")
        lay = QVBoxLayout(box)
        self.joy_indicator = JoystickIndicator()
        lay.addWidget(self.joy_indicator)
        return box

    # ---------------- aksi tombol ----------------
    def _on_arm(self):
        self.log("ARM dikirim.")
        self.ctrl.arm_driver()

    def _on_disarm(self):
        self.log("DISARM dikirim.")
        self.ctrl.disarm_driver()
        self.joy_indicator.set_vector(0, 0, 0)

    def _on_stop(self):
        self.log("!!! EMERGENCY STOP !!!")
        self.ctrl.send_emergency_stop()
        self.joy_indicator.set_vector(0, 0, 0)

    def _reset_thrusters(self):
        for bar in self.thruster_bars:
            bar.reset()
        self.log("Tampilan thruster di-reset.")

    # ---------------- public helper ----------------
    def log(self, text: str):
        stamp = time.strftime("%H:%M:%S")
        self.terminal.appendPlainText(f"[{stamp}] {text}")

    def update_coordinates(self, x=None, y=None, depth=None, yaw=None):
        values = {"x": x, "y": y, "depth": depth, "yaw": yaw}
        for key, val in values.items():
            if val is None:
                continue
            name, lbl = self.coord_labels[key]
            lbl.setText(f"{name}: {val:.2f}")

    # ---------------- update dari controller ----------------
    def _update_ui_telemetry(self, tel: ThrusterTelemetry):
        self.lbl_mode.setText(f"Mode: {tel.mode.value}")

        if tel.armed:
            self.lbl_armed.setText("Status: ARMED")
            self.lbl_armed.setStyleSheet(
                "color: #ff4757; font-weight: bold; font-family: Consolas; font-size: 12pt;")
        else:
            self.lbl_armed.setText("Status: DISARMED")
            self.lbl_armed.setStyleSheet(
                "color: #00ff88; font-family: Consolas; font-size: 12pt;")

        self.lbl_cmd.setText(f"Perintah: {tel.active_command}")
        self.lbl_pwm.setText("PWM: " + " | ".join(f"{k}:{v}" for k, v in tel.pwm_values.items()))

        # Kecepatan tiap thruster (PWM -> persen, nol di 1500)
        for bar, pwm in zip(self.thruster_bars, list(tel.pwm_values.values())[:4]):
            bar.set_percent(0.0 if pwm == 0 else (pwm - PWM_NEUTRAL) / PWM_RANGE * 100.0)

        # Koordinat, jika telemetry menyediakannya
        self.update_coordinates(
            x=getattr(tel, "x", None),
            y=getattr(tel, "y", None),
            depth=getattr(tel, "depth", None),
            yaw=getattr(tel, "yaw", None),
        )

    def _update_ui_vision(self, vis: VisionResult):
        self.lbl_fps.setText(f"FPS: {vis.fps:.1f} (Frame ID: {vis.frame_id})")
        if vis.annotated_frame is not None:
            frame = vis.annotated_frame
            h, w, ch = frame.shape
            img = QImage(frame.data, w, h, ch * w, QImage.Format_RGB888).rgbSwapped()
            self.lbl_camera.setPixmap(QPixmap.fromImage(img).scaled(
                self.lbl_camera.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def closeEvent(self, event):
        self.joy_timer.stop()
        sys.stdout = self._redirect.original
        self.ctrl.shutdown()
        event.accept()