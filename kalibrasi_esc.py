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
  4. Cari titik diam satu motor (kalau motor tetap berputar di 1500 / saat DISARM)
  5. Uji lepas sinyal 0 us (apakah tombol MATI TOTAL benar-benar menghentikan motor)
  6. Samakan kecepatan 4 motor (jalan bersamaan, atur skala tiap motor, hasilnya tinggal ditempel ke driver.py)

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

FIND_MIN = 1000         # batas bawah menu 4 (mencari titik diam)
FIND_MAX = 1600         # batas atas menu 4 (maks +100 us di atas netral, ~25%)
TEST_MAX_PERCENT = 40   # batas tes putaran
TEST_SECONDS = 4


class Sender:
    """Kirim PWM ke output terpilih 20x per detik di thread terpisah."""

    def __init__(self, mav, outputs):
        self.mav = mav
        self.outputs = outputs          # daftar nomor output
        self.value = PWM_NEUTRAL
        self.per = {}                   # nilai khusus per output (menimpa self.value)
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
                    MAV_CMD_DO_SET_SERVO, 0, out, self.per.get(out, self.value), 0, 0, 0, 0, 0)
            time.sleep(1.0 / SEND_HZ)

    def set(self, value, lo=PWM_MIN, hi=PWM_MAX):
        self.value = int(max(lo, min(hi, value)))

    def stop_to_neutral(self):
        self.value = PWM_NEUTRAL
        self.per = {}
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


def find_stop_point(mav):
    """Cari rentang PWM tempat satu motor DIAM, lalu hitung MOTOR_TRIM yang cocok."""
    print("\nMotor mana?  1=H_LEFT  2=H_RIGHT  3=V_LEFT  4=V_RIGHT")
    ans = input("Pilihan: ").strip()
    if ans not in ("1", "2", "3", "4"):
        print("Dibatalkan.")
        return
    out = int(ans)
    name = next(k for k, v in SERVO_OUTPUTS.items() if v == out)
    if not confirm_safety():
        print("Dibatalkan.")
        return
    print(f"\nMencari titik diam {name} (MAIN OUT {out}). Mulai dari 1500. Batas {FIND_MIN}-{FIND_MAX}.")
    print("Perintah:  +5 / -5 / +1 / -20 (ubah relatif)   1480 (nilai langsung)   r = kembali 1500")
    print("           d = motor DIAM di nilai ini (tandai)   h = hapus tanda   s = selesai   ? = bantuan")
    print("Cara: turunkan/naikkan PWM pelan-pelan, tandai (d) nilai TERENDAH dan TERTINGGI saat motor diam.")
    print("Catatan: nilai di bawah 1100 bisa dijepit Pixhawk (SERVOx_MIN); kalau motor tidak bereaksi, itu sebabnya.")
    sender = Sender(mav, [out])
    pwm, still = PWM_NEUTRAL, []
    try:
        while True:
            ans = input(f"[{name}] PWM {pwm}  tanda={sorted(set(still))} > ").strip().lower()
            if ans in ("s", "x"):
                break
            if ans == "?":
                print("  +N/-N ubah relatif, angka = nilai langsung, d tandai diam, h hapus tanda, r = 1500, s selesai")
                continue
            if ans == "r":
                pwm = PWM_NEUTRAL
            elif ans == "d":
                still.append(pwm)
                continue
            elif ans == "h":
                still = []
                continue
            elif ans:
                try:
                    pwm = pwm + int(ans) if ans[0] in "+-" else int(ans)
                except ValueError:
                    print("Perintah tidak dikenal. Ketik ? untuk bantuan.")
                    continue
            if not FIND_MIN <= pwm <= FIND_MAX:
                pwm = max(FIND_MIN, min(FIND_MAX, pwm))
                print(f"Dibatasi ke {pwm} (rentang {FIND_MIN}-{FIND_MAX}).")
            sender.set(pwm, FIND_MIN, FIND_MAX)
    finally:
        sender.stop_to_neutral()
    print("Motor dikembalikan ke 1500.")
    report_stop_point(name, still)


