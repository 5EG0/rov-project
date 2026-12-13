"""
test_gui.py - Tes GUI + controller + driver SIMULASI (tanpa Pixhawk, tanpa kamera).
Jalankan: python test_gui.py
Joystick asli tetap bisa dipakai. Tidak ada perintah yang dikirim ke Pixhawk.
"""
import math
import os
import sys
import threading
import time

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

import cv2
import numpy as np
from PyQt5.QtWidgets import QApplication

from backend.communication import DetectedObject, ROVCommunicationHub, VisionResult
from gui.gui_controller import GUIController
from gui.rov_gui import ROVMainWindow
from thruster_control.driver import ThrusterDriver
from thruster_control.movement import MovementController


# =====================================================================
# DUMMY VISION: video palsu dengan "payload" yang bergerak
# =====================================================================
class DummyVision:
    def __init__(self, hub: ROVCommunicationHub):
        self.hub = hub
        self.running = False

    def start(self):
        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()
        print("[TEST] Dummy Vision berjalan.")

    def _loop(self):
        frame_id = 0
        while self.running:
            frame = np.full((480, 640, 3), (18, 30, 12), dtype=np.uint8)
            cx = int(320 + 180 * math.sin(frame_id * 0.03))
            cy = int(250 + 60 * math.cos(frame_id * 0.05))
            cv2.circle(frame, (cx, cy), 40, (40, 140, 220), -1)
            x, y, w, h = cx - 48, cy - 48, 96, 96
            cv2.rectangle(frame, (x, y), (x + w, y + h), (71, 194, 255), 2)
            cv2.putText(frame, "Payload-Project 0.87", (x, y - 8),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, (71, 194, 255), 2)
            cv2.putText(frame, "DUMMY CAMERA", (240, 460),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (120, 200, 160), 1)
            det = DetectedObject("Payload-Project", 0.87, (x, y, w, h),
                                 ((cx - 320) / 320, (cy - 240) / 240))
            self.hub.publish_vision_result(VisionResult(
                frame_id=frame_id, fps=30.0, camera_connected=True, detections=[det],
                annotated_frame=frame, ai_fps=12.0, ai_enabled=True))
            frame_id += 1
            time.sleep(0.033)  # ~30 FPS

    def stop(self):
        self.running = False


def run(fake_sensors: bool = False):
    print("=== MEMULAI TES TAMPILAN GUI ROV (SIMULASI) ===")
    hub = ROVCommunicationHub()

    # Driver simulasi: tidak butuh Pixhawk
    drv = ThrusterDriver(simulate=True)
    drv.connect()
    if fake_sensors:
        t0 = time.monotonic()

        def fake():
            t = time.monotonic() - t0
            return {"roll_deg": 8 * math.sin(t * 0.7), "pitch_deg": 4 * math.sin(t * 0.4),
                    "heading_deg": (47 + 20 * math.sin(t * 0.2)) % 360,
                    "battery_v": 15.8, "depth_m": None}
        drv.get_sensors = fake

    mover = MovementController(drv)
    hub.register_movement_controller(mover)

    vision = DummyVision(hub)
    vision.start()

    app = QApplication(sys.argv)
    gui_controller = GUIController(hub, drv)
    window = ROVMainWindow(gui_controller)
    window.show()

    exit_code = app.exec_()

    vision.stop()
    drv.disconnect()
    sys.exit(exit_code)


if __name__ == "__main__":
    run(fake_sensors=False)
