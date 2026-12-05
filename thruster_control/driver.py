"""
driver.py - Driver thruster ROV (PIC: Seto)
Jalur: Python --MAVLink--> MAVProxy (mini PC) --> Pixhawk (ArduRover) --PWM--> 4 ESC --> 4 Motor
Syarat: SERVO1_FUNCTION s.d. SERVO4_FUNCTION = 0 (Disabled)

Port, MAIN OUT, batas tenaga, dan ramp SAMA dengan versi sebelumnya.
Tambahan: PWM asli untuk layar, status link, data sikap/heading/baterai,
pesan untuk log GUI, konek ulang, dan tanda hidup untuk minipc/link_guard.py.
"""

import collections
import logging
import math
import os
import socket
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
# MAIN OUT 1-2 = thruster HORIZONTAL (maju/mundur/putar), MAIN OUT 3-4 = thruster VERTIKAL (naik/turun).
# Pembagian tugas tiap thruster ada di tabel MIXER, thruster_control/movement.py.
ACTUATOR_MAP = {"H_LEFT": 1, "H_RIGHT": 2, "V_LEFT": 3, "V_RIGHT": 4} # nomor MAIN OUT
REVERSED = {"H_LEFT": False, "H_RIGHT": False, "V_LEFT": False, "V_RIGHT": False}

MAX_THRUST = 0.5       # Batas keamanan maksimal (50% dari kapasitas)

# --- Penyamaan antar motor (atur sambil mengukur putaran tiap motor) ---
MOTOR_SCALE = {"H_LEFT": 1.0, "H_RIGHT": 1.0, "V_LEFT": 1.0, "V_RIGHT": 1.0}  # 1.0 = semua motor sama, tidak ada yang diredam
# Kalau suatu saat satu motor terukur lebih kencang, turunkan angkanya (mis. 0.9). Biarkan 1.0 selama putaran sama.
# Skala saat motor berputar MUNDUR / TURUN (perintah negatif). Isi terpisah karena ESC dan baling-baling
# sering tidak sama kuat di dua arah. Atur dengan kalibrasi_esc.py menu 6 (jalankan untuk maju, lalu mundur).
MOTOR_SCALE_REV = {"H_LEFT": 1.0, "H_RIGHT": 1.0, "V_LEFT": 1.0, "V_RIGHT": 1.0}
MOTOR_TRIM = {"H_LEFT": 0, "H_RIGHT": 0, "V_LEFT": 0, "V_RIGHT": 0}           # us, geser titik diam (biasanya 0)
DEADBAND_US = 15       # gerak di bawah ini (us) dianggap diam, supaya motor tidak berdesis
SEND_RATE_HZ = 20      # Kirim ke Pixhawk 20x per detik

# --- Urutan awal ESC saat ARM (meniru kode teman yang sudah jalan di hardware-nya) ---
# Begitu Pixhawk berstatus ARMED, motor diberi urutan ini dulu sebelum menerima perintah joystick:
#   1) (opsional) sapuan "bangun" dari nilai di bawah netral naik ke 1500, lalu turun lagi
#   2) kunci semua motor di 1500 selama ARM_INIT_LOCK_S detik
# Perintah joystick/GUI diabaikan selama urutan ini berjalan. DISARM / E-STOP membatalkannya.
ARM_INIT_ENABLED = True
ARM_INIT_LOCK_S = 2.0   # ESC baru dapat sinyal saat ARM (lihat DISARM_RELEASE_OUTPUT): beri waktu ESC menyelesaikan bip awal
# Sapuan: {nama motor: PWM awal}. KOSONG = tanpa sapuan (default aman, ESC-mu belum diketahui).
# Kode teman: V_LEFT dan V_RIGHT (MAIN OUT 3 dan 4) disapu dari 1310. Nilai 1310 itu REVERSE KUAT
# (sekitar 50%) dan dikirim apa adanya, tanpa MAX_THRUST. Aktifkan HANYA dengan baling-baling lepas:
#   ARM_INIT_SWEEP = {"V_LEFT": 1310, "V_RIGHT": 1310}
ARM_INIT_SWEEP = {}
ARM_INIT_STEP_US = 5   # naik/turun per frame (1 frame = 1/SEND_RATE_HZ detik); 5 us -> ~3,8 detik total