def report_stop_point(name, still):
    if not still:
        print("Belum ada titik diam yang ditandai (d), jadi belum ada hasil.")
        return
    lo, hi = min(still), max(still)
    center = round((lo + hi) / 2)
    trim = center - PWM_NEUTRAL
    print(f"\nMotor diam pada {lo} - {hi} us. Titik tengah {center} us (selisih dari 1500: {trim:+d}).")
    if abs(trim) <= 10:
        print("Titik diam kira-kira di 1500, MOTOR_TRIM tidak perlu diubah.")
        print("Kalau motor tetap berputar di 1500 saat dites lagi, ESC belum menetapkan netral dengan benar:")
        print("ulangi urutan nyala (kirim 1500 dulu, baru nyalakan daya ESC).")
    elif abs(trim) <= 80:
        print("Titik diam bergeser dari 1500. Isi di thruster_control/driver.py:")
        print(f'    MOTOR_TRIM = {{... "{name}": {trim} ...}}   # us, geser titik diam')
        print("Setelah itu uji lagi: dengan netral 1500 dari driver, motor harus diam.")
    else:
        print("PERINGATAN: titik diam sangat jauh dari 1500. Ini tanda ESC bekerja SEARAH (atau belum dalam")
        print("mode dua arah): 1500 us = kira-kira setengah gas, bukan diam. MOTOR_TRIM tidak bisa memperbaikinya.")
        print("ESC perlu diatur ke mode dua arah (3D/bidirectional) lewat tombol/program konfigurasinya,")
        print("atau diganti ESC dua arah yang benar. Foto label ESC akan membantu mengidentifikasinya.")


def release_test(mav):
    """Putar motor pelan, lalu lepas sinyal (0 us) seperti tombol MATI TOTAL. Amati apakah berhenti."""
    outputs = ask_outputs()
    if not outputs or not confirm_safety():
        print("Dibatalkan.")
        return
    sender = Sender(mav, outputs)
    try:
        print("\nTahap 1: motor diputar pelan (15%) selama 4 detik. Pastikan motor berputar.")
        sender.set(PWM_NEUTRAL + 60)
        time.sleep(4)
        print("\nTahap 2: sinyal DILEPAS (0 us), sama seperti MATI TOTAL.")
        print("Amati motor: BERHENTI, tetap berputar, atau berputar lebih kencang?")
        sender.set(0, lo=0)
        input("Tekan Enter kalau sudah mengamati (motor lalu kembali ke 1500)... ")
    finally:
        sender.stop_to_neutral()
    print("\nHasil:")
    print(" - BERHENTI: KILL_OUTPUT_MODE = \"release\" di driver.py aman dipakai.")
    print(" - Tetap berputar / lebih kencang: ubah KILL_OUTPUT_MODE = \"neutral\" di driver.py, dan andalkan")
    print("   pemutus daya fisik untuk mati total. Pixhawk mungkin tidak memutus pulsa saat 0 us.")


