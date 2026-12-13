"""
camera_stream.py - Kirim video webcam mini PC ke laptop (MJPEG lewat HTTP).

Jalankan di MINI PC (webcam dicolok ke mini PC):
    python camera_stream.py                      # webcam 0, port 8080, 640x480
    python camera_stream.py --device /dev/video0 --port 8080 --width 640 --height 480
    python camera_stream.py --demo               # gambar uji tanpa webcam (cek jaringan)

Di LAPTOP, ubah main.py:
    CAMERA_SOURCE = "http://192.168.1.199:8080/video"

Bisa dicek cepat dari browser laptop: http://192.168.1.199:8080/
Hanya butuh OpenCV (sudah dipakai proyek ini). Port jangan bentrok dengan 14550, 14551, 14600.
Kalau webcam terlepas, stream ditutup (laptop menampilkan KAMERA PUTUS) dan program mencoba
membuka webcam lagi sendiri.
"""

import argparse
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2
import numpy as np

STALE_SECONDS = 2.0      # tanpa frame baru selama ini -> anggap kamera putus, tutup stream
FIRST_FRAME_WAIT = 3.0   # klien baru menunggu frame pertama sebanyak ini sebelum dijawab 503


class FrameHub:
    """Menyimpan JPEG terbaru dan membangunkan semua klien yang menunggu."""

    def __init__(self):
        self.cond = threading.Condition()
        self.jpeg = None
        self.seq = 0
        self.last_t = 0.0

    def publish(self, jpeg: bytes) -> None:
        with self.cond:
            self.jpeg = jpeg
            self.seq += 1
            self.last_t = time.monotonic()
            self.cond.notify_all()

    def clear(self) -> None:
        with self.cond:
            self.jpeg = None
            self.cond.notify_all()

    def wait_new(self, last_seq: int, timeout: float):
        with self.cond:
            self.cond.wait_for(lambda: self.seq != last_seq, timeout)
            return self.seq, self.jpeg

    def fresh(self) -> bool:
        return self.jpeg is not None and time.monotonic() - self.last_t < STALE_SECONDS


HUB = FrameHub()
STOP = threading.Event()


def open_camera(device, width, height, fps):
    backend = cv2.CAP_V4L2 if hasattr(cv2, "CAP_V4L2") else cv2.CAP_ANY
    cap = cv2.VideoCapture(device, backend)
    if not cap.isOpened():
        cap.release()
        return None
    cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))  # ringan untuk USB
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, fps)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    return cap


def demo_frame(width, height, t):
    img = np.zeros((height, width, 3), np.uint8)
    img[:] = (40, 60, 20)
    x = int((np.sin(t * 2) * 0.4 + 0.5) * (width - 80))
    cv2.rectangle(img, (x, height // 2 - 40), (x + 80, height // 2 + 40), (80, 255, 120), -1)
    cv2.putText(img, f"DEMO {time.strftime('%H:%M:%S')}", (12, 30),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, (200, 255, 200), 2)
    return img


def capture_loop(args):
    params = [cv2.IMWRITE_JPEG_QUALITY, args.quality]
    device = int(args.device) if str(args.device).isdigit() else args.device
    cap, warned, fails = None, False, 0
    t0 = time.monotonic()
    while not STOP.is_set():
        if args.demo:
            ok, frame = True, demo_frame(args.width, args.height, time.monotonic() - t0)
            time.sleep(1.0 / args.fps)
        else:
            if cap is None:
                cap = open_camera(device, args.width, args.height, args.fps)
                if cap is None:
                    if not warned:
                        print(f"[Kamera] {args.device} tidak bisa dibuka. Mencoba lagi tiap 1 detik "
                              "(cek colokan; program lain mungkin memakainya).")
                        warned = True
                    HUB.clear()
                    STOP.wait(1.0)
                    continue
                warned, fails = False, 0
                print(f"[Kamera] {args.device} terbuka.")
            ok, frame = cap.read()
        if not ok or frame is None:
            fails += 1
            if fails >= 15 and cap is not None:   # kamera putus
                print("[Kamera] Frame berhenti, kamera dilepas. Mencoba membuka ulang...")
                cap.release()
                cap = None
                HUB.clear()
            time.sleep(0.05)
            continue
        fails = 0
        done, buf = cv2.imencode(".jpg", frame, params)
        if done:
            HUB.publish(buf.tobytes())
    if cap is not None:
        cap.release()


PAGE = (b"<html><body style='background:#071007;color:#7dff9b;font-family:monospace'>"
        b"<h3>ROV camera stream</h3><img src='/video' style='max-width:100%'></body></html>")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *a):   # tanpa log per permintaan
        pass

    def _plain(self, code, body, ctype="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        try:
            if path == "/":
                self._plain(200, PAGE, "text/html; charset=utf-8")
            elif path == "/snapshot.jpg":
                seq, jpeg = HUB.wait_new(-1, FIRST_FRAME_WAIT)
                if jpeg is None or not HUB.fresh():
                    self._plain(503, b"kamera tidak tersedia")
                else:
                    self._plain(200, jpeg, "image/jpeg")
            elif path == "/video":
                self._stream()
            else:
                self._plain(404, b"tidak ada")
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _stream(self):
        seq, jpeg = HUB.wait_new(-1, FIRST_FRAME_WAIT)
        if jpeg is None or not HUB.fresh():
            self._plain(503, b"kamera tidak tersedia")
            return
        print(f"[Stream] klien terhubung: {self.client_address[0]}")
        self.send_response(200)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        try:
            while not STOP.is_set():
                self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                                 + str(len(jpeg)).encode() + b"\r\n\r\n" + jpeg + b"\r\n")
                seq, new = HUB.wait_new(seq, STALE_SECONDS)
                if new is None or not HUB.fresh():   # kamera putus -> tutup agar laptop tahu
                    break
                jpeg = new
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        print(f"[Stream] klien lepas: {self.client_address[0]}")


def guess_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.168.1.1", 9))   # tidak mengirim apa pun, hanya memilih antarmuka
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "IP_MINIPC"


def main():
    p = argparse.ArgumentParser(description="Stream webcam mini PC ke laptop (MJPEG/HTTP)")
    p.add_argument("--device", default="0", help="nomor kamera atau /dev/videoN (default 0)")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--width", type=int, default=640)
    p.add_argument("--height", type=int, default=480)
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--quality", type=int, default=80, help="kualitas JPEG 1-100")
    p.add_argument("--demo", action="store_true", help="gambar uji tanpa webcam")
    args = p.parse_args()

    threading.Thread(target=capture_loop, args=(args,), daemon=True).start()
    server = ThreadingHTTPServer(("0.0.0.0", args.port), Handler)
    server.daemon_threads = True
    print(f"Stream siap. Di laptop: CAMERA_SOURCE = \"http://{guess_ip()}:{args.port}/video\"")
    print("Tekan Ctrl+C untuk berhenti.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        STOP.set()
        server.server_close()


if __name__ == "__main__":
    main()
