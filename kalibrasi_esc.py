"""
kalibrasi_esc.py - Kalibrasi ESC bidirectional + tes putaran motor (BANGKU SAJA)

JALANKAN DENGAN:
  - BALING-BALING DILEPAS dan motor tidak menyentuh apa pun.
  - main.py DITUTUP (port 14550 hanya bisa dipakai satu program).
  - MAVProxy di mini PC menyala, SERVO1-4_FUNCTION = 0.

  python kalibrasi_esc.py            # port sama dengan driver.py
  python kalibrasi_esc.py udpin:0.0.0.0:14550

Menu:
  1. Kalibrasi ESC  (urutan sinyal: netral -> maks -> min -> netral)
  2. Tes putaran satu motor / semua motor (untuk mengisi MOTOR_SCALE di driver.py)
  3. Kirim netral 1500 terus (cek apakah motor diam)

PENTING: urutan kalibrasi berbeda-beda antar merek ESC. Cocokkan CAL_SEQUENCE di bawah
dengan buku manual ESC-mu. Kalau manual berbeda, ubah isi CAL_SEQUENCE.
Script SELALU mengembalikan motor ke 1500 saat selesai, error, atau Ctrl+C.
"""
import sys
import threading
import time

from pymavlink import mavutil  # type: ignore[import-not-found]

CONNECTION_STRING = sys.argv[1] if len(sys.argv) > 1 else "udpin:0.0.0.0:14550"
SERVO_OUTPUTS = {"H_LEFT": 1, "H_RIGHT": 2, "V_LEFT": 3, "V_RIGHT": 4}  # sama dengan ACTUATOR_MAP di driver.py

PWM_NEUTRAL = 1500
PWM_MAX = 1900     # batas atas yang dipakai skrip ini
PWM_MIN = 1100     # batas bawah
SEND_HZ = 20

# Urutan umum ESC bidirectional 3 titik. (nilai PWM, petunjuk untuk kamu)
CAL_SEQUENCE = [
    (PWM_NEUTRAL, "Sinyal NETRAL (1500) aktif. Nyalakan daya ESC SEKARANG, tunggu bunyi bip awal selesai."),
    (PWM_MAX,     "Sinyal MAKSIMUM (1900). Tunggu ESC berbunyi tanda titik maks tersimpan."),
    (PWM_MIN,     "Sinyal MINIMUM (1100). Tunggu ESC berbunyi tanda titik min tersimpan."),
    (PWM_NEUTRAL, "Sinyal NETRAL (1500) lagi. Tunggu bunyi konfirmasi akhir. Motor harus DIAM."),
]

MAV_CMD_DO_SET_SERVO = 183
MAV_AUTOPILOT_INVALID = 8
MAV_TYPE_GCS = 6

TEST_MAX_PERCENT = 40   # batas tes putaran
TEST_SECONDS = 4


class Sender:
    """Kirim PWM ke output terpilih 20x per detik di thread terpisah."""

    def __init__(self, mav, outputs):
        self.mav = mav
        self.outputs = outputs          # daftar nomor output
        self.value = PWM_NEUTRAL
        self.running = True
        self.last_hb = 0.0
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        while self.running:
            now = time.monotonic()
            if now - self.last_hb >= 1.0:
                self.mav.mav.heartbeat_send(MAV_TYPE_GCS, MAV_AUTOPILOT_INVALID, 0, 0, 0)
                self.last_hb = now
            for out in self.outputs:
                self.mav.mav.command_long_send(
                    self.mav.target_system, self.mav.target_component,
                    MAV_CMD_DO_SET_SERVO, 0, out, self.value, 0, 0, 0, 0, 0)
            time.sleep(1.0 / SEND_HZ)

    def set(self, value):
        self.value = int(max(PWM_MIN, min(PWM_MAX, value)))

    def stop_to_neutral(self):
        self.value = PWM_NEUTRAL
        time.sleep(0.6)          # pastikan 1500 terkirim beberapa kali
        self.running = False
        self.thread.join(timeout=1.0)


def connect():
    print(f"Menghubungkan ke {CONNECTION_STRING} ...")
    mav = mavutil.mavlink_connection(CONNECTION_STRING, source_system=255)
    end = time.monotonic() + 10
    while time.monotonic() < end:
        msg = mav.recv_match(type="HEARTBEAT", blocking=True, timeout=1)
        if msg and msg.autopilot != MAV_AUTOPILOT_INVALID:
            mav.target_system = msg.get_srcSystem()
            mav.target_component = msg.get_srcComponent()
            print(f"Pixhawk terhubung (System ID {mav.target_system}).")
            return mav
    print("GAGAL: tidak ada heartbeat Pixhawk. Cek MAVProxy dan pastikan main.py ditutup.")
    sys.exit(1)


