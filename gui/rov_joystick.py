import platform
import threading
import time

try:
    import importlib
    pygame = importlib.import_module("pygame")
except ImportError:
    pygame = None

class JoystickThread(threading.Thread):
    def __init__(self, on_axes_callback, on_button_callback):
        super().__init__(daemon=True)
        self.on_axes = on_axes_callback
        self.on_button = on_button_callback
        self.running = False
        
        # Konfigurasi sensitivitas
        self.DEADZONE = 0.08  # Abaikan gerakan di bawah 8%
        self.EXPO = 0.35      # Semakin tinggi, semakin halus di tengah

    def _shape(self, v):
        """
        Fungsi untuk menerapkan deadzone dan kurva respon (expo).
        Membuat gerakan analog terasa lebih presisi dan tidak 'kasar'.
        """
        if abs(v) < self.DEADZONE:
            return 0.0
        sign = 1.0 if v > 0 else -1.0
        # Skala ulang nilai setelah deadzone
        v = (abs(v) - self.DEADZONE) / (1.0 - self.DEADZONE)
        # Terapkan kurva expo
        v = (1 - self.EXPO) * v + self.EXPO * v ** 3
        return sign * min(1.0, v)

    def run(self):
        if not pygame:
            print("[Joystick] ⚠ Library pygame tidak terpasang. Jalankan: pip install pygame")
            return

        pygame.init()
        pygame.joystick.init()

        if pygame.joystick.get_count() == 0:
            print("[Joystick] ⚠ Tidak ada joystick terdeteksi. Kontrol menggunakan mouse tetap bisa dilakukan.")
            return

        joy = pygame.joystick.Joystick(0)
        joy.init()
        print(f"[Joystick] ✅ Terhubung: {joy.get_name()}")

        # Mapping sumbu (Axis) berdasarkan OS
        # Umumnya: 0=KiriX, 1=KiriY, 2=KananX, 3=KananY
        # Linux (Xbox) kadang menempatkan trigger di axis 4/5
        if platform.system() == "Linux":
            ax_yaw, ax_surge, ax_heave = 0, 1, 4
        else:
            ax_yaw, ax_surge, ax_heave = 0, 1, 3

        self.running = True
        while self.running:
            # Wajib dipanggil agar pygame membaca event terbaru
            pygame.event.pump()
            
            # 1. Baca Event Tombol
            for ev in pygame.event.get():
                if ev.type == pygame.JOYBUTTONDOWN:
                    self.on_button(ev.button, True)
                elif ev.type == pygame.JOYBUTTONUP:
                    self.on_button(ev.button, False)
                elif ev.type == pygame.JOYDEVICEREMOVED:
                    print("[Joystick] ❌ Joystick terlepas!")
                    self.running = False
                    break

            if not self.running:
                break

            # 2. Baca Pergerakan Stik (Analog)
            try:
                # Pygame Y-axis negatif berarti ke atas, jadi kita balik (-) 
                # agar Maju/Naik bernilai positif
                surge = self._shape(-joy.get_axis(ax_surge))
                yaw   = self._shape(joy.get_axis(ax_yaw))
                heave = self._shape(-joy.get_axis(ax_heave))
                
                # Kirim data ke Controller
                self.on_axes(surge, yaw, heave)
            except pygame.error:
                print("[Joystick] ❌ Gagal membaca axis joystick.")
                break

            # Beri jeda agar CPU tidak bekerja 100% (sekitar 30 FPS)
            time.sleep(0.03)

    def stop(self):
        """Menghentikan thread dengan aman"""
        self.running = False