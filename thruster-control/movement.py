"""
Modul Control Logic & Integrasi Thruster ROV (4 Thruster: 2 Horizontal, 2 Vertikal)
PIC: Diko
File: ROV_Project/thruster/movement.py
"""

from dataclasses import dataclass
import math
from pathlib import Path
import sys
import threading
import time
from typing import Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.communication import (
    BaseMovementController,
    MotionCommand,
    MoveDirection,
    PWM_MAX,
    PWM_MIN,
    PWM_NEUTRAL,
    ROVCommunicationHub,
    SystemMode,
    THRUSTER_IDS,
    ThrusterPWMCommand,
    ThrusterTelemetry,
)
from thruster.driver import MAX_THRUST, ThrusterDriver, ThrusterError


# Pemetaan nama logis thruster -> channel 1..4 pada ACTUATOR_MAP Seto
DEFAULT_CHANNEL_MAP: Dict[str, int] = {
    "H_LEFT": 1,   # Channel 1 Pixhawk: Horizontal Kiri
    "H_RIGHT": 2,  # Channel 2 Pixhawk: Horizontal Kanan
    "V_LEFT": 3,   # Channel 3 Pixhawk: Vertikal Kiri
    "V_RIGHT": 4,  # Channel 4 Pixhawk: Vertikal Kanan
}


@dataclass
class ThrusterOutput:
    """Representasi daya ternormalisasi (-1.0 s.d. 1.0) untuk 4 thruster."""
    h_left: float = 0.0
    h_right: float = 0.0
    v_left: float = 0.0
    v_right: float = 0.0

    def is_zero(self, eps: float = 1e-4) -> bool:
        return (
            abs(self.h_left) < eps
            and abs(self.h_right) < eps
            and abs(self.v_left) < eps
            and abs(self.v_right) < eps
        )

    def to_normalized_dict(self) -> Dict[str, float]:
        return {
            "H_LEFT": round(self.h_left, 3),
            "H_RIGHT": round(self.h_right, 3),
            "V_LEFT": round(self.v_left, 3),
            "V_RIGHT": round(self.v_right, 3),
        }

    def to_ordered_list(self, channel_map: Dict[str, int]) -> List[float]:
        """Mengurutkan nilai thruster menjadi [ch1, ch2, ch3, ch4] untuk driver.set_all()."""
        by_name = {
            "H_LEFT": clamp(self.h_left),
            "H_RIGHT": clamp(self.h_right),
            "V_LEFT": clamp(self.v_left),
            "V_RIGHT": clamp(self.v_right),
        }
        ordered = [0.0, 0.0, 0.0, 0.0]
        for tid, ch in channel_map.items():
            ordered[ch - 1] = by_name[tid]
        return ordered

    def to_pwm_command(self) -> ThrusterPWMCommand:
        raw_pwm = {
            "H_LEFT": thrust_to_pwm(self.h_left),
            "H_RIGHT": thrust_to_pwm(self.h_right),
            "V_LEFT": thrust_to_pwm(self.v_left),
            "V_RIGHT": thrust_to_pwm(self.v_right),
        }
        return ThrusterPWMCommand.from_dict(raw_pwm)


def clamp(value: float, min_val: float = -1.0, max_val: float = 1.0) -> float:
    return max(min_val, min(max_val, value))


def apply_deadzone(value: float, deadzone: float = 0.05) -> float:
    return 0.0 if abs(value) < deadzone else value


def thrust_to_pwm(thrust: float) -> int:
    thrust = clamp(thrust, -1.0, 1.0)
    if thrust >= 0:
        return int(round(PWM_NEUTRAL + thrust * (PWM_MAX - PWM_NEUTRAL)))
    return int(round(PWM_NEUTRAL + thrust * (PWM_NEUTRAL - PWM_MIN)))


