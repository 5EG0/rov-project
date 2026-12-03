"""
Demo standalone untuk rov_gui.py -- tanpa backend, controller, kamera, maupun Pixhawk.

Cara pakai:
    1. Taruh file ini di folder yang SAMA dengan rov_gui.py
    2. pip install PyQt5 numpy
    3. python demo_gui.py
"""
import math
import sys
import time
import types
from dataclasses import dataclass, field
from enum import Enum

import numpy as np
from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtWidgets import QApplication


# ============================================================
# 1. Modul palsu: backend.communication
# ============================================================
class MoveDirection(Enum):
    MAJU = "maju"
    MUNDUR = "mundur"
    KIRI = "kiri"
    KANAN = "kanan"
    NAIK = "naik"
    TURUN = "turun"


class Mode(Enum):
    MANUAL = "MANUAL"


@dataclass
class ThrusterTelemetry:
    mode: Mode = Mode.MANUAL
    armed: bool = False
    active_command: str = "-"
    pwm_values: dict = field(default_factory=dict)
    x: float = 0.0
    y: float = 0.0
    depth: float = 0.0
    yaw: float = 0.0


@dataclass
class VisionResult:
    fps: float = 0.0
    frame_id: int = 0
    annotated_frame: object = None


backend_pkg = types.ModuleType("backend")
comm_mod = types.ModuleType("backend.communication")
comm_mod.MoveDirection = MoveDirection
comm_mod.ThrusterTelemetry = ThrusterTelemetry
comm_mod.VisionResult = VisionResult
backend_pkg.communication = comm_mod
sys.modules["backend"] = backend_pkg
sys.modules["backend.communication"] = comm_mod


# ============================================================
# 2. Controller palsu: gui.gui_controller
# ============================================================
class FakeController(QObject):
    sig_telemetry = pyqtSignal(object)
    sig_vision = pyqtSignal(object)
    sig_joystick = pyqtSignal(float, float, float)

    def __init__(self):
        super().__init__()
        self.armed = False
        self.t0 = time.time()
        self.tick = 0
        self.frame_id = 0
        self.last_frame_t = time.time()

    # --- dipanggil tombol GUI ---
    def arm_driver(self):
        self.armed = True
        print("[demo] arm_driver()")

    def disarm_driver(self):
        self.armed = False
        print("[demo] disarm_driver()")

    def send_emergency_stop(self):
        self.armed = False
        print("[demo] send_emergency_stop()")

    def shutdown(self):
        print("[demo] shutdown()")

    # --- dipanggil timer GUI 20 Hz: dipakai untuk menggerakkan simulasi ---
    def send_vector_move(self):
        self.tick += 1
        t = time.time() - self.t0

        # joystick simulasi: berputar melingkar + naik/turun
        jx = math.cos(t * 0.8) * 0.9 if self.armed else 0.0
        jy = math.sin(t * 0.8) * 0.9 if self.armed else 0.0
        jz = math.sin(t * 0.4) * 0.6 if self.armed else 0.0
        self.sig_joystick.emit(jx, jy, jz)

        # PWM thruster simulasi (0 saat disarmed)
        if self.armed:
            vals = [jy + jx, jy - jx, jz, -jz]
            pwm = {f"T{i + 1}": int(1500 + max(-1, min(1, v)) * 400)
                   for i, v in enumerate(vals)}
            cmd = "VECTOR"
        else:
            pwm = {f"T{i + 1}": 0 for i in range(4)}
            cmd = "-"

        self.sig_telemetry.emit(ThrusterTelemetry(
            mode=Mode.MANUAL,
            armed=self.armed,
            active_command=cmd,
            pwm_values=pwm,
            x=math.cos(t * 0.3) * 5,
            y=math.sin(t * 0.3) * 5,
            depth=2.0 + math.sin(t * 0.2),
            yaw=(t * 20) % 360,
        ))

        # frame kamera palsu ~10 FPS
        if self.tick % 2 == 0:
            self._emit_fake_frame(t)

    def _emit_fake_frame(self, t):
        h, w = 360, 640
        frame = np.zeros((h, w, 3), dtype=np.uint8)
        frame[:, :, 0] = np.linspace(40, 140, w, dtype=np.uint8)[None, :]   # B
        frame[:, :, 1] = np.linspace(20, 90, h, dtype=np.uint8)[:, None]    # G
        frame[:, :, 2] = 30                                                  # R
        # kotak bergerak (anggap hasil deteksi CV)
        bx = int((math.sin(t) * 0.4 + 0.5) * (w - 120))
        by = int((math.cos(t * 0.7) * 0.4 + 0.5) * (h - 90))
        frame[by:by + 90, bx:bx + 120, :] = (0, 255, 136)
        frame[by:by + 4, bx:bx + 120, :] = (255, 255, 255)

        now = time.time()
        fps = 1.0 / max(1e-3, now - self.last_frame_t)
        self.last_frame_t = now
        self.frame_id += 1
        self.sig_vision.emit(VisionResult(fps=fps, frame_id=self.frame_id,
                                          annotated_frame=np.ascontiguousarray(frame)))


gui_pkg = types.ModuleType("gui")
ctrl_mod = types.ModuleType("gui.gui_controller")
ctrl_mod.GUIController = FakeController
gui_pkg.gui_controller = ctrl_mod
sys.modules["gui"] = gui_pkg
sys.modules["gui.gui_controller"] = ctrl_mod


# ============================================================
# 3. Jalankan GUI asli (rov_gui.py)
# ============================================================
if __name__ == "__main__":
    from rov_gui1 import ROVMainWindow

    app = QApplication(sys.argv)
    win = ROVMainWindow(FakeController())
    win.show()
    print("Demo berjalan. Klik ARM untuk melihat simulasi thruster & joystick.")
    sys.exit(app.exec_())