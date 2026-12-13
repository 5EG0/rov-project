"""
movement.py - Control Logic & Integrasi Thruster ROV (PIC: Diko)
"""

import sys, os
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from backend.communication import (
    BaseMovementController, MotionCommand, ThrusterTelemetry, 
    MoveDirection, SystemMode, THRUSTER_IDS, PWM_MIN, PWM_NEUTRAL, PWM_MAX
)
from thruster_control.driver import ThrusterDriver

# =============================================================================
# SUSUNAN THRUSTER  (nomor pin ada di driver.py -> ACTUATOR_MAP)
#
#            DEPAN
#      H_LEFT      H_RIGHT        <- MAIN OUT 1 dan 2: HORIZONTAL (maju/mundur/putar)
#        (1)         (2)
#
#      V_LEFT      V_RIGHT        <- MAIN OUT 3 dan 4: VERTIKAL (naik/turun)
#        (3)         (4)
#            BELAKANG
#
# Tabel mixing: tiap thruster = surge*[0] + yaw*[1] + heave*[2] + roll*[3]
#   surge = maju(+)/mundur(-)        yaw  = putar kanan(+)/kiri(-)
#   heave = naik(+)/turun(-)         roll = miring kanan(+)/kiri(-)
# Horizontal HANYA ikut surge dan yaw; vertikal HANYA ikut heave dan roll. Jadi:
#   MAJU/MUNDUR : thruster 1-2 searah
#   PUTAR       : thruster 1-2 berlawanan (ROV berputar di tempat)
#   NAIK/TURUN  : thruster 3-4 searah
#   ROLL KANAN  : V_LEFT dorong naik, V_RIGHT dorong turun (sisi kiri naik, ROV miring ke kanan)
# Kalau suatu thruster bergerak berlawanan arah dari yang diharapkan, balik arahnya lewat
# REVERSED di driver.py (jangan ubah tabel ini).
# =============================================================================
MIXER = {
    #            surge  yaw   heave  roll
    "H_LEFT":  ( 1.0,  1.0,  0.0,  0.0),
    "H_RIGHT": ( 1.0, -1.0,  0.0,  0.0),
    "V_LEFT":  ( 0.0,  0.0,  1.0,  1.0),
    "V_RIGHT": ( 0.0,  0.0,  1.0, -1.0),
}

class MovementController(BaseMovementController):
    def __init__(self, driver: ThrusterDriver):
        self.driver = driver
        self.telemetry = ThrusterTelemetry(
            mode=SystemMode.SIMULATION if driver.simulate else SystemMode.HARDWARE,
            armed=False,
            active_command="STOP"
        )

    def _clamp(self, val: float) -> float:
        return max(-1.0, min(1.0, val))

    def _thrust_to_pwm(self, thrust: float) -> int:
        """Konversi float (-1.0 s.d 1.0) ke PWM (1100 s.d 1900)"""
        thrust = self._clamp(thrust)
        if thrust >= 0:
            return int(round(PWM_NEUTRAL + thrust * (PWM_MAX - PWM_NEUTRAL)))
        return int(round(PWM_NEUTRAL + thrust * (PWM_NEUTRAL - PWM_MIN)))

    def _mix_normalized(self, surge: float, yaw: float, heave: float, roll: float = 0.0) -> dict:
        """Hitung daya -1.0..1.0 tiap thruster dari tabel MIXER.

        Kalau ada thruster yang hasilnya > 1.0, SEMUA diturunkan sama rata (bukan dipotong satu-satu)
        supaya perbandingan antar thruster, yaitu arah gerak, tidak berubah.
        """
        raw = {
            name: surge * c[0] + yaw * c[1] + heave * c[2] + roll * c[3]
            for name, c in MIXER.items()
        }
        peak = max(1.0, *(abs(v) for v in raw.values()))
        return {name: self._clamp(v / peak) for name, v in raw.items()}

    def _compute_mixing(self, surge: float, yaw: float, heave: float, roll: float = 0.0) -> dict:
        """Distribusi daya ke 4 thruster (lihat tabel MIXER di atas)."""
        power = self._mix_normalized(surge, yaw, heave, roll)
        return {name: self._thrust_to_pwm(v) for name, v in power.items()}

    def handle_motion_command(self, cmd: MotionCommand) -> ThrusterTelemetry:
        """Menerima perintah dari GUI dan menerjemahkannya ke PWM"""
        cmd.validate()
        spd = cmd.speed
        surge, yaw, heave, roll = 0.0, 0.0, 0.0, 0.0
        
        # Perintah Diskrit (Tombol Panah)
        if cmd.direction == MoveDirection.MAJU:   surge = spd
        elif cmd.direction == MoveDirection.MUNDUR: surge = -spd
        elif cmd.direction == MoveDirection.KANAN:  yaw = spd
        elif cmd.direction == MoveDirection.KIRI:   yaw = -spd
        elif cmd.direction == MoveDirection.NAIK:   heave = spd
        elif cmd.direction == MoveDirection.TURUN:  heave = -spd
        
        # Perintah Analog (Joystick)
        elif cmd.direction == MoveDirection.VECTOR:
            surge = cmd.surge
            yaw = cmd.yaw
            heave = cmd.heave
            roll = cmd.roll

        # Hitung PWM dan kirim ke Driver (Seto)
        pwm_dict = self._compute_mixing(surge, yaw, heave, roll)
        self.telemetry.normalized_power = self._mix_normalized(surge, yaw, heave, roll)
        self.driver.set_thrusters(pwm_dict)

        # Update status untuk GUI
        self.telemetry.active_command = cmd.direction.value
        self.telemetry.pwm_values = pwm_dict
        self.telemetry.armed = self.driver.is_armed()
        return self.telemetry

    def emergency_stop(self) -> ThrusterTelemetry:
        """Hentikan semua motor seketika"""
        self.driver.stop_all()
        self.telemetry.active_command = "EMERGENCY_STOP"
        self.telemetry.pwm_values = {k: PWM_NEUTRAL for k in THRUSTER_IDS}
        self.telemetry.normalized_power = {k: 0.0 for k in THRUSTER_IDS}
        self.telemetry.armed = self.driver.is_armed()
        return self.telemetry

    def get_telemetry(self) -> ThrusterTelemetry:
        """Mengambil status terkini untuk GUI"""
        self.telemetry.armed = self.driver.is_armed()
        return self.telemetry