class ROVMovementController(BaseMovementController):
    """
    Pengendali logika gerak ROV 4 Thruster yang terhubung langsung
    dengan ThrusterDriver (MAVLink Pixhawk 6C) milik Seto.
    """

    def __init__(
        self,
        driver: Optional[ThrusterDriver] = None,
        simulation_mode: bool = True,
        channel_map: Optional[Dict[str, int]] = None,
        motor_invert: Optional[Dict[str, bool]] = None,
        deadzone: float = 0.05,
        control_hz: float = 20.0,
        max_ramp_per_sec: float = 2.5,
        stream_timeout_s: float = 0.8,
        gui_timeout_s: Optional[float] = None,
    ) -> None:
        self.simulation_mode = simulation_mode
        self.driver = driver
        self.deadzone = clamp(deadzone, 0.0, 0.3)
        self.control_hz = max(5.0, control_hz)
        self.max_ramp_per_sec = max(0.1, max_ramp_per_sec)
        self.stream_timeout_s = max(0.2, stream_timeout_s)
        self.gui_timeout_s = gui_timeout_s

        self.channel_map: Dict[str, int] = dict(DEFAULT_CHANNEL_MAP)
        if channel_map:
            self.channel_map.update(channel_map)
        self._validate_channel_map()

        self.motor_invert: Dict[str, bool] = {tid: False for tid in THRUSTER_IDS}
        if motor_invert:
            for tid, is_inv in motor_invert.items():
                if tid not in THRUSTER_IDS:
                    raise KeyError(f"ID thruster tidak valid pada motor_invert: '{tid}'")
                self.motor_invert[tid] = bool(is_inv)

        self._lock = threading.RLock()
        self._sim_armed: bool = simulation_mode
        self._emergency_locked: bool = False
        self.heave_trim: float = 0.0

        self.active_command: str = MoveDirection.STOP.value
        self.active_source: str = "NONE"
        self.target_output = ThrusterOutput()
        self.current_output = ThrusterOutput()
        self.last_error: Optional[str] = None
        self._last_cmd_time: float = time.monotonic()

        self._stop_loop = threading.Event()
        self._control_thread = threading.Thread(
            target=self._control_loop,
            name="movement-control-loop",
            daemon=True,
        )
        self._control_thread.start()

    def _validate_channel_map(self) -> None:
        if set(self.channel_map.keys()) != set(THRUSTER_IDS):
            raise ValueError(f"channel_map harus memuat tepat key: {THRUSTER_IDS}")
        if sorted(self.channel_map.values()) != [1, 2, 3, 4]:
            raise ValueError(
                f"Nilai channel_map harus permutasi [1, 2, 3, 4], diterima: {list(self.channel_map.values())}"
            )

    @property
    def is_armed(self) -> bool:
        if self.driver is not None:
            return self.driver.armed
        return self._sim_armed

    def connect_and_arm(self, force_arm: bool = False) -> bool:
        """Membuka koneksi Pixhawk via driver Seto dan melakukan ARM."""
        if self.driver is not None:
            try:
                if not self.driver.get_state().get("connected", False):
                    self.driver.connect()
                ok = self.driver.arm(force=force_arm)
            except ThrusterError as exc:
                self.last_error = str(exc)
                return False

            if not ok:
                self.last_error = "Pixhawk menolak ARM. Cek safety switch atau aktifkan --force-arm."
                return False

        with self._lock:
            self._sim_armed = True
            self._emergency_locked = False
            self.last_error = None
        return True

    def disarm(self, force: bool = False) -> None:
        with self._lock:
            self.target_output = ThrusterOutput()
            self.current_output = ThrusterOutput()
            self.heave_trim = 0.0
            self.active_command = "DISARMED"
            self.active_source = "NONE"
        if self.driver is not None:
            try:
                self.driver.disarm(force=force)
            except ThrusterError as exc:
                self.last_error = str(exc)
        self._sim_armed = False

    def close(self) -> None:
        self._stop_loop.set()
        if self._control_thread.is_alive():
            self._control_thread.join(timeout=1.5)
        if self.driver is not None:
            self.driver.disconnect()

    def set_motor_invert(self, thruster_id: str, inverted: bool) -> None:
        tid = thruster_id.strip().upper()
        if tid not in THRUSTER_IDS:
            raise KeyError(f"ID thruster '{thruster_id}' tidak dikenali. Gunakan: {THRUSTER_IDS}")
        with self._lock:
            self.motor_invert[tid] = bool(inverted)

    def toggle_motor_invert(self, thruster_id: str) -> bool:
        tid = thruster_id.strip().upper()
        if tid not in THRUSTER_IDS:
            raise KeyError(f"ID thruster '{thruster_id}' tidak dikenali. Gunakan: {THRUSTER_IDS}")
        with self._lock:
            self.motor_invert[tid] = not self.motor_invert[tid]
            return self.motor_invert[tid]

    def adjust_heave_trim(self, delta: float) -> float:
        with self._lock:
            self.heave_trim = round(clamp(self.heave_trim + delta, -0.4, 0.4), 3)
            return self.heave_trim

    def reset_heave_trim(self) -> float:
        with self._lock:
            self.heave_trim = 0.0
            return self.heave_trim

    def validate_motion_command(self, cmd: MotionCommand) -> MotionCommand:
        if not isinstance(cmd, MotionCommand):
            raise TypeError(f"Input harus berupa objek MotionCommand, diterima: {type(cmd).__name__}")

        if not isinstance(cmd.direction, MoveDirection):
            try:
                cmd.direction = MoveDirection(str(cmd.direction).strip().upper())
            except ValueError as exc:
                valid_dirs = [d.value for d in MoveDirection]
                raise ValueError(f"Arah gerak '{cmd.direction}' tidak valid. Pilihan: {valid_dirs}") from exc

        for name, val in (("speed", cmd.speed), ("surge", cmd.surge), ("yaw", cmd.yaw), ("heave", cmd.heave)):
            if not isinstance(val, (int, float)) or isinstance(val, bool) or not math.isfinite(val):
                raise ValueError(f"Nilai '{name}' harus berupa angka valid, diterima: {val}")

        cmd.validate()
        return cmd

    def compute_mixing(self, surge: float = 0.0, yaw: float = 0.0, heave: float = 0.0) -> ThrusterOutput:
        surge = apply_deadzone(clamp(surge), self.deadzone)
        yaw = apply_deadzone(clamp(yaw), self.deadzone)
        heave_input = apply_deadzone(clamp(heave), self.deadzone)
        effective_heave = clamp(heave_input + self.heave_trim)

        raw_thrust = {
            "H_LEFT": clamp(surge + yaw),
            "H_RIGHT": clamp(surge - yaw),
            "V_LEFT": effective_heave,
            "V_RIGHT": effective_heave,
        }

        final_thrust = {
            tid: (-val if self.motor_invert[tid] else val)
            for tid, val in raw_thrust.items()
        }

        return ThrusterOutput(
            h_left=final_thrust["H_LEFT"],
            h_right=final_thrust["H_RIGHT"],
            v_left=final_thrust["V_LEFT"],
            v_right=final_thrust["V_RIGHT"],
        )

    def handle_motion_command(self, cmd: MotionCommand) -> ThrusterTelemetry:
        valid_cmd = self.validate_motion_command(cmd)
        source = (valid_cmd.source or "GUI").strip().upper()

        with self._lock:
            if self._emergency_locked:
                if valid_cmd.direction == MoveDirection.STOP:
                    self._emergency_locked = False
                    self.active_command = MoveDirection.STOP.value
                    self.active_source = source
                    self.last_error = None
                else:
                    self.last_error = "Terkunci oleh EMERGENCY_STOP. Tekan STOP untuk mereset."
                return self.get_telemetry()

            if not self.is_armed:
                self.last_error = "Perintah ditolak: thruster masih dalam kondisi DISARMED."
                self.target_output = ThrusterOutput()
                self.current_output = ThrusterOutput()
                self.active_command = "DISARMED_HOLD"
                return self.get_telemetry()

            if source in ("JOYSTICK", "CV_AUTO") and valid_cmd.direction == MoveDirection.VECTOR:
                is_stick_neutral = (
                    abs(valid_cmd.surge) < self.deadzone
                    and abs(valid_cmd.yaw) < self.deadzone
                    and abs(valid_cmd.heave) < self.deadzone
                )
                if is_stick_neutral and self.active_source == "GUI":
                    return self.get_telemetry()

            self._last_cmd_time = time.monotonic()
            self.active_source = source
            self.last_error = None
            spd = apply_deadzone(valid_cmd.speed, self.deadzone)

            direction_map = {
                MoveDirection.MAJU:   (spd, 0.0, 0.0),
                MoveDirection.MUNDUR: (-spd, 0.0, 0.0),
                MoveDirection.KANAN:  (0.0, spd, 0.0),
                MoveDirection.KIRI:   (0.0, -spd, 0.0),
                MoveDirection.NAIK:   (0.0, 0.0, spd),
                MoveDirection.TURUN:  (0.0, 0.0, -spd),
                MoveDirection.STOP:   (0.0, 0.0, 0.0),
            }

            if valid_cmd.direction == MoveDirection.VECTOR:
                surge, yaw, heave = valid_cmd.surge, valid_cmd.yaw, valid_cmd.heave
                self.target_output = self.compute_mixing(surge=surge, yaw=yaw, heave=heave)
                self.active_command = f"VECTOR(surge={surge:.2f}, yaw={yaw:.2f}, heave={heave:.2f})"
                self._step_ramp(1.0 / self.control_hz)
            else:
                surge, yaw, heave = direction_map[valid_cmd.direction]
                self.target_output = self.compute_mixing(surge=surge, yaw=yaw, heave=heave)
                self.active_command = (
                    MoveDirection.STOP.value
                    if valid_cmd.direction == MoveDirection.STOP
                    else f"{valid_cmd.direction.value} ({spd * 100:.0f}%)"
                )
                if valid_cmd.direction == MoveDirection.STOP:
                    self.heave_trim = 0.0
                    self.current_output = ThrusterOutput()
                else:
                    self._step_ramp(1.0 / self.control_hz)

            self._push_to_driver()
            return self.get_telemetry()

    def emergency_stop(self) -> ThrusterTelemetry:
        with self._lock:
            self._emergency_locked = True
            self.heave_trim = 0.0
            self.active_command = "EMERGENCY_STOP"
            self.active_source = "EMERGENCY"
            self.target_output = ThrusterOutput()
            self.current_output = ThrusterOutput()
            self.last_error = None
            if self.driver is not None:
                try:
                    self.driver.stop_all()
                except ThrusterError as exc:
                    self.last_error = str(exc)
            return self.get_telemetry()

    def get_telemetry(self) -> ThrusterTelemetry:
        with self._lock:
            pwm_cmd = self.current_output.to_pwm_command()
            hw_connected = False
            is_sim = self.simulation_mode
            err = self.last_error

            if self.driver is not None:
                drv_state = self.driver.get_state()
                hw_connected = bool(drv_state.get("connected", False)) and not drv_state.get("simulate", True)
                is_sim = bool(drv_state.get("simulate", self.simulation_mode))
                if drv_state.get("timed_out") and err is None:
                    err = "Driver Seto melaporkan COMMAND_TIMEOUT_S."

            return ThrusterTelemetry(
                mode=SystemMode.SIMULATION if is_sim else SystemMode.HARDWARE,
                armed=self.is_armed,
                hardware_connected=hw_connected,
                active_command=self.active_command,
                normalized_power=self.current_output.to_normalized_dict(),
                pwm_values=pwm_cmd.to_dict(),
                last_error=err,
                timestamp=time.time(),
            )

    def _step_ramp(self, dt: float) -> None:
        max_delta = self.max_ramp_per_sec * dt
        self.current_output = ThrusterOutput(
            h_left=self.current_output.h_left + clamp(self.target_output.h_left - self.current_output.h_left, -max_delta, max_delta),
            h_right=self.current_output.h_right + clamp(self.target_output.h_right - self.current_output.h_right, -max_delta, max_delta),
            v_left=self.current_output.v_left + clamp(self.target_output.v_left - self.current_output.v_left, -max_delta, max_delta),
            v_right=self.current_output.v_right + clamp(self.target_output.v_right - self.current_output.v_right, -max_delta, max_delta),
        )

    def _push_to_driver(self) -> None:
        if self.driver is None:
            return
        try:
            if self.current_output.is_zero() and self.target_output.is_zero():
                self.driver.stop_all()
            else:
                ordered = self.current_output.to_ordered_list(self.channel_map)
                self.driver.set_all(*ordered)
        except (ThrusterError, ValueError) as exc:
            self.last_error = f"Driver error: {exc}"

    def _control_loop(self) -> None:
        period = 1.0 / self.control_hz
        last_time = time.monotonic()

        while not self._stop_loop.wait(period):
            now = time.monotonic()
            dt = min(0.2, now - last_time)
            last_time = now

            with self._lock:
                if not self.is_armed:
                    continue

                if self.active_source in ("JOYSTICK", "CV_AUTO") and not self.target_output.is_zero():
                    if now - self._last_cmd_time > self.stream_timeout_s:
                        self.last_error = f"Failsafe aktif: sinyal {self.active_source} terputus > {self.stream_timeout_s}s"
                        self.active_command = "WATCHDOG_STOP"
                        self.active_source = "NONE"
                        self.target_output = ThrusterOutput()
                        self.current_output = ThrusterOutput()
                        self._push_to_driver()
                        continue

                if self.gui_timeout_s is not None and self.active_source == "GUI" and not self.target_output.is_zero():
                    if now - self._last_cmd_time > self.gui_timeout_s:
                        self.active_command = "GUI_TIMEOUT_STOP"
                        self.active_source = "NONE"
                        self.target_output = ThrusterOutput()
                        self.current_output = ThrusterOutput()
                        self._push_to_driver()
                        continue

                self._step_ramp(dt)
                self._push_to_driver()
