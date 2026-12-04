"""
driver.py - Driver thruster ROV (PIC: Seto)
Jalur: Python --MAVLink--> Pixhawk (PX4) --PWM--> 4 ESC --> 4 Motor
"""

import logging
import os
import sys
import threading
import time

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

# Import Kontrak dari Backend
from backend.communication import (
    PWM_MAX,
    PWM_MIN,
    PWM_NEUTRAL,
    THRUSTER_IDS,
    BaseThrusterDriver,
)

log = logging.getLogger("thruster.driver")

# =============================================================================
# KONFIGURASI HARDWARE (Bisa diubah Seto)
# =============================================================================
CONNECTION_STRING = "udpin:0.0.0.0:14550" # Mendengarkan MAVProxy di port 14550
ACTUATOR_MAP = {"H_LEFT": 1, "H_RIGHT": 2, "V_LEFT": 3, "V_RIGHT": 4} # Sesuaikan QGC
REVERSED = {"H_LEFT": False, "H_RIGHT": False, "V_LEFT": False, "V_RIGHT": False}

MAX_THRUST = 0.5       # Batas keamanan maksimal (50% dari kapasitas)
SEND_RATE_HZ = 20      # Kirim ke Pixhawk 20x per detik

MAV_CMD_DO_SET_ACTUATOR = 187
MAV_CMD_COMPONENT_ARM_DISARM = 400
MAV_RESULT_ACCEPTED = 0
FORCE_ARM_MAGIC = 21196
MAV_AUTOPILOT_INVALID = 8
MAV_MODE_FLAG_SAFETY_ARMED = 128


class ThrusterDriver(BaseThrusterDriver):
    def __init__(self, simulate: bool = False):
        self.simulate = simulate
        self._conn = None
        self._thread = None
        self._stop_evt = threading.Event()
        self._lock = threading.Lock()
        
        # State
        self._target = {k: PWM_NEUTRAL for k in THRUSTER_IDS}
        self._current = {k: PWM_NEUTRAL for k in THRUSTER_IDS}
        self._armed = False
        self._last_cmd_time = time.monotonic()

    def connect(self) -> bool:
        if self.simulate:
            log.info("[SIM] Driver Terhubung (Tanpa Pixhawk)")
            return True

        try:
            from pymavlink import mavutil  # type: ignore[reportMissingImports]  # cspell:ignore pymavlink
        except ImportError as e:
            log.error(f"❌ pymavlink tidak terpasang: {e}")
            return False

        try:
            log.info(f"Menghubungkan ke MAVLink: {CONNECTION_STRING}")
            self._conn = mavutil.mavlink_connection(CONNECTION_STRING, baud=115200, source_system=255)         
            log.info("Menunggu heartbeat Pixhawk...")
            hb = self._conn.wait_heartbeat(timeout=5.0)
            if hb is None:
                log.error("❌ Tidak ada heartbeat dari Pixhawk")
                return False
            log.info(f"✅ Pixhawk Terhubung! (System ID: {self._conn.target_system})")
            
            # Mulai thread pengirim PWM konstan
            self._stop_evt.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
            return True
        except (ConnectionError, TimeoutError, OSError) as e:
            log.error(f"❌ Gagal konek ke MAVProxy: {e}")
            return False

    def arm(self) -> bool:
        if self.simulate:
            self._armed = True
            return True
        if not self._conn: return False
        
        self._conn.mav.command_long_send(
            self._conn.target_system, self._conn.target_component,
            MAV_CMD_COMPONENT_ARM_DISARM, 0, 1.0, 0, 0, 0, 0, 0, 0
        )
        # self._armed jangan diubah di sini, status asli dibaca dari heartbeat
        log.info("🔓 Perintah ARM dikirim")
        return True

    def disarm(self) -> None:
        if self.simulate:
            self._armed = False
            return
        if not self._conn: return
        
        self._conn.mav.command_long_send(
            self._conn.target_system, self._conn.target_component,
            MAV_CMD_COMPONENT_ARM_DISARM, 0, 0.0, 0, 0, 0, 0, 0, 0
        )
        log.info("🔒 Perintah DISARM dikirim")

    def is_armed(self) -> bool:
        """Status ARM sebenarnya (dari heartbeat Pixhawk)."""
        return self._armed

    def _read_messages(self):
        """Baca heartbeat Pixhawk untuk memperbarui status ARM."""
        if self.simulate or not self._conn:
            return
        while True:
            msg = self._conn.recv_match(type="HEARTBEAT", blocking=False)
            if msg is None:
                break
            if msg.autopilot == MAV_AUTOPILOT_INVALID:
                continue  # abaikan heartbeat dari MAVProxy/GCS
            self._armed = bool(msg.base_mode & MAV_MODE_FLAG_SAFETY_ARMED)

    def set_thrusters(self, pwm_values: dict[str, int]) -> None:
        """Dipanggil oleh movement.py (Diko)"""
        with self._lock:
            for k, pwm in pwm_values.items():
                if k in self._target:
                    self._target[k] = max(PWM_MIN, min(PWM_MAX, pwm))
            self._last_cmd_time = time.monotonic()

    def stop_all(self) -> None:
        with self._lock:
            for k in self._target:
                self._target[k] = PWM_NEUTRAL
            self._current = dict(self._target)
        # Kirim langsung tanpa ramp
        self._send_to_mavlink(self._current)

    def disconnect(self):
        """Menutup koneksi ke MAVProxy/Pixhawk dengan aman."""
        if getattr(self, '_conn', None):
            try:
                    self._conn.close()
                    print("[Driver] Koneksi MAVLink ditutup.")
            except (AttributeError, ConnectionError, OSError) as e:
                    print(f"[Driver] Gagal menutup koneksi: {e}")
                    self._conn = None
            
        if getattr(self, '_thread', None) and self._thread.is_alive():
                self._stop_evt.set()
                self._thread.join(timeout=1.0)
                self._thread = None

    def _send_to_mavlink(self, pwm_dict: dict[str, int]):
        if self.simulate or not self._conn: return
        
        params = [0.0] * 6
        for name, pwm in pwm_dict.items():
            idx = ACTUATOR_MAP[name] - 1
            # Konversi PWM (1100-1900) ke Float (-1.0 s.d 1.0)
            float_val = (pwm - PWM_NEUTRAL) / 400.0
            
            # Terapkan batas aman MAX_THRUST
            float_val *= MAX_THRUST
            
            if REVERSED.get(name, False): float_val = -float_val
            params[idx] = float_val

        self._conn.mav.command_long_send(
            self._conn.target_system, self._conn.target_component,
            MAV_CMD_DO_SET_ACTUATOR, 0,
            params[0], params[1], params[2], params[3], params[4], params[5], 0
        )

    def _loop(self):
        period = 1.0 / SEND_RATE_HZ
        while not self._stop_evt.wait(period):
            with self._lock:
                # Failsafe: Jika tidak ada perintah 1 detik, netralkan
                if (
                    time.monotonic() - self._last_cmd_time > 1.0
                    and any(v != PWM_NEUTRAL for v in self._current.values())
                ):
                    log.warning("⚠ Failsafe: Tidak ada perintah, motor dinetralkan!")
                    self._target = {k: PWM_NEUTRAL for k in THRUSTER_IDS}
                
                # Ramp (Transisi halus menuju target)
                for k in THRUSTER_IDS:
                    diff = self._target[k] - self._current[k]
                    # Maksimal perubahan 25 us per frame
                    step = max(-25, min(25, diff))
                    self._current[k] += step
                
                snapshot = dict(self._current)
                
            self._send_to_mavlink(snapshot)
            self._read_messages()