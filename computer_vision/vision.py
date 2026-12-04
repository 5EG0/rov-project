"""
vision.py - Kamera + deteksi payload YOLO (PIC: Niken)

Cara membaca payload SAMA dengan versi sebelumnya: model best.pt dipanggil
dengan self.model(frame, verbose=False) dan hasilnya diubah ke DetectedObject
(label, confidence, bbox x,y,w,h, center_offset -1..1).

Bedanya:
- Video dan YOLO berjalan di dua thread, jadi video tetap mulus walau YOLO lambat.
- best.pt dicari dari folder proyek, tidak tergantung folder tempat program dijalankan.
- Kalau kamera putus, GUI diberi tahu dan kamera dicoba dibuka ulang otomatis.
"""
import os
import sys
import threading
import time

try:
    import cv2  # type: ignore[import-not-found]
except ImportError:
    print("[CV] WARNING: OpenCV is not installed. Run: pip install opencv-python")
    cv2 = None

if cv2 is not None:
    try:   # sembunyikan peringatan OpenCV saat mencoba ulang kamera
        cv2.utils.logging.setLogLevel(cv2.utils.logging.LOG_LEVEL_ERROR)
    except AttributeError:
        pass

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.append(PROJECT_ROOT)

# Import YOLO
try:
    from ultralytics import YOLO  # type: ignore[import-not-found]
except (ImportError, OSError):
    print("[CV] ⚠ Ultralytics belum terpasang. Jalankan: pip install ultralytics")
    YOLO = None

# Import Kontrak Komunikasi
from backend.communication import DetectedObject, ROVCommunicationHub, VisionResult

FRAME_WIDTH = 640
FRAME_HEIGHT = 480
CAMERA_LOST_AFTER = 2.0     # detik tanpa frame -> kamera dianggap putus
CAMERA_RETRY_EVERY = 2.0    # detik, coba buka ulang kamera
DETECTION_MAX_AGE = 1.0     # detik, kotak deteksi lama tidak ditampilkan
BOX_COLOR = (71, 194, 255)  # BGR, kuning-oranye (sama dengan tema GUI)


def _resolve_model_path(model_path: str) -> str:
    if os.path.isabs(model_path) or os.path.exists(model_path):
        return model_path
    candidate = os.path.join(PROJECT_ROOT, model_path)
    return candidate if os.path.exists(candidate) else model_path


