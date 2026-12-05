import copy
import os
import sys
import threading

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

# Mapping tombol sama dengan intern.py (cek nomornya di joy_test.py)
BTN_SOFT_STOP = 0
BTN_ESTOP = 2
BTN_ARM = 3
BTN_PWR_DOWN = 4
BTN_PWR_UP = 5
BTN_DISARM = 6

START_GAIN = 20    # % tenaga awal
GAIN_STEP = 5
DISCRETE_SPEED = 0.5   # tenaga tombol gerak di layar (sama seperti sebelumnya)
CENTER_EPS = 0.05


class GUIController(QObject):
    # Signal ini WAJIB ada agar GUI (rov_gui.py) bisa menerima data dengan aman
    sig_telemetry = pyqtSignal(object)
    sig_vision    = pyqtSignal(object)
    sig_log       = pyqtSignal(str, str)    # (level, teks): INFO / WARN / ERROR

    def __init__(self, hub: ROVCommunicationHub, driver=None):
        super().__init__()
        self.hub = hub
        self.driver = driver  # Referensi ke driver (Seto) untuk kontrol ARM/DISARM
        self.joystick_name = None
        self._held = None          # tombol gerak di layar yang sedang ditahan
        self._reconnecting = False

        # 1. Daftar (Subscribe) ke Hub komunikasi
        self.hub.subscribe_telemetry(self._handle_telemetry_from_hub)
        self.hub.subscribe_vision(self._handle_vision_from_hub)

        # Tenaga awal kecil seperti intern.py
        if self.driver:
            self.driver.change_gain(-100)
            self.driver.change_gain(START_GAIN)

        # 2. Siapkan Joystick
        self._joy_moving = False
        self._soft_stop = False
        self.last_joy_axes = (0.0, 0.0, 0.0, 0.0) # (surge, yaw, heave, roll)
        self.joy_thread = JoystickThread(
            on_axes_callback=self._handle_joystick_axes,
            on_button_callback=self._handle_joystick_buttons,
            on_status_callback=self._handle_joystick_status,
        )
        self.joy_thread.start()

    def log(self, level: str, text: str):
        print(f"[{level}] {text}")
        self.sig_log.emit(level, text)

    # =================================================================
    # 1. FUNGSI YANG DIPANGGIL OLEH TOMBOL GUI (rov_gui.py)
    # =================================================================
    def send_discrete_move(self, direction: MoveDirection, speed: float = DISCRETE_SPEED):
        """Kirim satu perintah gerak diskrit (MAJU, KIRI, dll)."""
        cmd = MotionCommand(direction=direction, speed=speed)
        self.hub.send_motion_command(cmd)

    def press_move(self, direction: MoveDirection, speed: float = DISCRETE_SPEED):
        """Tombol gerak ditekan: bergerak selama tombol ditahan."""
        self._held = (direction, speed)
        self.send_discrete_move(direction, speed)

    def release_move(self):
        """Tombol gerak dilepas: turun pelan ke netral."""
        if self._held:
            self._held = None
            self._send_vector(0.0, 0.0, 0.0)

    def send_vector_move(self):
        """Dipanggil oleh QTimer GUI setiap 50ms untuk kontrol analog joystick"""
        # Tombol layar yang ditahan dikirim ulang terus supaya tidak kena failsafe 1 detik
        if self._held:
            self.send_discrete_move(*self._held)
            self._joy_moving = False
            return

        surge, yaw, heave, roll = self.last_joy_axes
        moving = any(abs(v) > CENTER_EPS for v in (surge, yaw, heave, roll))

        # Setelah berhenti pelan / ARM, stick harus kembali ke tengah dulu
        if self._soft_stop:
            if not moving:
                self._soft_stop = False
            surge, yaw, heave, roll, moving = 0.0, 0.0, 0.0, 0.0, False

        # Kirim juga satu kali saat stick dilepas, supaya motor segera melambat ke netral
        if moving or self._joy_moving:
            if not moving:
                surge, yaw, heave, roll = 0.0, 0.0, 0.0, 0.0
            self._send_vector(surge, yaw, heave, roll)
        self._joy_moving = moving

    def _send_vector(self, surge, yaw, heave, roll=0.0):
        self.hub.send_motion_command(MotionCommand(
            direction=MoveDirection.VECTOR, surge=surge, yaw=yaw, heave=heave, roll=roll))

    def inputs_centered(self) -> bool:
        """True kalau tidak ada stick yang didorong dan tidak ada tombol gerak yang ditahan."""
        return self._held is None and all(abs(v) <= CENTER_EPS for v in self.last_joy_axes)

    def soft_stop(self):
        """Turun pelan ke netral (lewat ramp di driver)."""
        self._held = None
        self._soft_stop = True
        self._joy_moving = False
        self._send_vector(0.0, 0.0, 0.0)
        self.log("INFO", "Stop pelan")

    def send_emergency_stop(self):
        """Dipanggil saat tombol STOP DARURAT diklik"""
        self._held = None
        self.hub.trigger_emergency_stop()
        if self.driver:
            self.driver.disarm()
        self.log("ERROR", "STOP DARURAT: motor netral + DISARM")

    def toggle_kill_total(self) -> bool:
        """MATI TOTAL: klik pertama mengunci semua motor mati, klik berikutnya RESET.
        Mengembalikan True kalau sekarang dalam keadaan MATI TOTAL."""
        if not self.driver or not hasattr(self.driver, "kill_total"):
            self.log("ERROR", "MATI TOTAL tidak tersedia: driver belum terpasang")
            return False
        if self.driver.is_killed():
            self.driver.reset_kill()
            self._soft_stop = True
            self.log("WARN", "MATI TOTAL di-RESET: motor netral, status DISARMED. ARM lagi bila siap.")
            return False
        self._held = None
        self._soft_stop = True
        self.hub.trigger_emergency_stop()
        self.driver.kill_total()
        self.log("ERROR", "MATI TOTAL: motor netral + DISARM + sinyal motor dilepas. Klik lagi untuk RESET.")
        return True

    def arm_driver(self):
        """Dipanggil saat tombol ARM diklik (layar atau joystick)"""
        if not self.driver:
            self.log("ERROR", "ARM gagal: driver belum terpasang")
            return
        if not self.inputs_centered():
            self.log("WARN", "ARM ditolak: lepaskan stick joystick / tombol gerak dulu")
            return
        self._soft_stop = True      # stick harus di tengah dulu setelah ARM
        if self.driver.arm():
            self.log("WARN", "Perintah ARM dikirim ke Pixhawk")

    def disarm_driver(self):
        """Dipanggil saat tombol DISARM diklik"""
        self._held = None
        if self.driver:
            self.driver.disarm()
        self.hub.trigger_emergency_stop()
        self.log("INFO", "Perintah DISARM dikirim")

    def change_gain(self, delta_percent: float):
        if not self.driver:
            return
        self.driver.change_gain(delta_percent)
        self.log("INFO", f"Batas tenaga: {self.driver.get_gain():.0%}")

    def reconnect_driver(self):
        """Konek ulang ke MAVProxy di thread terpisah supaya GUI tidak macet."""
        if not self.driver or self._reconnecting:
            return
        self._reconnecting = True
        self._held = None
        self.log("INFO", "Konek ulang ke MAVProxy/Pixhawk...")

        def work():
            try:
                ok = self.driver.reconnect()
                self.log("INFO" if ok else "ERROR",
                         "Konek ulang berhasil" if ok else "Konek ulang gagal, cek MAVProxy di mini PC")
            finally:
                self._reconnecting = False

        threading.Thread(target=work, daemon=True).start()

    # =================================================================
    # 2. STATUS UNTUK LAYAR
    # =================================================================
    def _enrich(self, tel: ThrusterTelemetry) -> ThrusterTelemetry:
        """Salin telemetri lalu isi data asli dari driver (PWM terkirim, link, sensor)."""
        tel = copy.copy(tel)
        if self.driver:
            tel.armed = self.driver.is_armed()
            tel.hardware_connected = self.driver.is_link_ok()
            tel.gain = self.driver.get_gain()
            tel.out_pwm = self.driver.get_output_pwm()
            sensors = self.driver.get_sensors()
            tel.roll_deg = sensors.get("roll_deg")
            tel.pitch_deg = sensors.get("pitch_deg")
            tel.heading_deg = sensors.get("heading_deg")
            tel.battery_v = sensors.get("battery_v")
            tel.depth_m = sensors.get("depth_m")
        return tel

    def poll_status(self):
        """Dipanggil QTimer GUI: perbarui status asli dari Pixhawk ke layar."""
        if self.driver:
            for level, text in self.driver.pop_events():
                self.sig_log.emit(level, text)
        self.sig_telemetry.emit(self._enrich(self.hub.get_latest_telemetry()))

    def _handle_telemetry_from_hub(self, tel: ThrusterTelemetry):
        # Mengirim sinyal agar UI ter-update (Aman dari error thread)
        self.sig_telemetry.emit(self._enrich(tel))

    def _handle_vision_from_hub(self, vis: VisionResult):
        # Mengirim sinyal agar UI ter-update
        self.sig_vision.emit(vis)

    # =================================================================
    # 3. CALLBACK DARI JOYSTICK
    # =================================================================
    def _handle_joystick_axes(self, surge, yaw, heave, roll=0.0):
        # Simpan nilai terbaru (nanti dikirim oleh QTimer di GUI)
        self.last_joy_axes = (surge, yaw, heave, roll)

    def _handle_joystick_status(self, name):
        if name == self.joystick_name:
            return
        self.joystick_name = name
        if name:
            self.log("INFO", f"Joystick terhubung: {name}")
        else:
            self.log("WARN", "Joystick tidak terhubung")

    def _handle_joystick_buttons(self, btn_idx, pressed):
        if not pressed:
            return

        if btn_idx in (BTN_ESTOP, BTN_DISARM):
            self.send_emergency_stop()
        elif btn_idx == BTN_ARM:
            self.arm_driver()
        elif btn_idx == BTN_SOFT_STOP:
            self.soft_stop()
        elif btn_idx == BTN_PWR_DOWN:
            self.change_gain(-GAIN_STEP)
        elif btn_idx == BTN_PWR_UP:
            self.change_gain(GAIN_STEP)

    # =================================================================
    # 4. CLEANUP
    # =================================================================
    def shutdown(self):
        """Dipanggil saat GUI ditutup"""
        self.joy_thread.stop()
        print("[GUI Controller] Ditutup.")
