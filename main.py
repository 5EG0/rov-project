import logging
import os
import sys

# Pastikan folder root ada di dalam sys.path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# WAJIB sebelum PyQt5 (torch harus dimuat duluan di Windows)
from computer_vision.vision import VisionSystem

from PyQt5.QtWidgets import QApplication  # type: ignore[reportMissingImports]

from backend.communication import ROVCommunicationHub
from gui.gui_controller import GUIController
from gui.rov_gui import ROVMainWindow
from thruster_control.driver import ThrusterDriver
from thruster_control.movement import MovementController

# Ganti angka 0 dengan nomor kamera lain atau alamat stream (RTSP/HTTP) kamera ROV
CAMERA_SOURCE = "http://192.168.1.199:8080/video"
MODEL_PATH = "best.pt"   # dicari di folder proyek


def main():
    logging.basicConfig(level=logging.INFO)
    print("=" * 50)
    print(" 🚀 MEMULAI SISTEM KENDALI ROV 🚀")
    print("=" * 50)

    # ---------------------------------------------------------
    # 1. INISIASI PUSAT KOMUNIKASI (HUB)
    # ---------------------------------------------------------
    hub = ROVCommunicationHub()

    # ---------------------------------------------------------
    # 2. INISIASI HARDWARE (THRUSTER & DRIVER)
    # ---------------------------------------------------------
    print("[Setup] Menghubungkan ke MAVProxy (UDP 14550)...")
    # simulate=False artinya kita mencoba konek ke MAVProxy
    # Jika MAVProxy belum nyala, GUI tetap terbuka; pakai tombol KONEK ULANG PIXHAWK
    drv = ThrusterDriver(simulate=False)

    if not drv.connect():
        print("⚠️ [PERINGATAN] Gagal terhubung ke MAVProxy/Pixhawk.")
        print("⚠️ Pastikan MAVProxy sudah berjalan, lalu tekan KONEK ULANG PIXHAWK di GUI.")

    mover = MovementController(drv)
    hub.register_movement_controller(mover)

    # ---------------------------------------------------------
    # 3. INISIASI COMPUTER VISION (KAMERA)
    # ---------------------------------------------------------
    print("[Setup] Menyalakan Kamera / Computer Vision...")
    vision = VisionSystem(hub, camera_source=CAMERA_SOURCE, model_path=MODEL_PATH)
    vision.start()

    # ---------------------------------------------------------
    # 4. INISIASI GUI (TAMPILAN)
    # ---------------------------------------------------------
    print("[Setup] Membuka Dashboard GUI...")
    app = QApplication(sys.argv)

    # Buat jembatan (Controller) yang menghubungkan GUI ke Hub
    gui_controller = GUIController(hub, drv)

    # Buka Jendela Utama
    window = ROVMainWindow(gui_controller)
    for level, text in drv.pop_events():      # pesan saat konek awal
        window.add_log(level, text)
    window.showMaximized()

    # ---------------------------------------------------------
    # 5. JALANKAN APLIKASI
    # ---------------------------------------------------------
    print("✅ SISTEM SIAP. Tekan tombol ARM di layar untuk mulai.")

    try:
        exit_code = app.exec_()
    except KeyboardInterrupt:
        print("\n[System] Dihentikan oleh pengguna (Ctrl+C).")
        exit_code = 0
    finally:
        # ---------------------------------------------------------
        # 6. CLEANUP (BERSIH-BERSIH SAAT DITUTUP)
        # ---------------------------------------------------------
        print("[Shutdown] Mematikan sistem...")
        vision.stop()
        drv.stop_all()
        drv.disarm()
        drv.disconnect()
        print("✅ Sistem dimatikan dengan aman.")

    sys.exit(exit_code)


if __name__ == "__main__":
    # Matikan warning dari Pygame (seperti "Hello from pygame")
    os.environ['PYGAME_HIDE_SUPPORT_PROMPT'] = "hide"

    main()