def ask_outputs():
    print("\nMotor mana?  1=H_LEFT  2=H_RIGHT  3=V_LEFT  4=V_RIGHT  a=semua")
    ans = input("Pilihan: ").strip().lower()
    if ans == "a":
        return list(SERVO_OUTPUTS.values())
    if ans in ("1", "2", "3", "4"):
        return [int(ans)]
    print("Pilihan tidak dikenal.")
    return None


def confirm_safety():
    print("\n!!! PERINGATAN KESELAMATAN !!!")
    print(" - Baling-baling HARUS dilepas. Motor tidak boleh menyentuh apa pun.")
    print(" - Siapkan pemutus daya fisik.")
    return input("Ketik  LEPAS  kalau baling-baling sudah dilepas: ").strip() == "LEPAS"


def calibrate(mav):
    outputs = ask_outputs()
    if not outputs or not confirm_safety():
        print("Dibatalkan.")
        return
    print("\nPastikan daya ESC MATI dulu. Skrip akan mulai mengirim 1500.")
    print("Urutan ini berlaku untuk banyak ESC bidirectional. Cocokkan dengan manual ESC-mu!")
    if input("Lanjut? (ya/tidak): ").strip().lower() != "ya":
        print("Dibatalkan.")
        return
    sender = Sender(mav, outputs)
    try:
        for i, (value, text) in enumerate(CAL_SEQUENCE, 1):
            sender.set(value)
            print(f"\nLangkah {i}/{len(CAL_SEQUENCE)} - PWM {value}")
            print(" ", text)
            ans = input("Tekan Enter kalau sudah, atau ketik  x  untuk batal: ").strip().lower()
            if ans == "x":
                print("Dibatalkan. Motor dikembalikan ke netral.")
                return
        print("\nSelesai. Cek dengan menu 3 (netral): motor harus diam.")
    finally:
        sender.stop_to_neutral()


def test_motor(mav):
    outputs = ask_outputs()
    if not outputs or not confirm_safety():
        print("Dibatalkan.")
        return
    sender = Sender(mav, outputs)
    try:
        print(f"\nMasukkan persen tenaga, -{TEST_MAX_PERCENT} sampai {TEST_MAX_PERCENT} "
              f"(minus = mundur). Kosongkan lalu Enter untuk selesai.")
        while True:
            ans = input("Persen: ").strip()
            if ans == "":
                break
            try:
                pct = float(ans)
            except ValueError:
                print("Masukkan angka.")
                continue
            if abs(pct) > TEST_MAX_PERCENT:
                print(f"Maksimum {TEST_MAX_PERCENT}% untuk tes.")
                continue
            pwm = PWM_NEUTRAL + pct * 4          # 100% = 400 us
            print(f"Mengirim {pwm:.0f} us selama {TEST_SECONDS} detik...")
            sender.set(pwm)
            time.sleep(TEST_SECONDS)
            sender.set(PWM_NEUTRAL)
            print("Kembali ke netral. Catat kecepatan putaran motor ini.")
    finally:
        sender.stop_to_neutral()


def hold_neutral(mav):
    outputs = list(SERVO_OUTPUTS.values())
    sender = Sender(mav, outputs)
    print("Mengirim 1500 ke semua output. Tekan Enter untuk berhenti.")
    try:
        input()
    finally:
        sender.stop_to_neutral()


def main():
    mav = connect()
    try:
        while True:
            print("\n=== KALIBRASI & TES ESC ===")
            print("1. Kalibrasi ESC")
            print("2. Tes putaran motor")
            print("3. Kirim netral 1500 (cek motor diam)")
            print("0. Keluar")
            choice = input("Pilih: ").strip()
            if choice == "1":
                calibrate(mav)
            elif choice == "2":
                test_motor(mav)
            elif choice == "3":
                hold_neutral(mav)
            elif choice == "0":
                break
    except (KeyboardInterrupt, EOFError):
        print("\nDihentikan.")
    finally:
        # jaring pengaman terakhir: pastikan semua output netral
        s = Sender(mav, list(SERVO_OUTPUTS.values()))
        s.stop_to_neutral()
        print("Semua output dikembalikan ke 1500.")


if __name__ == "__main__":
    main()
