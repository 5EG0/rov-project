"""
link_guard.py - Pengaman di MINI PC.

Masalah yang ditutup: kalau jaringan laptop <-> mini PC putus (atau laptop
hang/crash) saat motor jalan, perintah netral dari laptop tidak sampai,
dan Pixhawk terus memakai PWM terakhir.

Cara kerja: main.py di laptop mengirim tanda hidup "ROV_ALIVE" ke mini PC
(UDP port 14600) 5x per detik. Kalau tanda hidup hilang lebih dari 1 detik,
script ini mengirim PWM 1500 ke MAIN OUT 1-4 dan DISARM lewat MAVProxy.

Cara pakai (di mini PC):
  1. Jalankan MAVProxy dengan SATU output tambahan untuk script ini:
       Linux  : mavproxy.py --master=/dev/ttyACM0 --baudrate=115200 --out=udp:IP_LAPTOP:14550 --out=udp:127.0.0.1:14551
       Windows: mavproxy --master=COMx --baudrate=115200 --out=udp:IP_LAPTOP:14550 --out=udp:127.0.0.1:14551
  2. Di terminal lain:  python3 link_guard.py
  3. Firewall mini PC harus mengizinkan UDP masuk di port 14600.

UJI DULU TANPA BALING-BALING: jalankan main.py, ARM, gerakkan motor,
lalu cabut kabel jaringan laptop. Motor harus berhenti dalam ~1 detik.
"""
import socket
import time

from pymavlink import mavutil  # type: ignore[import-not-found]

MAV_URL = "udpin:127.0.0.1:14551"   # output tambahan MAVProxy
ALIVE_PORT = 14600                  # sama dengan GUARD_PORT di thruster_control/driver.py
LOST_AFTER = 1.0                    # detik tanpa tanda hidup -> netralkan
SERVO_OUTPUTS = (1, 2, 3, 4)        # sama dengan ACTUATOR_MAP di driver.py
PWM_NEUTRAL = 1500
RESEND_NEUTRAL = 0.2                # kirim ulang netral selama laptop hilang
RESEND_DISARM = 1.0

MAV_CMD_DO_SET_SERVO = 183
MAV_CMD_COMPONENT_ARM_DISARM = 400
FORCE_ARM_MAGIC = 21196
MAV_AUTOPILOT_INVALID = 8


def wait_autopilot(mav):
    print(f"[Guard] Menunggu heartbeat Pixhawk di {MAV_URL} ...")
    while True:
        msg = mav.recv_match(type="HEARTBEAT", blocking=True, timeout=1.0)
        if msg and msg.autopilot != MAV_AUTOPILOT_INVALID:
            mav.target_system = msg.get_srcSystem()
            mav.target_component = msg.get_srcComponent()
            print(f"[Guard] Pixhawk ditemukan (System ID {mav.target_system})")
            return


def command(mav, cmd, *params):
    params = list(params) + [0] * (7 - len(params))
    mav.mav.command_long_send(mav.target_system, mav.target_component, cmd, 0, *params)


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", ALIVE_PORT))
    sock.setblocking(False)

    mav = mavutil.mavlink_connection(MAV_URL, source_system=254)
    wait_autopilot(mav)
    print(f"[Guard] Siap. Menunggu tanda hidup laptop di UDP {ALIVE_PORT} ...")

    last_alive = None
    lost = False
    last_neutral = last_disarm = 0.0

    while True:
        now = time.monotonic()
        try:
            while True:
                data, addr = sock.recvfrom(64)
                if data.startswith(b"ROV_ALIVE"):
                    if last_alive is None:
                        print(f"[Guard] Laptop terdeteksi: {addr[0]}")
                    last_alive = now
                    if lost:
                        print("[Guard] Laptop kembali. Pengaman berhenti, kendali ke laptop.")
                        lost = False
        except (BlockingIOError, ConnectionResetError):
            pass

        while mav.recv_match(blocking=False) is not None:   # buang pesan supaya buffer tidak penuh
            pass

        if last_alive is not None and now - last_alive > LOST_AFTER:
            if not lost:
                print("[Guard] !!! Tanda hidup laptop hilang -> motor NETRAL + DISARM")
                lost = True
                last_neutral = last_disarm = 0.0
            if now - last_neutral >= RESEND_NEUTRAL:
                for out in SERVO_OUTPUTS:
                    command(mav, MAV_CMD_DO_SET_SERVO, out, PWM_NEUTRAL)
                last_neutral = now
            if now - last_disarm >= RESEND_DISARM:
                command(mav, MAV_CMD_COMPONENT_ARM_DISARM, 0, FORCE_ARM_MAGIC)
                last_disarm = now

        time.sleep(0.02)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[Guard] Dihentikan.")
