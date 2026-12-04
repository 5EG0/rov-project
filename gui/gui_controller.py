import os
import sys

from PyQt5.QtCore import QObject, pyqtSignal  # pyright: ignore[reportMissingImports]

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from backend.communication import (
    MotionCommand,
    MoveDirection,
    ROVCommunicationHub,
    ThrusterTelemetry,
    VisionResult,
)
from gui.rov_joystick import JoystickThread


class GUIController(QObject):
    # Signal ini WAJIB ada agar GUI (rov_gui.py) bisa menerima data dengan aman
    sig_telemetry = pyqtSignal(object) 
    sig_vision    = pyqtSignal(object)

    def __init__(self, hub: ROVCommunicationHub, driver=None):
        super().__init__()
        self.hub = hub
        self.driver = driver  # Referensi ke driver (Seto) untuk kontrol ARM/DISARM
        
        # 1. Daftar (Subscribe) ke Hub komunikasi
        self.hub.subscribe_telemetry(self._handle_telemetry_from_hub)
        self.hub.subscribe_vision(self._handle_vision_from_hub)

        # 2. Siapkan Joystick
        self.last_joy_axes = (0.0, 0.0, 0.0) # (surge, yaw, heave)
        self.joy_thread = JoystickThread(
            on_axes_callback=self._handle_joystick_axes,
            on_button_callback=self._handle_joystick_buttons
        )
        self.joy_thread.start()

    # =================================================================
    # 1. FUNGSI YANG DIPANGGIL OLEH TOMBOL GUI (rov_gui.py)
    # =================================================================
    def send_discrete_move(self, direction: MoveDirection, speed: float = 0.5):
        """Dipanggil saat tombol panah (MAJU, KIRI, dll) diklik"""
        cmd = MotionCommand(direction=direction, speed=speed)
        self.hub.send_motion_command(cmd)

    def send_vector_move(self):
        """Dipanggil oleh QTimer GUI setiap 50ms untuk kontrol analog joystick"""
        surge, yaw, heave = self.last_joy_axes
        
        # Hanya kirim perintah jika joystick digerakkan melewati deadzone (5%)
        if abs(surge) > 0.05 or abs(yaw) > 0.05 or abs(heave) > 0.05:
            cmd = MotionCommand(
                direction=MoveDirection.VECTOR, 
                surge=surge, 
                yaw=yaw, 
                heave=heave
            )
            self.hub.send_motion_command(cmd)

    def send_emergency_stop(self):
        """Dipanggil saat tombol STOP DARURAT diklik"""
        self.hub.trigger_emergency_stop()
        if self.driver:
            self.driver.disarm()

    def arm_driver(self):
        """Dipanggil saat tombol ARM diklik"""
        print("[GUI Controller] Perintah ARM dikirim ke Pixhawk...")
        if self.driver:
            self.driver.arm()
        else:
            print("[ERROR] Driver belum terpasang!")

    def disarm_driver(self):
        """Dipanggil saat tombol DISARM diklik"""
        print("[GUI Controller] Perintah DISARM dikirim ke Pixhawk...")
        if self.driver:
            self.driver.disarm()
        self.hub.trigger_emergency_stop()

    def poll_status(self):
        """Dipanggil QTimer GUI: perbarui status ARM asli dari Pixhawk ke layar."""
        if not self.driver:
            return
        tel = self.hub.get_latest_telemetry()
        tel.armed = self.driver.is_armed()
        self.sig_telemetry.emit(tel)

    # =================================================================
    # 2. FUNGSI PENERIMA DATA DARI HUB (Diteruskan ke GUI)
    # =================================================================
    def _handle_telemetry_from_hub(self, tel: ThrusterTelemetry):
        # Mengirim sinyal agar UI ter-update (Aman dari error thread)
        self.sig_telemetry.emit(tel)

    def _handle_vision_from_hub(self, vis: VisionResult):
        # Mengirim sinyal agar UI ter-update
        self.sig_vision.emit(vis)

    # =================================================================
    # 3. CALLBACK DARI JOYSTICK
    # =================================================================
    def _handle_joystick_axes(self, surge, yaw, heave):
        # Simpan nilai terbaru (nanti dikirim oleh QTimer di GUI)
        self.last_joy_axes = (surge, yaw, heave)

    def _handle_joystick_buttons(self, btn_idx, pressed):
        if not pressed:
            return
            
        # Mapping tombol Xbox/PS (0=A, 1=B, 2=X, 3=Y, 7=Start, 6=Back)
        if btn_idx == 1:    # Tombol B = Emergency Stop
            self.send_emergency_stop()
        elif btn_idx == 7:  # Tombol Start = ARM
            self.arm_driver()
        elif btn_idx == 6:  # Tombol Back = DISARM
            self.disarm_driver()
        elif btn_idx == 0:  # Tombol A = Maju sebentar
            self.send_discrete_move(MoveDirection.MAJU, 0.5)

    # =================================================================
    # 4. CLEANUP
    # =================================================================
    def shutdown(self):
        """Dipanggil saat GUI ditutup"""
        self.joy_thread.stop()
        print("[GUI Controller] Ditutup.")