def match_speed(mav):
    """Jalankan 4 motor bersamaan pada PWM dasar yang sama, atur skala tiap motor sampai putarannya sama."""
    print("\nSAMAKAN KECEPATAN 4 MOTOR")
    print("Semua motor diberi PWM dasar yang sama; kamu menaikkan skala motor yang lebih lambat")
    print("(atau menurunkan yang lebih cepat) sampai putarannya terasa/terukur sama.")
    print("Cara membandingkan: aplikasi tachometer/spectrum di HP dekat tiap motor (frekuensi bunyi ~ RPM),")
    print("tachometer optik, atau rasakan aliran air kalau di bak. Baling-baling lepas hanya mengukur putaran")
    print("tanpa beban; kalau mungkin, ukur juga dengan baling-baling dalam air.")
    if not confirm_safety():
        print("Dibatalkan.")
        return
    ans = input("Arah yang dikalibrasi: m = maju/naik (+), b = mundur/turun (-)  [m]: ").strip().lower()
    sign = -1 if ans == "b" else 1
    label = "MOTOR_SCALE_REV" if sign < 0 else "MOTOR_SCALE"
    base = 100          # selisih PWM dasar (us) ~ 25% tenaga
    scale = {n: 1.0 for n in SERVO_OUTPUTS}
    names = list(SERVO_OUTPUTS)
    print(f"\nMengkalibrasi {label}. PWM dasar = 1500 {'-' if sign < 0 else '+'} {base} us.")
    print("Perintah:  1+ / 3-  (motor 1-4 naik/turun 0.02)   2+5 / 4-5 (naik/turun 5 persen = 0.05)   4=1.15 (nilai langsung)")
    print("           b=150 (ubah PWM dasar, maks 250)   r=reset semua 1.0   s=selesai   ?=bantuan")
    sender = Sender(mav, list(SERVO_OUTPUTS.values()))

    def apply():
        for n, out in SERVO_OUTPUTS.items():
            sender.per[out] = int(round(PWM_NEUTRAL + sign * base * scale[n]))

    def show():
        print("   " + "   ".join(f"{i+1}:{n}={scale[n]:.2f} ({sender.per[SERVO_OUTPUTS[n]]}us)" for i, n in enumerate(names)))

    try:
        apply()
        show()
        while True:
            cmd = input("> ").strip().lower().replace(" ", "")
            if cmd in ("s", "x", ""):
                if cmd == "":
                    continue
                break
            if cmd == "?":
                print("  1+  naik 0.02 | 2-  turun 0.02 | 3+5 naik 0.05 (angka = persen) | 4=1.15 set langsung | b=150 PWM dasar | r reset | s selesai")
                continue
            if cmd == "r":
                scale = {n: 1.0 for n in SERVO_OUTPUTS}
            elif cmd.startswith("b="):
                try:
                    base = max(40, min(250, int(cmd[2:])))
                except ValueError:
                    print("Contoh: b=150")
                    continue
            elif cmd[0] in "1234" and len(cmd) >= 2:
                n = names[int(cmd[0]) - 1]
                try:
                    if cmd[1] == "=":
                        scale[n] = float(cmd[2:])
                    elif cmd[1] in "+-":
                        step = float(cmd[2:]) / 100 if len(cmd) > 2 else 0.02   # angka = persen: 4+5 -> +0.05
                        scale[n] += step if cmd[1] == "+" else -step
                    else:
                        raise ValueError
                except ValueError:
                    print("Perintah tidak dikenal. Ketik ? untuk bantuan.")
                    continue
                # batas: skala 0.3..2.0 dan PWM tidak melewati batas skrip
                scale[n] = max(0.3, min(2.0, scale[n]))
            else:
                print("Perintah tidak dikenal. Ketik ? untuk bantuan.")
                continue
            for n in names:
                scale[n] = min(scale[n], (PWM_MAX - PWM_NEUTRAL) / base)    # jaga tetap di dalam 1100..1900
            apply()
            show()
    finally:
        sender.stop_to_neutral()
    print("\nMotor dikembalikan ke 1500.")
    print(f"\nTempel ke thruster_control/driver.py (ganti baris {label}):")
    print(f"{label} = " + "{" + ", ".join(f'"{n}": {scale[n]:.2f}' for n in names) + "}")
    if sign > 0:
        print("\nUlangi menu ini dengan arah 'b' (mundur/turun) untuk mengisi MOTOR_SCALE_REV.")
    print("Catatan: skala > 1.0 = motor itu dikasih PWM lebih besar. Batas tenaga MAX_THRUST (50%) tetap berlaku di driver,")
    print("jadi masih ada ruang naik sampai skala 2.0 sebelum mentok 1900 us.")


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
            print("4. Cari titik diam satu motor")
            print("5. Uji lepas sinyal 0 us (untuk MATI TOTAL)")
            print("6. Samakan kecepatan 4 motor")
            print("0. Keluar")
            choice = input("Pilih: ").strip()
            if choice == "1":
                calibrate(mav)
            elif choice == "2":
                test_motor(mav)
            elif choice == "3":
                hold_neutral(mav)
            elif choice == "4":
                find_stop_point(mav)
            elif choice == "5":
                release_test(mav)
            elif choice == "6":
                match_speed(mav)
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
