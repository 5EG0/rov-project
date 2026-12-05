"""Pembaca joystick (mapping sama dengan intern.py).

Perbaikan: kalau stick sedang didorong saat joystick tercolok, kalibrasi
menunggu sampai stick dilepas. Sebelumnya titik tengah jadi salah dan
melepas stick terbaca sebagai gerak penuh ke arah sebaliknya.
"""
import math
import os
import sys
import threading
import time

os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "hide")
os.environ.setdefault("SDL_NO_SIGNAL_HANDLERS", "1")   # Ctrl+C / kill tetap bisa menutup program

IMPORT_ERROR = None
try:
    import pygame
except (ImportError, OSError) as exc:   # OSError: DLL diblokir
    pygame, IMPORT_ERROR = None, exc

AXIS_FWD, INV_FWD = 1, True      # stick kiri atas/bawah  = maju/mundur
AXIS_ROLL, INV_ROLL = 0, False   # stick kiri kiri/kanan  = roll (miring) kiri/kanan
AXIS_YAW, INV_YAW = 2, False     # stick kanan kiri/kanan = putar (yaw) kiri/kanan
AXIS_UP, INV_UP = 3, True        # stick kanan atas/bawah = naik/turun
DEADZONE = 0.15
CENTER_TOL = 0.30                # kalibrasi hanya kalau semua stick di dekat tengah
AXES = (AXIS_FWD, AXIS_YAW, AXIS_UP, AXIS_ROLL)


def norm_axis(raw, center, inv):
    c = raw - center
    if abs(c) < DEADZONE:
        return 0.0
    v = math.copysign(min(1.0, (abs(c) - DEADZONE) / (1 - DEADZONE)), c)
    return -v if inv else v


class JoystickThread(threading.Thread):
    def __init__(self, on_axes_callback, on_button_callback, on_status_callback=None):
        super().__init__(daemon=True)
        self.on_axes = on_axes_callback
        self.on_button = on_button_callback
        self.on_status = on_status_callback     # dipanggil dengan nama joystick / None
        self.running = True

    def _status(self, name):
        if self.on_status:
            self.on_status(name)

    def run(self):
        if not pygame:
            print(f"[Joystick] pygame tidak bisa diimport oleh: {sys.executable}")
            print(f"[Joystick] Detail: {IMPORT_ERROR}")
            self._status(None)
            return
        try:
            pygame.init()
            pygame.joystick.init()
            waiting_shown = False
            while self.running:
                pygame.event.pump()
                if pygame.joystick.get_count() == 0:
                    if not waiting_shown:
                        print("[Joystick] Belum terdeteksi, menunggu controller dicolok...")
                        self._status(None)
                        waiting_shown = True
                    time.sleep(1.0)
                    continue
                self._read(pygame.joystick.Joystick(0))
                self._status(None)
                waiting_shown = False
        except Exception as exc:
            print(f"[Joystick] Error: {type(exc).__name__}: {exc}")
        finally:
            self.on_axes(0.0, 0.0, 0.0, 0.0)
            self._status(None)

    def _handle_events(self):
        """Teruskan tombol. False kalau joystick terlepas."""
        for ev in pygame.event.get():
            if ev.type == pygame.JOYBUTTONDOWN:
                print(f"[Joystick] Tombol {ev.button}")
                self.on_button(ev.button, True)
            elif ev.type == pygame.JOYDEVICEREMOVED:
                print("[Joystick] Joystick terlepas!")
                return False
        return True

    def _wait_centered(self, axis) -> bool:
        """Tunggu semua stick dilepas sebelum kalibrasi. Motor tetap netral."""
        last_msg = 0.0
        while self.running:
            if not self._handle_events():
                return False
            off = [a for a in AXES if abs(axis(a)) > CENTER_TOL]
            if not off:
                return True
            if time.monotonic() - last_msg > 2.0:
                print(f"[Joystick] Stick belum di tengah (axis {off}). Lepaskan stick dulu...")
                last_msg = time.monotonic()
            self.on_axes(0.0, 0.0, 0.0, 0.0)
            time.sleep(0.05)
        return False

    def _read(self, joy):
        """Baca satu controller sampai terlepas."""
        joy.init()
        name = joy.get_name()
        print(f"[Joystick] Terhubung: {name} "
              f"(axis={joy.get_numaxes()}, tombol={joy.get_numbuttons()})")

        def axis(i):
            return joy.get_axis(i) if i < joy.get_numaxes() else 0.0

        try:
            # kalibrasi titik tengah: jangan sentuh stick saat ini
            time.sleep(0.2)
            pygame.event.pump()
            if not self._wait_centered(axis):
                return
            centers = {a: axis(a) for a in AXES}
            self._status(name)
            while self.running:
                if not self._handle_events():
                    return
                self.on_axes(norm_axis(axis(AXIS_FWD), centers[AXIS_FWD], INV_FWD),
                             norm_axis(axis(AXIS_YAW), centers[AXIS_YAW], INV_YAW),
                             norm_axis(axis(AXIS_UP), centers[AXIS_UP], INV_UP),
                             norm_axis(axis(AXIS_ROLL), centers[AXIS_ROLL], INV_ROLL))
                time.sleep(0.03)
        finally:
            self.on_axes(0.0, 0.0, 0.0, 0.0)

    def stop(self):
        self.running = False
