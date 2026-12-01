import sys, os
import time
import threading
import numpy as np
import cv2
from PyQt5.QtWidgets import QApplication

# Import semua modul
from backend.communication import ROVCommunicationHub, VisionResult
from thruster-control.driver import ThrusterDriver
from thruster-control.movement import MovementController
from gui.gui_controller import GUIController
from gui.rov_gui import ROVMainWindow

# =====================================================================
# DUMMY VISION: Membuat video palsu (warna bergerak) untuk tes GUI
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
            # Buat gambar hitam 640x480
            frame = np.zeros((480, 640, 3), dtype=np.uint8)
            
            # Tambahkan teks berjalan
            text = f"DUMMY CAMERA - Frame {frame_id}"
            cv2.putText(frame, text, (50, 240), 
                        cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 0), 2)
            
            # Gambar kotak-kotak deteksi palsu (seperti hasil YOLO)
            cv2.rectangle(frame, (200, 150), (400, 350), (0, 0, 255), 2)
            cv2.putText(frame, "Target (99%)", (200, 140), 
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)

            res = VisionResult(
                frame_id=frame_id,
                fps=30.0,
                camera_connected=True,
                annotated_frame=frame
            )
            self.hub.publish_vision_result(res)
            
            frame_id += 1
            time.sleep(0.033) # ~30 FPS

    def stop(self):
        self.running = False

# =====================================================================
# MAIN TEST
# =====================================================================
if __name__ == "__main__":
    print("=== MEMULAI TES TAMPILAN GUI ROV ===")
    
    # 1. Inisialisasi Hub
    hub = ROVCommunicationHub()

    # 2. Setup Driver (Simulasi = True, jadi tidak butuh Pixhawk)
    # Kamu bisa coba ganti simulate=True menjadi False untuk tes koneksi nyata
    drv = ThrusterDriver(simulate=True)
    drv.connect()
    drv.arm()
    
    mover = MovementController(drv)
    hub.register_movement_controller(mover)

    # 3. Setup Computer Vision Palsu
    vision = DummyVision(hub)
    vision.start()

    # 4. Jalankan GUI
    app = QApplication(sys.argv)
    
    gui_controller = GUIController(hub)
    window = ROVMainWindow(gui_controller)
    window.show()

    exit_code = app.exec_()

    # 5. Cleanup saat jendela ditutup
    vision.stop()
    drv.disarm()
    sys.exit(exit_code)