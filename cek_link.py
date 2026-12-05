"""
cek_link.py - Ukur kestabilan link MAVLink Pixhawk -> MAVProxy -> laptop.

Jalankan di LAPTOP dengan main.py DITUTUP (port 14550 hanya boleh dipakai satu program):
    .\\.venv\\Scripts\\python.exe cek_link.py             # ukur 60 detik
    .\\.venv\\Scripts\\python.exe cek_link.py udpin:0.0.0.0:14550 120

Program ini tidak mengirim perintah motor. Ia hanya mendengarkan, lalu melaporkan:
  - heartbeat Pixhawk: jumlah, jeda terpanjang (driver menganggap link putus kalau > 2 detik)
  - paket hilang (dari nomor urut MAVLink; hilang di mana pun di jalur Pixhawk -> laptop)
  - laju pesan per detik
Ctrl+C untuk berhenti lebih awal.
"""

import sys
import time

from pymavlink import mavutil

CONN = sys.argv[1] if len(sys.argv) > 1 else "udpin:0.0.0.0:14550"
DURATION = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0
REPORT_EVERY = 5.0
GAP_LIMIT = 2.0          # sama dengan LINK_TIMEOUT di driver.py
MAV_AUTOPILOT_INVALID = 8


def main():
    print(f"Mendengarkan {CONN} selama {DURATION:.0f} detik (Ctrl+C untuk berhenti)...")
    conn = mavutil.mavlink_connection(CONN, source_system=255)

    start = last_report = time.monotonic()
    last_hb = None
    hb_total = 0
    max_gap = 0.0
    gaps = []                      # (detik sejak mulai, lama jeda)
    seq_last = None
    lost = received = 0
    win_hb = win_msgs = 0
    win_gap = 0.0
    target = None
    last_gcs_hb = last_stream_req = 0.0

    try:
        while time.monotonic() - start < DURATION:
            now = time.monotonic()
            if now - last_gcs_hb >= 1.0:   # seperti driver: kirim heartbeat GCS
                conn.mav.heartbeat_send(6, MAV_AUTOPILOT_INVALID, 0, 0, 0)
                last_gcs_hb = now
            if target and now - last_stream_req >= 5.0:
                conn.mav.request_data_stream_send(target[0], target[1], 0, 4, 1)
                last_stream_req = now

            msg = conn.recv_match(blocking=True, timeout=0.2)
            now = time.monotonic()
            if msg is not None and msg.get_type() != "BAD_DATA":
                sysid, compid = msg.get_srcSystem(), msg.get_srcComponent()
                if sysid != 255 and (sysid, compid) == (target or (sysid, compid)):
                    win_msgs += 1
                    seq = msg.get_seq()
                    if seq_last is not None:
                        lost += (seq - seq_last - 1) % 256
                    received += 1
                    seq_last = seq
                if msg.get_type() == "HEARTBEAT" and msg.autopilot != MAV_AUTOPILOT_INVALID:
                    target = (sysid, compid)
                    if last_hb is not None:
                        gap = now - last_hb
                        win_gap = max(win_gap, gap)
                        max_gap = max(max_gap, gap)
                        if gap > GAP_LIMIT:
                            gaps.append((now - start, gap))
                    last_hb = now
                    hb_total += 1
                    win_hb += 1

            # jeda yang masih berjalan (belum ada heartbeat baru) juga dihitung
            if last_hb is not None:
                win_gap = max(win_gap, now - last_hb)
            if now - last_report >= REPORT_EVERY:
                span = now - last_report
                since = "-" if last_hb is None else f"{now - last_hb:.1f}s lalu"
                print(f"t={now - start:5.0f}s  heartbeat={win_hb}/{int(span)}  "
                      f"jeda_terpanjang={win_gap:4.1f}s  pesan/s={win_msgs / span:5.1f}  "
                      f"hilang_total={lost}  heartbeat_terakhir={since}")
                last_report, win_hb, win_msgs, win_gap = now, 0, 0, 0.0
    except KeyboardInterrupt:
        pass

    elapsed = time.monotonic() - start
    print("\n=== RINGKASAN ===")
    if hb_total == 0:
        print("Tidak ada heartbeat Pixhawk sama sekali. Cek MAVProxy (output ke laptop port 14550) "
              "dan firewall laptop.")
        return
    pct = 100.0 * lost / max(1, lost + received)
    print(f"Heartbeat diterima : {hb_total} dalam {elapsed:.0f} detik (seharusnya ~{elapsed:.0f})")
    print(f"Jeda terpanjang    : {max_gap:.1f} detik (batas driver {GAP_LIMIT:.0f} detik)")
    print(f"Jeda > {GAP_LIMIT:.0f} detik     : {len(gaps)} kali" +
          (" -> pada t=" + ", ".join(f"{t:.0f}s ({g:.1f}s)" for t, g in gaps[:8]) if gaps else ""))
    print(f"Paket hilang       : {lost} dari {lost + received} ({pct:.1f}%)")
    if max_gap > GAP_LIMIT or pct > 2.0:
        print("\nKESIMPULAN: link bermasalah di jalur Pixhawk -> mini PC -> laptop. "
              "Cek USB Pixhawk (dmesg), beban CPU mini PC, dan jaringan (kabel, Wi-Fi).")
    else:
        print("\nKESIMPULAN: link sehat. Kalau GUI tetap melaporkan putus, masalahnya di sisi laptop "
              "(beban CPU: YOLO, video, GUI), bukan di jaringan atau Pixhawk.")


if __name__ == "__main__":
    main()
