<<<<<<< HEAD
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
=======
"""
ROV Project - GUI Controller (Anggota 2)
File: gui/gui_controller.py

Mockup GUI dan event handler mandiri menggunakan Tkinter.
Mode simulasi aktif secara default. Tidak ada perintah yang dikirim ke
hardware kecuali adapter backend nyata diberikan secara eksplisit.

Integrasi yang disiapkan:
- send_movement(direction, speed): callback ke modul movement.py
- send_stop(): callback berhenti
- send_mode(mode): callback perubahan mode
- update_video(frame): menerima frame dari computer_vision/vision.py
- update_detection(data): menerima hasil deteksi CV

Arah gerakan yang digunakan sebagai kontrak awal:
forward, backward, left, right, up, down, yaw_left, yaw_right, stop
Silakan sepakati nama perintah ini dengan Anggota 3, 4, dan 5.
"""

from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox
from typing import Any, Callable, Optional


MovementCallback = Callable[[str, int], None]
StopCallback = Callable[[], None]
ModeCallback = Callable[[str], None]


class CameraWorker(threading.Thread):
    """Thread yang membaca kamera terus-menerus lalu mengirim frame ke GUI."""

    def __init__(self, index: int, on_frame: Callable[[Any], None],
                 on_error: Callable[[str], None]) -> None:
        super().__init__(daemon=True)
        self.index = index
        self.on_frame = on_frame
        self.on_error = on_error
        self._stop_event = threading.Event()

    def stop(self) -> None:
        self._stop_event.set()

    def run(self) -> None:
        try:
            import cv2
        except ImportError:
            self.on_error("opencv-python belum terinstall")
            return

        cap = cv2.VideoCapture(self.index)
        if not cap.isOpened():
            self.on_error(f"Kamera index {self.index} tidak bisa dibuka")
            return

        while not self._stop_event.is_set():
            ok, frame = cap.read()
            if not ok:
                self.on_error("Gagal membaca frame dari kamera")
                break
            self.on_frame(frame)
            time.sleep(0.03)  # sekitar 30 FPS

        cap.release()