# True = selama DISARMED, kirim 0 us ke tiap MAIN OUT (bukan 1500), seperti kode teman: ESC tidak diberi
# sinyal sama sekali sampai ARM; motor baru dapat sinyal (1500, lalu perintah joystick) setelah ARM.
# GUI menampilkan OFF di bar thruster. ESC mungkin berbunyi "tidak ada sinyal" saat DISARMED, itu wajar.
# BELUM TERBUKTI di Pixhawk-mu: kalau 0 ternyata dijepit ke SERVOx_MIN, motor bisa berputar saat disarm.
# Uji dulu dengan kalibrasi_esc.py menu 5 (baling-baling lepas). False = tetap kirim netral 1500.
DISARM_RELEASE_OUTPUT = True

# --- MODE IDLE ---
# Saat ARMED dan joystick tidak disentuh (semua perintah netral), keempat thruster berputar pelan dengan
# kecepatan SAMA. Setelah DISARM / MATI TOTAL / STOP DARURAT motor tetap benar-benar mati.
# IDLE_US = selisih PWM di atas 1500 (setelah MAX_THRUST). Harus di atas deadband ESC supaya motor benar-benar
# berputar (ESC bidirectional biasanya mati di sekitar 1500 +-25). Naikkan kalau motor tidak berputar.
# IDLE_DIR: +1 = putar searah "maju/naik", -1 = searah "mundur/turun" (atur per motor supaya gaya totalnya
# tidak mendorong ROV, mis. V_LEFT/V_RIGHT berlawanan dengan H_LEFT/H_RIGHT kalau ROV tidak boleh bergeser).
# Idle otomatis OFF kalau link Pixhawk putus, saat urutan awal ESC, atau saat kill.
IDLE_ENABLED = True
IDLE_US = 40
IDLE_DIR = {"H_LEFT": 1, "H_RIGHT": 1, "V_LEFT": 1, "V_RIGHT": 1}

# --- MATI TOTAL (tombol di GUI) ---
# Keadaan terkunci: motor netral -> DISARM -> sinyal motor dilepas. Perintah gerak dan ARM ditolak
# sampai di-RESET. "release" = kirim 0 us ke tiap MAIN OUT (ESC tanpa sinyal, seperti kode teman);
# "neutral" = tetap 1500. BELUM terbukti di Pixhawk-mu: uji dengan kalibrasi_esc.py menu 5
# (baling-baling lepas) sebelum mengandalkannya. Jaminan mutlak tetap pemutus daya fisik.
KILL_OUTPUT_MODE = "release"

# Tanda hidup ke minipc/link_guard.py (dikirim ke alamat IP pengirim MAVProxy)
GUARD_PORT = 14600
GUARD_INTERVAL = 0.2

MAV_CMD_DO_SET_SERVO = 183
MAV_CMD_COMPONENT_ARM_DISARM = 400
MAV_RESULT_ACCEPTED = 0
FORCE_ARM_MAGIC = 21196
# True = ARM melewati pemeriksaan pre-arm Pixhawk. Dibutuhkan selama ArduRover menolak ARM
# ("PreArm: no motor, sail or scripting outputs define"). Pakai hanya dengan baling-baling lepas
# / pemutus daya fisik siap. Kalau pre-arm sudah beres, ubah ke False.
FORCE_ARM = True
MAV_AUTOPILOT_INVALID = 8
MAV_MODE_FLAG_SAFETY_ARMED = 128
MAV_TYPE_GCS = 6
LINK_TIMEOUT = 2.0     # tanpa heartbeat Pixhawk -> netral + disarm