class VisionSystem:
    def __init__(self, hub: ROVCommunicationHub, camera_source=0, model_path="best.pt"):
        self.hub = hub
        self.camera_source = camera_source
        self.model_path = _resolve_model_path(model_path)
        self.model = None
        self.cap = None
        self.running = False
        self.frame_id = 0
        self.fps = 0.0
        self.ai_fps = 0.0

        self._lock = threading.Lock()
        self._latest_frame = None
        self._latest_id = 0
        self._detections = []
        self._detections_time = 0.0
        self._threads = []

    # ------------------------------------------------------------------
    def start(self):
        if cv2 is None:
            print("[CV] ❌ Kamera tidak dapat dijalankan tanpa OpenCV.")
            return

        # 1. Load Model YOLO
        if YOLO:
            print(f"[CV] Memuat model YOLO: {self.model_path}")
            if not os.path.exists(self.model_path):
                print(f"[CV] ❌ File model '{self.model_path}' tidak ditemukan! Pastikan file ada di folder utama.")
            else:
                self.model = YOLO(self.model_path)
                print("[CV] ✅ Model berhasil dimuat.")
                self._print_device()
        else:
            print("[CV] ⚠ Berjalan tanpa YOLO (hanya menampilkan kamera).")

        # 2. Buka Kamera (kalau gagal, dicoba ulang otomatis di thread)
        self._open_camera()

        self.running = True
        self._threads = [threading.Thread(target=self._capture_loop, daemon=True)]
        if self.model is not None:
            self._threads.append(threading.Thread(target=self._detect_loop, daemon=True))
        for t in self._threads:
            t.start()
        print("[CV] ✅ Kamera & AI berjalan.")

    def _print_device(self):
        try:
            import torch  # type: ignore[import-not-found]
            if torch.cuda.is_available():
                print(f"[CV] YOLO memakai GPU: {torch.cuda.get_device_name(0)}")
            else:
                print("[CV] YOLO memakai CPU (lebih lambat). Lihat README untuk install torch versi CUDA.")
        except Exception:
            pass

    def _open_camera(self, quiet: bool = False) -> bool:
        if not quiet:
            print(f"[CV] Membuka kamera (Source: {self.camera_source})...")
        cap = cv2.VideoCapture(self.camera_source)
        if not cap.isOpened():
            if not quiet:
                print("[CV] ❌ Gagal membuka kamera! Dicoba ulang otomatis tiap 2 detik.")
            cap.release()
            self.cap = None
            return False
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, FRAME_WIDTH)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, FRAME_HEIGHT)
        self.cap = cap
        print("[CV] ✅ Kamera terbuka.")
        return True

    def _publish_disconnected(self):
        self.fps = 0.0
        self.hub.publish_vision_result(VisionResult(
            frame_id=self.frame_id, fps=0.0, camera_connected=False,
            ai_fps=self.ai_fps, ai_enabled=self.model is not None))

    # ------------------------------------------------------------------
    # Thread 1: kamera -> GUI (secepat kamera)
    # ------------------------------------------------------------------
    def _capture_loop(self):
        fps_start_time = time.time()
        fps_counter = 0
        last_ok = time.monotonic()
        last_retry = 0.0
        last_notice = 0.0

        while self.running:
            now = time.monotonic()
            if self.cap is None:
                if now - last_notice >= 0.5:
                    self._publish_disconnected()
                    last_notice = now
                if now - last_retry >= CAMERA_RETRY_EVERY:
                    last_retry = now
                    if self._open_camera(quiet=True):
                        last_ok = time.monotonic()
                time.sleep(0.05)
                continue

            ret, frame = self.cap.read()
            if not ret or frame is None:
                if time.monotonic() - last_ok > CAMERA_LOST_AFTER:
                    print("[CV] ⚠ Kamera putus, mencoba membuka ulang...")
                    self.cap.release()
                    self.cap = None
                    last_retry = time.monotonic()
                time.sleep(0.05)
                continue
            last_ok = time.monotonic()

            self.frame_id += 1
            fps_counter += 1

            # Hitung FPS setiap 1 detik
            if time.time() - fps_start_time >= 1.0:
                self.fps = fps_counter / (time.time() - fps_start_time)
                fps_counter = 0
                fps_start_time = time.time()

            with self._lock:
                self._latest_frame = frame
                self._latest_id = self.frame_id
                fresh = time.monotonic() - self._detections_time <= DETECTION_MAX_AGE
                detections = list(self._detections) if fresh else []

            annotated = self._draw(frame, detections)

            # Bungkus ke dalam Kontrak (VisionResult) dan kirim ke Hub
            self.hub.publish_vision_result(VisionResult(
                frame_id=self.frame_id,
                fps=self.fps,
                camera_connected=True,
                detections=detections,
                annotated_frame=annotated,
                ai_fps=self.ai_fps,
                ai_enabled=self.model is not None,
            ))

    def _draw(self, frame, detections):
        annotated = frame.copy()
        for det in detections:
            x, y, w, h = det.bbox
            cv2.rectangle(annotated, (x, y), (x + w, y + h), BOX_COLOR, 2)
            text = f"{det.label} {det.confidence:.2f}"
            (tw, th), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.6, 2)
            ty = max(th + 6, y)
            cv2.rectangle(annotated, (x, ty - th - 6), (x + tw + 6, ty), BOX_COLOR, -1)
            cv2.putText(annotated, text, (x + 3, ty - 4),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, (10, 16, 2), 2)
        return annotated

    # ------------------------------------------------------------------
    # Thread 2: YOLO pada frame terbaru (secepat GPU/CPU mampu)
    # ------------------------------------------------------------------
    def _detect_loop(self):
        last_id = -1
        ai_count = 0
        ai_start = time.time()
        while self.running:
            with self._lock:
                frame, fid = self._latest_frame, self._latest_id
            if frame is None or fid == last_id:
                time.sleep(0.005)
                continue
            last_id = fid
            try:
                detections = self._process_frame(frame)
            except Exception as exc:   # jangan matikan video kalau YOLO error
                print(f"[CV] YOLO error: {type(exc).__name__}: {exc}")
                time.sleep(0.5)
                continue
            with self._lock:
                self._detections = detections
                self._detections_time = time.monotonic()
            ai_count += 1
            if time.time() - ai_start >= 1.0:
                self.ai_fps = ai_count / (time.time() - ai_start)
                ai_count = 0
                ai_start = time.time()

    def _process_frame(self, frame):
        """Sama dengan versi lama: jalankan YOLO lalu ubah ke DetectedObject."""
        detections = []

        # Jalankan YOLO
        results = self.model(frame, verbose=False)

        h, w = frame.shape[:2]

        # Ekstrak data deteksi menjadi format DetectedObject
        for box in results[0].boxes:
            # Koordinat YOLO: x1, y1, x2, y2
            x1, y1, x2, y2 = box.xyxy[0].tolist()
            bw = x2 - x1
            bh = y2 - y1

            # Hitung titik tengah
            cx = x1 + (bw / 2)
            cy = y1 + (bh / 2)

            # Offset relatif dari tengah layar (-1.0 s.d 1.0)
            offset_x = (cx - w / 2) / (w / 2)
            offset_y = (cy - h / 2) / (h / 2)

            # Label dan Confidence
            cls_id = int(box.cls[0])
            label = self.model.names[cls_id]
            conf = float(box.conf[0])

            # Masukkan ke kontrak DetectedObject
            detections.append(DetectedObject(
                label=label,
                confidence=conf,
                bbox=(int(x1), int(y1), int(bw), int(bh)),
                center_offset=(offset_x, offset_y)
            ))

        return detections

    # ------------------------------------------------------------------
    def stop(self):
        self.running = False
        for t in self._threads:
            t.join(timeout=1.0)
        if self.cap:
            self.cap.release()
        print("[CV] Kamera & AI dimatikan.")
