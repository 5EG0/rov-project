import os
import sys
import threading
import time

try:
    import cv2  # type: ignore[import-not-found]
except ImportError:
    print("[CV] WARNING: OpenCV is not installed. Run: pip install opencv-python")
    cv2 = None

sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

# Import YOLO
try:
    from ultralytics import YOLO  # type: ignore[import-not-found]
except ImportError:
    print("[CV] ⚠ Ultralytics belum terpasang. Jalankan: pip install ultralytics")
    YOLO = None

# Import Kontrak Komunikasi
from backend.communication import DetectedObject, ROVCommunicationHub, VisionResult


class VisionSystem:
    def __init__(self, hub: ROVCommunicationHub, camera_source=0, model_path="best.pt"):
        self.hub = hub
        self.camera_source = camera_source
        self.model_path = model_path
        self.model = None
        self.cap = None
        self.running = False
        self.frame_id = 0
        self.fps = 0.0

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
        else:
            print("[CV] ⚠ Berjalan tanpa YOLO (hanya menampilkan kamera).")

        # 2. Buka Kamera
        print(f"[CV] Membuka kamera (Source: {self.camera_source})...")
        self.cap = cv2.VideoCapture(self.camera_source)
        
        # Set resolusi (Opsional, sesuaikan dengan kebutuhan)
        self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

        if not self.cap.isOpened():
            print("[CV] ❌ Gagal membuka kamera!")
            return

        self.running = True
        threading.Thread(target=self._loop, daemon=True).start()
        print("[CV] ✅ Kamera & AI berjalan.")

    def _loop(self):
        fps_start_time = time.time()
        fps_counter = 0

        while self.running:
            ret, frame = self.cap.read()
            if not ret:
                time.sleep(0.1)
                continue

            self.frame_id += 1
            fps_counter += 1

            # Hitung FPS setiap 1 detik
            if time.time() - fps_start_time >= 1.0:
                self.fps = fps_counter / (time.time() - fps_start_time)
                fps_counter = 0
                fps_start_time = time.time()

            # Lakukan Deteksi
            annotated_frame, detections = self._process_frame(frame)

            # Bungkus ke dalam Kontrak (VisionResult)
            result = VisionResult(
                frame_id=self.frame_id,
                fps=self.fps,
                camera_connected=True,
                detections=detections,
                annotated_frame=annotated_frame
            )

            # Kirim ke Hub agar GUI bisa membaca
            self.hub.publish_vision_result(result)
            time.sleep(0.01)

    def _process_frame(self, frame):
        detections = []
        
        # Jika model gagal dimuat, kembalikan frame asli
        if self.model is None:
            return frame, detections

        # Jalankan YOLO
        results = self.model(frame, verbose=False)
        
        # Gambar kotak deteksi bawaan YOLO
        annotated = results[0].plot()
        
        h, w, _ = frame.shape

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
            offset_x = (cx - w/2) / (w/2)
            offset_y = (cy - h/2) / (h/2)
            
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

        # Tambahkan info FPS di sudut
        cv2.putText(annotated, f"FPS: {self.fps:.1f}", (10, 30), 
                    cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 255), 2)

        return annotated, detections

    def stop(self):
        self.running = False
        time.sleep(0.2)
        if self.cap:
            self.cap.release()
        print("[CV] Kamera & AI dimatikan.")