MAV_RESULT_TEXT = {1: "ditolak sementara", 2: "ditolak", 3: "tidak didukung", 4: "gagal"}


class ThrusterDriver(BaseThrusterDriver):
    def __init__(self, simulate: bool = False):
        self.simulate = simulate
        self._conn = None
        self._thread = None
        self._stop_evt = threading.Event()
        self._lock = threading.Lock()
        self._send_lock = threading.RLock()
        self._last_hb_rx = 0.0
        self._last_hb_tx = 0.0
        self._last_guard_tx = 0.0
        self._guard_sock = None

        # State
        self._target = {k: PWM_NEUTRAL for k in THRUSTER_IDS}
        self._current = {k: PWM_NEUTRAL for k in THRUSTER_IDS}
        self._out_pwm = {k: PWM_NEUTRAL for k in THRUSTER_IDS}  # yang benar-benar dikirim
        self._armed = False
        self._prev_armed = False
        self._killed = False
        self._idle = False
        self._last_kill_disarm = 0.0
        self._init_frames = collections.deque()   # urutan awal ESC yang belum terkirim
        self._last_cmd_time = time.monotonic()

        # Data sensor dari Pixhawk (None = belum ada)
        self._sensors = {"roll_deg": None, "pitch_deg": None, "heading_deg": None,
                         "battery_v": None, "depth_m": None}
        self._events = collections.deque(maxlen=200)   # (level, teks) untuk log GUI
        self._last_reject_log = {}

    # ------------------------------------------------------------------
    # Pesan untuk GUI
    # ------------------------------------------------------------------
    def _event(self, level: str, text: str) -> None:
        getattr(log, {"WARN": "warning", "ERROR": "error"}.get(level, "info"))(text)
        self._events.append((level, text))

    def pop_events(self) -> list:
        """Ambil pesan baru (dipanggil gui_controller)."""
        out = []
        while self._events:
            out.append(self._events.popleft())
        return out

    # ------------------------------------------------------------------
    # Koneksi
    # ------------------------------------------------------------------
    def connect(self) -> bool:
        if self.simulate:
            log.info("[SIM] Driver Terhubung (Tanpa Pixhawk)")
            self._start_loop()
            return True

        try:
            from pymavlink import mavutil  # type: ignore[reportMissingImports]  # cspell:ignore pymavlink
        except ImportError as e:
            self._event("ERROR", f"pymavlink tidak terpasang: {e}")
            return False

        try:
            log.info(f"Menghubungkan ke MAVLink: {CONNECTION_STRING}")
            self._conn = mavutil.mavlink_connection(CONNECTION_STRING, baud=115200, source_system=255)
            log.info("Menunggu heartbeat Pixhawk...")
            if not self._wait_autopilot(5.0):
                self._event("ERROR", "Tidak ada heartbeat dari Pixhawk. Cek MAVProxy di mini PC.")
                self._conn.close()
                self._conn = None
                return False
            self._event("INFO", f"Pixhawk terhubung (System ID {self._conn.target_system})")
            self._conn.mav.request_data_stream_send(
                self._conn.target_system, self._conn.target_component, 0, 4, 1)
            self._check_params()
            self._start_loop()
            return True
        except (ConnectionError, TimeoutError, OSError) as e:
            self._event("ERROR", f"Gagal konek ke MAVProxy: {e}")
            self._conn = None
            return False

    def _start_loop(self):
        self._prev_armed = self._armed   # sudah ARMED saat konek -> jangan jalankan urutan awal
        self._init_frames.clear()
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def reconnect(self) -> bool:
        """Tutup koneksi lama dengan aman lalu konek lagi (dipanggil tombol GUI)."""
        self.disconnect()
        return self.connect()

    def _wait_autopilot(self, timeout: float) -> bool:
        """Tunggu heartbeat dari autopilot (bukan dari MAVProxy/GCS)."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            msg = self._conn.recv_match(type="HEARTBEAT", blocking=True, timeout=0.5)
            if msg is None or msg.autopilot == MAV_AUTOPILOT_INVALID:
                continue
            self._conn.target_system = msg.get_srcSystem()
            self._conn.target_component = msg.get_srcComponent()
            self._armed = bool(msg.base_mode & MAV_MODE_FLAG_SAFETY_ARMED)
            self._last_hb_rx = time.monotonic()
            return True
        return False

    def _read_param(self, name: str):
        """Baca satu parameter Pixhawk. None kalau tidak dijawab."""
        self._conn.mav.param_request_read_send(
            self._conn.target_system, self._conn.target_component, name.encode(), -1)
        end = time.monotonic() + 1.5
        while time.monotonic() < end:
            msg = self._conn.recv_match(type="PARAM_VALUE", blocking=True, timeout=0.3)
            if msg and msg.param_id.rstrip("\x00") == name:
                return msg.param_value
        return None

    def _check_params(self):
        for out in ACTUATOR_MAP.values():
            name = f"SERVO{out}_FUNCTION"
            value = self._read_param(name)
            if value is None:
                value = self._read_param(name)   # coba sekali lagi
            if value is None:
                self._event("WARN", f"Pixhawk tidak menjawab saat membaca {name} (link tidak stabil?). "
                                    "Parameter SERVO tidak bisa diperiksa; cek MAVProxy dan kabel USB.")
                return
            if value != 0:
                self._event("WARN", f"{name} = {value:g}, harus 0 agar motor bisa dikontrol")
        self._compare_servo_params()
        # Safety switch Pixhawk aktif bisa menahan semua output MAIN (kode teman mematikannya)
        safety = self._read_param("BRD_SAFETY_DEFLT")
        if safety == 1:
            self._event("WARN", "BRD_SAFETY_DEFLT = 1: safety switch aktif, output motor bisa tertahan. "
                                "Di MAVProxy: param set BRD_SAFETY_DEFLT 0")

    def _compare_servo_params(self):
        """Bandingkan SERVOn_MIN/MAX/TRIM/REVERSED antar output. Beda = Pixhawk bisa membuat satu motor lebih lemah."""
        table = {}
        for name, out in ACTUATOR_MAP.items():
            row = {}
            for field in ("MIN", "MAX", "TRIM", "REVERSED"):
                v = self._read_param(f"SERVO{out}_{field}")
                if v is None:
                    return        # link tidak stabil; sudah dilaporkan di _check_params
                row[field] = v
            table[name] = row
        for name, row in table.items():
            self._event("INFO", f"{name} (MAIN OUT {ACTUATOR_MAP[name]}): MIN={row['MIN']:g} MAX={row['MAX']:g} "
                                f"TRIM={row['TRIM']:g} REVERSED={row['REVERSED']:g}")
        for field in ("MIN", "MAX", "TRIM", "REVERSED"):
            if len({row[field] for row in table.values()}) > 1:
                self._event("WARN", f"SERVOx_{field} tidak sama antar output: "
                                    + ", ".join(f"{n}={r[field]:g}" for n, r in table.items())
                                    + ". Ini bisa membuat satu motor lebih lemah/kuat dari yang lain.")

    def _command(self, command, *params):
        params = list(params) + [0] * (7 - len(params))
        with self._send_lock:
            self._conn.mav.command_long_send(
                self._conn.target_system, self._conn.target_component, command, 0, *params)

    # ------------------------------------------------------------------
    # ARM / DISARM / gain
    # ------------------------------------------------------------------
    def arm(self) -> bool:
        if self._killed:
            self._event("ERROR", "ARM ditolak: MATI TOTAL aktif. Klik RESET MATI TOTAL dulu.")
            return False
        self._neutralize()
        if self.simulate:
            self._armed = True
            self._event("INFO", "[SIM] ARMED")
            return True
        if not self._conn:
            self._event("ERROR", "ARM gagal: Pixhawk belum terhubung")
            return False

        self._command(MAV_CMD_COMPONENT_ARM_DISARM, 1, FORCE_ARM_MAGIC if FORCE_ARM else 0)
        # self._armed jangan diubah di sini, status asli dibaca dari heartbeat
        log.info("🔓 Perintah ARM dikirim")
        return True

    def disarm(self) -> None:
        self.stop_all()
        if self.simulate:
            if self._armed:
                self._event("INFO", "[SIM] DISARMED")
            self._armed = False
            return
        if not self._conn:
            return

        self._command(MAV_CMD_COMPONENT_ARM_DISARM, 0, FORCE_ARM_MAGIC)
        self._armed = False
        log.info("🔒 Perintah DISARM dikirim")

    def kill_total(self) -> None:
        """MATI TOTAL: netral + DISARM + lepas sinyal motor, terkunci sampai reset_kill()."""
        self.disarm()                 # netral 1500 + perintah DISARM
        self._killed = True           # kunci: mulai sekarang hanya pelepasan sinyal yang dikirim
        self._release_outputs()       # sinyal motor dilepas (kalau mode "release")
        self._event("ERROR", "MATI TOTAL aktif: motor dilepas dari sinyal, ARM dan gerak dikunci.")

    def reset_kill(self) -> None:
        """Lepas kunci MATI TOTAL. Motor kembali dikirimi netral 1500 (tetap DISARMED)."""
        self._killed = False
        self._neutralize()
        self._event("INFO", "MATI TOTAL dilepas. Output kembali netral 1500, status DISARMED. ARM lagi bila siap.")

    def is_killed(self) -> bool:
        return self._killed

    def is_idle(self) -> bool:
        """True selama mode IDLE aktif (ARMED, joystick tidak disentuh, thruster berputar pelan)."""
        return self._idle

    def _idle_wanted(self, current: dict) -> bool:
        if not IDLE_ENABLED or IDLE_US <= 0 or not self._armed or self._killed or self._init_frames:
            return False
        if not self.is_link_ok():
            return False
        with self._lock:
            return all(v == PWM_NEUTRAL for v in current.values()) and \
                   all(v == PWM_NEUTRAL for v in self._target.values())

    def is_armed(self) -> bool:
        """Status ARM sebenarnya (dari heartbeat Pixhawk)."""
        return self._armed

    @property
    def armed(self) -> bool:
        return self._armed

    def is_link_ok(self) -> bool:
        """True kalau heartbeat Pixhawk masih diterima."""
        if self.simulate:
            return True
        return self._conn is not None and time.monotonic() - self._last_hb_rx < LINK_TIMEOUT

    def soft_stop(self) -> None:
        """Turun pelan ke netral (lewat ramp)."""
        with self._lock:
            self._target = {k: PWM_NEUTRAL for k in THRUSTER_IDS}

    def change_gain(self, delta: float) -> None:
        """delta dalam persen, batas 0-50%."""
        global MAX_THRUST
        MAX_THRUST = max(0.0, min(0.5, MAX_THRUST + delta / 100.0))
        log.info(f"Batas tenaga: {MAX_THRUST:.0%}")

    def get_gain(self) -> float:
        return MAX_THRUST

    def is_initializing(self) -> bool:
        """True selama urutan awal ESC (setelah ARM) masih berjalan; perintah motor diabaikan."""
        return bool(self._init_frames)

    def _build_init_frames(self, period: float) -> list:
        """Susun urutan awal ESC: sapuan naik-turun (opsional) lalu kunci di netral."""
        if not ARM_INIT_ENABLED:
            return []
        sweep = {k: max(PWM_MIN, min(PWM_NEUTRAL, int(v)))
                 for k, v in ARM_INIT_SWEEP.items() if k in ACTUATOR_MAP and v < PWM_NEUTRAL}
        step = max(1, int(ARM_INIT_STEP_US))
        frames = []
        if sweep:
            n = (PWM_NEUTRAL - min(sweep.values())) // step + 1
            up = [{k: (min(PWM_NEUTRAL, sweep[k] + i * step) if k in sweep else PWM_NEUTRAL)
                   for k in THRUSTER_IDS} for i in range(n + 1)]
            frames += up + up[::-1]
        frames += [{k: PWM_NEUTRAL for k in THRUSTER_IDS}] * max(1, round(ARM_INIT_LOCK_S / period))
        return frames

    def _start_arm_init(self, period: float) -> None:
        frames = self._build_init_frames(period)
        self._init_frames = collections.deque(frames)
        if frames:
            sweep = ", ".join(f"{k} dari {v}" for k, v in ARM_INIT_SWEEP.items()) or "tanpa sapuan"
            self._event("INFO", f"Init ESC dimulai ({len(frames) * period:.1f} detik, {sweep}). "
                                "Perintah gerak diabaikan sampai selesai.")

    def get_output_pwm(self) -> dict:
        with self._lock:
            return dict(self._out_pwm)

    def get_sensors(self) -> dict:
        return dict(self._sensors)

    # ------------------------------------------------------------------
    # Baca pesan Pixhawk
    # ------------------------------------------------------------------
    def _read_messages(self):
        """Baca pesan Pixhawk: status ARM, sensor, penolakan perintah, dan teks status."""
        if self.simulate or not self._conn:
            return
        while True:
            msg = self._conn.recv_match(blocking=False)
            if msg is None:
                break
            kind = msg.get_type()
            if kind == "BAD_DATA":
                continue
            from_autopilot = msg.get_srcSystem() == self._conn.target_system
            if kind == "HEARTBEAT":
                if msg.autopilot == MAV_AUTOPILOT_INVALID or not from_autopilot:
                    continue  # abaikan heartbeat dari MAVProxy/GCS
                armed = bool(msg.base_mode & MAV_MODE_FLAG_SAFETY_ARMED)
                if armed != self._armed:
                    self._event("WARN" if armed else "INFO",
                                "Pixhawk: ARMED" if armed else "Pixhawk: DISARMED")
                self._armed = armed
                self._last_hb_rx = time.monotonic()
            elif not from_autopilot:
                continue
            elif kind == "ATTITUDE":
                self._sensors["roll_deg"] = math.degrees(msg.roll)
                self._sensors["pitch_deg"] = math.degrees(msg.pitch)
                if self._sensors["heading_deg"] is None:
                    self._sensors["heading_deg"] = math.degrees(msg.yaw) % 360
            elif kind == "VFR_HUD":
                self._sensors["heading_deg"] = float(msg.heading) % 360
            elif kind == "SYS_STATUS":
                mv = msg.voltage_battery
                self._sensors["battery_v"] = None if mv in (0, 65535) else mv / 1000.0
            elif kind == "STATUSTEXT":
                self._event("INFO", f"[Pixhawk] {msg.text}")
            elif (kind == "COMMAND_ACK" and msg.result != MAV_RESULT_ACCEPTED
                  and msg.command in (MAV_CMD_COMPONENT_ARM_DISARM, MAV_CMD_DO_SET_SERVO)):
                self._log_reject(msg.command, msg.result)

    def _log_reject(self, command, result):
        now = time.monotonic()
        if now - self._last_reject_log.get(command, 0) < 5.0:
            return  # jangan banjiri log (DO_SET_SERVO dikirim 80x per detik)
        self._last_reject_log[command] = now
        name = "ARM/DISARM" if command == MAV_CMD_COMPONENT_ARM_DISARM else "Perintah motor"
        reason = MAV_RESULT_TEXT.get(result, f"result={result}")
        self._event("ERROR", f"{name} {reason} oleh Pixhawk. Lihat pesan [Pixhawk] di log.")

    # ------------------------------------------------------------------
    # Thruster
    # ------------------------------------------------------------------
    def set_thrusters(self, pwm_values: dict[str, int]) -> None:
        """Dipanggil oleh movement.py (Diko)"""
        if self._killed:
            return
        with self._lock:
            for k, pwm in pwm_values.items():
                if k in self._target:
                    self._target[k] = max(PWM_MIN, min(PWM_MAX, pwm))
            self._last_cmd_time = time.monotonic()

    def stop_all(self) -> None:
        self._neutralize()
        # Kirim langsung tanpa ramp
        self._send_to_mavlink(dict(self._current))

    def _neutralize(self) -> None:
        with self._lock:
            self._target = {k: PWM_NEUTRAL for k in THRUSTER_IDS}
            self._current = dict(self._target)

    def disconnect(self):
        """Menutup koneksi ke MAVProxy/Pixhawk dengan aman."""
        # 1. Hentikan thread pengirim dulu
        self._stop_evt.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None
        # 2. Netralkan, disarm, baru tutup koneksi
        if self._conn:
            try:
                self.disarm()
                self._conn.close()
                print("[Driver] Koneksi MAVLink ditutup.")
            except (AttributeError, ConnectionError, OSError) as e:
                print(f"[Driver] Gagal menutup koneksi: {e}")
            self._conn = None
        if self._guard_sock:
            self._guard_sock.close()
            self._guard_sock = None

    def _send_to_mavlink(self, pwm_dict: dict[str, int], idle: bool = False):
        if self._killed:
            self._release_outputs()
            return
        out = {}
        for name, pwm in pwm_dict.items():
            raw = pwm - PWM_NEUTRAL
            scale = (MOTOR_SCALE_REV if raw < 0 else MOTOR_SCALE).get(name, 1.0)
            if idle:
                # Idle: selisih tetap IDLE_US (searah IDLE_DIR), dikalikan skala kalibrasi supaya putaran nyata sama
                sign = 1 if IDLE_DIR.get(name, 1) >= 0 else -1
                scale = (MOTOR_SCALE if sign > 0 else MOTOR_SCALE_REV).get(name, 1.0)
                delta = sign * IDLE_US * scale
                if REVERSED.get(name, False):
                    delta = -delta
            else:
                # Terapkan batas aman MAX_THRUST di sekitar titik netral
                delta = raw * MAX_THRUST * scale
                if REVERSED.get(name, False):
                    delta = -delta
                if abs(delta) < DEADBAND_US:
                    delta = 0
            value = PWM_NEUTRAL + MOTOR_TRIM.get(name, 0) + delta
            out[name] = round(max(PWM_MIN, min(PWM_MAX, value)))
        with self._lock:
            self._out_pwm.update(out)
        if self.simulate or not self._conn:
            return
        for name, pwm in out.items():
            self._command(MAV_CMD_DO_SET_SERVO, ACTUATOR_MAP[name], pwm)

    def _send_raw(self, frame: dict) -> None:
        """Kirim PWM apa adanya (tanpa MAX_THRUST/skala/trim) untuk urutan awal ESC."""
        with self._lock:
            self._out_pwm.update(frame)
        if self.simulate or not self._conn:
            return
        for name, pwm in frame.items():
            self._command(MAV_CMD_DO_SET_SERVO, ACTUATOR_MAP[name], int(pwm))

    def _release_outputs(self) -> None:
        """Kirim 0 us ke semua MAIN OUT (ESC tidak diberi sinyal). Layar menampilkan 0 (OFF).
        Saat MATI TOTAL dengan KILL_OUTPUT_MODE = "neutral", yang dikirim tetap 1500."""
        shown = PWM_NEUTRAL if (self._killed and KILL_OUTPUT_MODE != "release") else 0
        with self._lock:
            self._out_pwm.update({k: shown for k in THRUSTER_IDS})   # 0 = sinyal dilepas (GUI: OFF)
        if self.simulate or not self._conn:
            return
        if self._killed and KILL_OUTPUT_MODE != "release":
            for name in THRUSTER_IDS:
                self._command(MAV_CMD_DO_SET_SERVO, ACTUATOR_MAP[name], PWM_NEUTRAL)
            return
        for name in THRUSTER_IDS:
            self._command(MAV_CMD_DO_SET_SERVO, ACTUATOR_MAP[name], 0)

    def _send_gcs_heartbeat(self):
        now = time.monotonic()
        if now - self._last_hb_tx >= 1.0:
            with self._send_lock:
                self._conn.mav.heartbeat_send(MAV_TYPE_GCS, MAV_AUTOPILOT_INVALID, 0, 0, 0)
            self._last_hb_tx = now

    def _send_guard_keepalive(self):
        """Tanda hidup untuk link_guard.py di mini PC (aman walau guard tidak dijalankan)."""
        now = time.monotonic()
        if now - self._last_guard_tx < GUARD_INTERVAL:
            return
        self._last_guard_tx = now
        addr = getattr(self._conn, "last_address", None)   # alamat MAVProxy = mini PC
        if not addr:
            return
        try:
            if self._guard_sock is None:
                self._guard_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._guard_sock.sendto(b"ROV_ALIVE", (addr[0], GUARD_PORT))
        except OSError:
            pass

    def _loop(self):
        period = 1.0 / SEND_RATE_HZ
        while not self._stop_evt.wait(period):
            if self._conn:
                self._send_gcs_heartbeat()
                self._send_guard_keepalive()
                self._read_messages()

            if (not self.simulate and self._armed
                    and time.monotonic() - self._last_hb_rx > LINK_TIMEOUT):
                self._event("ERROR", "Failsafe: link ke Pixhawk putus! Motor dinetralkan + DISARM.")
                self.disarm()

            armed = self._armed
            if armed and not self._prev_armed:
                self._start_arm_init(period)       # baru saja ARMED -> urutan awal ESC
            elif not armed:
                self._init_frames.clear()          # DISARM / E-STOP membatalkan urutan awal
            self._prev_armed = armed

            with self._lock:
                # DO_SET_SERVO tetap menggerakkan motor walau DISARM, jadi paksa netral
                # (juga selama urutan awal ESC: perintah joystick diabaikan)
                if not self._armed or self._init_frames or self._killed:
                    self._target = {k: PWM_NEUTRAL for k in THRUSTER_IDS}
                    self._current = dict(self._target)
                # Failsafe: Jika tidak ada perintah 1 detik, netralkan
                elif (
                    time.monotonic() - self._last_cmd_time > 1.0
                    and any(v != PWM_NEUTRAL for v in self._target.values())
                ):
                    log.warning("⚠ Failsafe: Tidak ada perintah, motor dinetralkan!")
                    self._target = {k: PWM_NEUTRAL for k in THRUSTER_IDS}

                # Ramp (Transisi halus menuju target)
                for k in THRUSTER_IDS:
                    diff = self._target[k] - self._current[k]
                    # Maksimal perubahan 25 us per frame
                    step = max(-25, min(25, diff))
                    self._current[k] += step

                current = dict(self._current)

            if not (armed and not self._init_frames and not self._killed) and self._idle:
                self._idle = False
            if self._killed:
                self._init_frames.clear()
                if armed and not self.simulate and self._conn and time.monotonic() - self._last_kill_disarm > 1.0:
                    self._command(MAV_CMD_COMPONENT_ARM_DISARM, 0, FORCE_ARM_MAGIC)   # DISARM ditolak? ulangi
                    self._last_kill_disarm = time.monotonic()
                self._release_outputs()
            elif armed and self._init_frames:
                self._send_raw(self._init_frames.popleft())
                if not self._init_frames:
                    self._event("INFO", "Init ESC selesai, siap menerima perintah.")
                    self._last_cmd_time = time.monotonic()
            elif not armed and DISARM_RELEASE_OUTPUT:
                self._release_outputs()
            else:
                idle = self._idle_wanted(current)
                if idle != self._idle:
                    self._idle = idle
                    self._event("INFO", "Mode IDLE aktif: semua thruster berputar pelan sama rata."
                                if idle else "Mode IDLE selesai.")
                self._send_to_mavlink(current, idle=idle)
