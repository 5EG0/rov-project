import sys, os
sys.path.append(os.path.join(os.path.dirname(__file__), '.'))

import time
import numpy as np
import cv2
from PyQt5.QtWidgets import QApplication
from PyQt5.QtCore import QObject, pyqtSignal, QTimer

# Import dari kontrak komunikasi (pastikan file backend/communication.py ada)
from backend.communication import ThrusterTelemetry, VisionResult, MoveDirection, THRUSTER_IDS

# Import Tampilan GUI yang kamu buat
from gui.rov_gui import ROVMainWindow

# =====================================================================
# DUMMY CONTROLLER: Pengganti gui_controller.py asli
# =====================================================================
class DummyController(QObject):
    # Sinyal ini wajib ada karena rov_gui.py menunggunya
    sig_telemetry = pyqtSignal(object)
    sig_vision    = pyqtSignal(object)

    def __init__(self):
        super().__init__()
        self.frame_id = 0
        
        # Timer untuk menghasilkan video dan telemetri palsu
        self.timer = QTimer()
        self.timer.timeout.connect(self._generate_fake_data)
        self.timer.start(100)  # 10 FPS (cukup untuk tes UI)

    def send_discrete_move(self, direction: MoveDirection, speed: float):
        print(f"[UI TEST] Tombol diklik: {direction.value} (Speed: {speed})")
        # Buat telemetri palsu seolah-olah perintah diterima
        tel = ThrusterTelemetry(
            armed=True, 
            active_command=direction.value,
            pwm_values={k: 1600 for k in THRUSTER_IDS} # Pura-pura PWM naik
        )
        self.sig_telemetry.emit(tel)

    def send_emergency_stop(self):
        print("[UI TEST] EMERGENCY STOP DITEKAN!")
        tel = ThrusterTelemetry(
            armed=False, 
            active_command="STOP",
            pwm_values={k: 1500 for k in THRUSTER_IDS} # Kembali netral
        )
        self.sig_telemetry.emit(tel)

    def send_vector_move(self):
        # Diabaikan karena kita tidak pakai joystick di tes UI ini
        pass

    def shutdown(self):
        self.timer.stop()
        print("Aplikasi ditutup.")

    def _generate_fake_data(self):
        # --- 1. Buat Gambar Kamera Palsu ---
        frame = np.zeros((480, 640, 3), dtype=np.uint8)
        # Gambar kotak bergerak
        cx = int(320 + 150 * np.sin(self.frame_id * 0.1))
        cy = int(240 + 100 * np.cos(self.frame_id * 0.1))
        cv2.rectangle(frame, (cx-50, cy-50), (cx+50, cy+50), (0, 255, 0), 2)
        
        cv2.putText(frame, "MODE TES TAMPILAN (TANPA KONEKSI)", (50, 50), 
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
        
        vis = VisionResult(
            frame_id=self.frame_id,
            fps=30.0,
            annotated_frame=frame
        )
        self.sig_vision.emit(vis)
        
        # --- 2. Update Telemetri Awal ---
        if self.frame_id == 0:
            tel = ThrusterTelemetry(
                armed=False, 
                active_command="STOP",
                pwm_values={k: 1500 for k in THRUSTER_IDS}
            )
            self.sig_telemetry.emit(tel)
            
        self.frame_id += 1

# =====================================================================
# JALANKAN
# =====================================================================
if __name__ == "__main__":
    app = QApplication(sys.argv)
    
    # 1. Buat Controller Palsu
    dummy_ctrl = DummyController()
    
    # 2. Masukkan ke dalam GUI yang kamu kirim
    window = ROVMainWindow(dummy_ctrl)
    window.show()
    
    # 3. Jalankan
    sys.exit(app.exec_())