class GUIController:
    """Mengelola event GUI dan meneruskan perintah ke backend."""

    def __init__(
        self,
        root: tk.Tk,
        send_movement: Optional[MovementCallback] = None,
        send_stop: Optional[StopCallback] = None,
        send_mode: Optional[ModeCallback] = None,
        simulation: bool = True,
    ) -> None:
        self.root = root
        self.simulation = simulation

        # Callback None berarti simulasi/log saja, bukan kontrol hardware.
        self.movement_callback = send_movement
        self.stop_callback = send_stop
        self.mode_callback = send_mode

        self.connected = False
        self.control_mode = "MANUAL"
        self.speed = tk.IntVar(value=50)
        self.status_text = tk.StringVar(value="DISCONNECTED")
        self.mode_text = tk.StringVar(value=self.control_mode)
        self.detection_text = tk.StringVar(value="Belum ada data deteksi.")
        self.last_command_text = tk.StringVar(value="Belum ada perintah.")
        self.video_text = tk.StringVar(value="VIDEO FEED\nMenunggu kamera...")
        self.event_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.active_direction: Optional[str] = None

        # Kamera (G9)
        self.camera_index = tk.IntVar(value=0)
        self.camera_worker: Optional[CameraWorker] = None
        self._latest_frame: Any = None

        self._build_gui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(100, self._process_event_queue)

    # -------------------- GUI --------------------

    def _build_gui(self) -> None:
        self.root.title("ROV Control Station - Mockup")
        self.root.geometry("1050x700")
        self.root.minsize(850, 600)

        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)

        header = ttk.Frame(main)
        header.pack(fill="x", pady=(0, 10))
        ttk.Label(
            header, text="ROV CONTROL STATION",
            font=("Arial", 18, "bold")
        ).pack(side="left")
        ttk.Label(
            header, text="GUI Controller | Anggota 2",
            font=("Arial", 10)
        ).pack(side="right")

        status_frame = ttk.LabelFrame(main, text="Status Sistem", padding=8)
        status_frame.pack(fill="x", pady=(0, 10))

        ttk.Label(status_frame, text="Koneksi:").pack(side="left")
        ttk.Label(
            status_frame, textvariable=self.status_text,
            font=("Arial", 10, "bold")
        ).pack(side="left", padx=(5, 18))

        ttk.Label(status_frame, text="Mode:").pack(side="left")
        ttk.Label(
            status_frame, textvariable=self.mode_text,
            font=("Arial", 10, "bold")
        ).pack(side="left", padx=5)

        ttk.Button(
            status_frame, text="Connect", command=self.connect_rov
        ).pack(side="right", padx=4)
        ttk.Button(
            status_frame, text="Disconnect", command=self.disconnect_rov
        ).pack(side="right", padx=4)

        content = ttk.Frame(main)
        content.pack(fill="both", expand=True)
        content.columnconfigure(0, weight=3)
        content.columnconfigure(1, weight=2)
        content.rowconfigure(0, weight=1)

        # Panel video
        left = ttk.Frame(content)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        left.rowconfigure(0, weight=3)
        left.rowconfigure(1, weight=2)
        left.columnconfigure(0, weight=1)

        video_panel = ttk.LabelFrame(left, text="Video ROV", padding=8)
        video_panel.grid(row=0, column=0, sticky="nsew", pady=(0, 8))
        video_panel.rowconfigure(0, weight=1)
        video_panel.columnconfigure(0, weight=1)

        self.video_label = tk.Label(
            video_panel, textvariable=self.video_text,
            bg="black", fg="white", font=("Arial", 14), justify="center"
        )
        self.video_label.grid(row=0, column=0, sticky="nsew")

        # Panel hasil deteksi
        detection_panel = ttk.LabelFrame(left, text="Hasil Deteksi CV", padding=8)
        detection_panel.grid(row=1, column=0, sticky="nsew")
        ttk.Label(
            detection_panel, textvariable=self.detection_text,
            justify="left", wraplength=500
        ).pack(anchor="nw")

        # Panel kontrol (kanan)
        right = ttk.Frame(content)
        right.grid(row=0, column=1, sticky="nsew")

        move_panel = ttk.LabelFrame(right, text="Kontrol Gerak", padding=8)
        move_panel.pack(fill="x", pady=(0, 8))
        for c in range(3):
            move_panel.columnconfigure(c, weight=1)

        buttons = [
            ("Yaw Kiri", "yaw_left", 0, 0),
            ("Maju", "forward", 0, 1),
            ("Yaw Kanan", "yaw_right", 0, 2),
            ("Kiri", "left", 1, 0),
            ("STOP", "stop", 1, 1),
            ("Kanan", "right", 1, 2),
            ("Naik", "up", 2, 0),
            ("Mundur", "backward", 2, 1),
            ("Turun", "down", 2, 2),
        ]
        for text, direction, r, c in buttons:
            ttk.Button(
                move_panel, text=text,
                command=lambda d=direction: self.on_move(d)
            ).grid(row=r, column=c, sticky="nsew", padx=3, pady=3, ipady=8)

        # Kecepatan
        speed_panel = ttk.LabelFrame(right, text="Kecepatan (%)", padding=8)
        speed_panel.pack(fill="x", pady=(0, 8))
        tk.Scale(
            speed_panel, from_=0, to=100, orient="horizontal",
            variable=self.speed
        ).pack(fill="x")

        # Mode
        mode_panel = ttk.LabelFrame(right, text="Mode Kontrol", padding=8)
        mode_panel.pack(fill="x", pady=(0, 8))
        self.mode_box = ttk.Combobox(
            mode_panel, values=["MANUAL", "AUTO"], state="readonly"
        )
        self.mode_box.set(self.control_mode)
        self.mode_box.pack(fill="x")
        self.mode_box.bind("<<ComboboxSelected>>", self.on_mode_change)

        # Kamera (G9)
        cam_panel = ttk.LabelFrame(right, text="Kamera", padding=8)
        cam_panel.pack(fill="x", pady=(0, 8))
        ttk.Label(cam_panel, text="Index:").pack(side="left")
        ttk.Spinbox(
            cam_panel, from_=0, to=5, width=4, textvariable=self.camera_index
        ).pack(side="left", padx=(4, 10))
        ttk.Button(
            cam_panel, text="Start Kamera", command=self.start_camera
        ).pack(side="left", padx=3)
        ttk.Button(
            cam_panel, text="Stop Kamera", command=self.stop_camera
        ).pack(side="left", padx=3)

        # Perintah terakhir
        cmd_panel = ttk.LabelFrame(right, text="Perintah Terakhir", padding=8)
        cmd_panel.pack(fill="x")
        ttk.Label(cmd_panel, textvariable=self.last_command_text).pack(anchor="w")

        # Shortcut: spasi = STOP
        self.root.bind("<space>", lambda e: self.on_stop())

    # -------------------- Event handler --------------------

    def connect_rov(self) -> None:
        self.connected = True
        label = "CONNECTED (SIMULASI)" if self.simulation else "CONNECTED"
        self.status_text.set(label)

    def disconnect_rov(self) -> None:
        self.on_stop()
        self.connected = False
        self.status_text.set("DISCONNECTED")

    def on_move(self, direction: str) -> None:
        if direction == "stop":
            self.on_stop()
            return
        if not self.connected:
            messagebox.showwarning("Belum terhubung", "Klik Connect dulu.")
            return
        speed = self.speed.get()
        if self.movement_callback:
            self.movement_callback(direction, speed)
        self.last_command_text.set(f"{direction} (speed {speed}%)")
        print(f"[GUI] {direction} speed={speed}")

    def on_stop(self) -> None:
        if self.stop_callback:
            self.stop_callback()
        self.last_command_text.set("stop")
        print("[GUI] stop")

    def on_mode_change(self, event=None) -> None:
        self.control_mode = self.mode_box.get()
        self.mode_text.set(self.control_mode)
        if self.mode_callback:
            self.mode_callback(self.control_mode)
        print(f"[GUI] mode={self.control_mode}")

    def on_close(self) -> None:
        self.stop_camera()
        self.on_stop()
        self.root.destroy()

    # -------------------- Kamera (G9) --------------------

    def start_camera(self) -> None:
        if self.camera_worker and self.camera_worker.is_alive():
            return  # sudah berjalan
        self.video_text.set("Membuka kamera...")
        self.camera_worker = CameraWorker(
            self.camera_index.get(),
            on_frame=self.update_video,
            on_error=self._camera_error,
        )
        self.camera_worker.start()

    def stop_camera(self) -> None:
        if self.camera_worker:
            self.camera_worker.stop()
            self.camera_worker = None
        self._latest_frame = None
        self.video_label.configure(image="")
        self.video_label.image = None
        self.video_text.set("VIDEO FEED\nKamera dimatikan")

    def _camera_error(self, message: str) -> None:
        # Dipanggil dari thread kamera, jadi lewat queue
        self.event_queue.put(("camera_error", message))

    # -------------------- Dipanggil modul lain --------------------

    def update_video(self, frame: Any) -> None:
        """Dipanggil dari vision.py / thread kamera. Aman dari thread lain.
        Hanya frame terbaru yang disimpan supaya GUI tidak lag."""
        self._latest_frame = frame

    def update_detection(self, data: Any) -> None:
        """Dipanggil dari vision.py untuk hasil deteksi."""
        self.event_queue.put(("detection", data))

    def _process_event_queue(self) -> None:
        try:
            while True:
                kind, payload = self.event_queue.get_nowait()
                if kind == "detection":
                    self.detection_text.set(str(payload))
                elif kind == "camera_error":
                    self.stop_camera()
                    self.video_text.set(f"ERROR\n{payload}")
        except queue.Empty:
            pass

        frame = self._latest_frame
        if frame is not None:
            self._latest_frame = None
            self._show_frame(frame)

        self.root.after(30, self._process_event_queue)

    def _show_frame(self, frame: Any) -> None:
        # Frame OpenCV (BGR) diubah jadi gambar Tkinter (butuh opencv-python & Pillow)
        try:
            import cv2
            from PIL import Image, ImageTk
        except ImportError:
            self.video_text.set("Install opencv-python & Pillow\nuntuk tampilkan video")
            return

        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        img = Image.fromarray(rgb)

        # Sesuaikan ukuran dengan panel, tetap menjaga rasio gambar
        w = max(self.video_label.winfo_width(), 320)
        h = max(self.video_label.winfo_height(), 240)
        img.thumbnail((w, h))

        photo = ImageTk.PhotoImage(img)
        self.video_label.configure(image=photo, text="")
        self.video_label.image = photo  # simpan supaya tidak hilang


if __name__ == "__main__":
    root = tk.Tk()
    app = GUIController(root)
    root.mainloop()
>>>>>>> origin/main
