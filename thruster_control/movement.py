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

    def _compute_mixing(self, surge: float, yaw: float, heave: float) -> dict:
        """Logika Asli Diko: Distribusi daya ke 4 thruster"""
        h_left = self._clamp(surge + yaw)
        h_right = self._clamp(surge - yaw)
        v_left = self._clamp(heave)
        v_right = self._clamp(heave)
        
        return {
            "H_LEFT": self._thrust_to_pwm(h_left),
            "H_RIGHT": self._thrust_to_pwm(h_right),
            "V_LEFT": self._thrust_to_pwm(v_left),
            "V_RIGHT": self._thrust_to_pwm(v_right),
        }

    def handle_motion_command(self, cmd: MotionCommand) -> ThrusterTelemetry:
        """Menerima perintah dari GUI dan menerjemahkannya ke PWM"""
        cmd.validate()
        spd = cmd.speed
        surge, yaw, heave = 0.0, 0.0, 0.0
        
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

        # Hitung PWM dan kirim ke Driver (Seto)
        pwm_dict = self._compute_mixing(surge, yaw, heave)
        self.telemetry.normalized_power = {
            "H_LEFT": self._clamp(surge + yaw), "H_RIGHT": self._clamp(surge - yaw),
            "V_LEFT": self._clamp(heave), "V_RIGHT": self._clamp(heave),
        }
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