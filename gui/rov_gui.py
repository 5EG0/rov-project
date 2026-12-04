import os
import sys

sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from PyQt5.QtCore import Qt, QTimer  # type: ignore[import-not-found]
from PyQt5.QtGui import QImage, QPixmap  # type: ignore[import-not-found]  # cspell:ignore QPixmap
from PyQt5.QtWidgets import (  # type: ignore[import-not-found]
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

# Import kontrak komunikasi
from backend.communication import MoveDirection, ThrusterTelemetry, VisionResult

# Import controller dari Hazza
from gui.gui_controller import GUIController


class ROVMainWindow(QMainWindow):
    def __init__(self, controller: GUIController):
        super().__init__()
        self.ctrl = controller
        self.setWindowTitle("ROV Dashboard (Direct MAVProxy)")
        self.setMinimumSize(1200, 700)
        
        # 1. Atur Tampilan
        self._apply_style()
        self._build_ui()

        # 2. Hubungkan signal dari Controller ke fungsi UI (Thread-Safe)
        self.ctrl.sig_telemetry.connect(self._update_ui_telemetry)
        self.ctrl.sig_vision.connect(self._update_ui_vision)

        # 3. Timer untuk kirim perintah joystick analog secara kontinu (20Hz)
        self.joy_timer = QTimer(self)
        self.joy_timer.timeout.connect(self.ctrl.send_vector_move)
        self.joy_timer.start(50)

        self.status_timer = QTimer(self)
        self.status_timer.timeout.connect(self.ctrl.poll_status)
        self.status_timer.start(500)

    def _apply_style(self):
        """Menerapkan tema gelap (Dark Mode) pada GUI"""
        self.setStyleSheet("""
            QMainWindow { background-color: #1a1d23; }
            QLabel { color: #e0e0e0; }
            QGroupBox { 
                color: #00d4ff; 
                border: 1px solid #2d3748; 
                border-radius: 8px; 
                margin-top: 10px; 
                font-weight: bold;
            }
            QGroupBox::title { 
                subcontrol-origin: margin; 
                left: 10px; 
                padding: 0 5px; 
            }
            QPushButton { 
                background-color: #2d3748; 
                color: white; 
                border: 1px solid #4a5568;
                border-radius: 6px; 
                padding: 8px; 
                font-weight: bold; 
            }
            QPushButton:hover { background-color: #3a4558; }
            QPushButton:pressed { background-color: #00d4ff; color: black; }
        """)

    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        layout = QHBoxLayout(central)
        layout.setSpacing(10)

        # ================= KIRI (KAMERA / CV) =================
        left_layout = QVBoxLayout()
        cam_group = QGroupBox("Computer Vision (Feed Kamera)")
        cam_layout = QVBoxLayout()
        
        self.lbl_camera = QLabel("Menunggu Stream Kamera...")
        self.lbl_camera.setAlignment(Qt.AlignCenter)
        self.lbl_camera.setStyleSheet("background: black; color: gray; font-size: 16pt; border-radius: 6px;")
        self.lbl_camera.setMinimumSize(800, 600)
        cam_layout.addWidget(self.lbl_camera)
        
        self.lbl_fps = QLabel("FPS: 0.0")
        self.lbl_fps.setStyleSheet("color: #00ff88; font-family: Consolas;")
        cam_layout.addWidget(self.lbl_fps)
        
        cam_group.setLayout(cam_layout)
        left_layout.addWidget(cam_group)
        layout.addLayout(left_layout, 3)

        # ================= KANAN (KONTROL & STATUS) =================
        right_layout = QVBoxLayout()
        right_layout.setSpacing(10)

        # --- Panel ARM / DISARM ---
        arm_group = QGroupBox("Kontrol Pixhawk")
        arm_layout = QHBoxLayout()
        
        self.btn_arm = QPushButton("🔓 ARM")
        self.btn_arm.setStyleSheet("background-color: #27ae60; color: white; font-size: 14pt;")
        self.btn_disarm = QPushButton("🔒 DISARM")
        self.btn_disarm.setStyleSheet("background-color: #c0392b; color: white; font-size: 14pt;")
        
        self.btn_arm.clicked.connect(self.ctrl.arm_driver)
        self.btn_disarm.clicked.connect(self.ctrl.disarm_driver)
        
        arm_layout.addWidget(self.btn_arm)
        arm_layout.addWidget(self.btn_disarm)
        arm_group.setLayout(arm_layout)
        right_layout.addWidget(arm_group)

        # --- Panel Tombol Gerak ---
        move_group = QGroupBox("Kontrol Gerak (Diskrit)")
        mv = QGridLayout()
        mv.setSpacing(6)
        
        btn_maju   = QPushButton("▲ MAJU")
        btn_mundur = QPushButton("▼ MUNDUR")
        btn_kiri   = QPushButton("◀ KIRI")
        btn_kanan  = QPushButton("▶ KANAN")
        btn_naik   = QPushButton("⬆ NAIK")
        btn_turun  = QPushButton("⬇ TURUN")
        btn_stop   = QPushButton("⏹ STOP DARURAT")
        btn_stop.setStyleSheet("background-color: #c0392b; color: white; font-size: 14pt;")

        # Hubungkan tombol ke Controller
        btn_maju.clicked.connect(lambda: self.ctrl.send_discrete_move(MoveDirection.MAJU, 0.5))
        btn_mundur.clicked.connect(lambda: self.ctrl.send_discrete_move(MoveDirection.MUNDUR, 0.5))
        btn_kiri.clicked.connect(lambda: self.ctrl.send_discrete_move(MoveDirection.KIRI, 0.5))
        btn_kanan.clicked.connect(lambda: self.ctrl.send_discrete_move(MoveDirection.KANAN, 0.5))
        btn_naik.clicked.connect(lambda: self.ctrl.send_discrete_move(MoveDirection.NAIK, 0.5))
        btn_turun.clicked.connect(lambda: self.ctrl.send_discrete_move(MoveDirection.TURUN, 0.5))
        btn_stop.clicked.connect(self.ctrl.send_emergency_stop)

        # Tata letak tombol (D-Pad)
        mv.addWidget(btn_maju, 0, 1)
        mv.addWidget(btn_kiri, 1, 0)
        mv.addWidget(btn_stop, 1, 1)
        mv.addWidget(btn_kanan, 1, 2)
        mv.addWidget(btn_mundur, 2, 1)
        mv.addWidget(btn_naik, 0, 2)
        mv.addWidget(btn_turun, 2, 2)
        
        move_group.setLayout(mv)
        right_layout.addWidget(move_group)

        # --- Panel Telemetri ---
        tel_group = QGroupBox("Status Thruster")
        tg = QVBoxLayout()
        self.lbl_mode = QLabel("Mode: -")
        self.lbl_armed = QLabel("Status: DISARMED")
        self.lbl_cmd = QLabel("Perintah Terakhir: -")
        self.lbl_pwm = QLabel("PWM: -")
        
        for lbl in (self.lbl_mode, self.lbl_armed, self.lbl_cmd, self.lbl_pwm):
            lbl.setStyleSheet("font-family: Consolas; font-size: 11pt; color: #00ff88;")
            tg.addWidget(lbl)
            
        tel_group.setLayout(tg)
        right_layout.addWidget(tel_group)
        right_layout.addStretch()

        layout.addLayout(right_layout, 1)

    # ================= FUNGSI UPDATE UI =================
    def _update_ui_telemetry(self, tel: ThrusterTelemetry):
        """Menerima data dari GUI Controller (sudah thread-safe)"""
        self.lbl_mode.setText(f"Mode: {tel.mode.value}")
        
        if tel.armed:
            self.lbl_armed.setText("Status: ARMED")
            self.lbl_armed.setStyleSheet("color: #ff4757; font-weight: bold; font-family: Consolas;")
        else:
            self.lbl_armed.setText("Status: DISARMED")
            self.lbl_armed.setStyleSheet("color: #00ff88; font-family: Consolas;")
            
        self.lbl_cmd.setText(f"Perintah: {tel.active_command}")
        
        pwm_text = " | ".join([f"{k}:{v}" for k, v in tel.pwm_values.items()])
        self.lbl_pwm.setText(f"PWM: {pwm_text}")

    def _update_ui_vision(self, vis: VisionResult):
        """Menerima frame dari GUI Controller"""
        self.lbl_fps.setText(f"FPS: {vis.fps:.1f} (Frame ID: {vis.frame_id})")
        
        if vis.annotated_frame is not None:
            frame = vis.annotated_frame
            h, w, ch = frame.shape
            # Konversi OpenCV (BGR) ke PyQt (RGB)
            img = QImage(frame.data, w, h, ch * w, QImage.Format_RGB888).rgbSwapped()
            self.lbl_camera.setPixmap(QPixmap.fromImage(img).scaled(
                self.lbl_camera.size(), 
                Qt.KeepAspectRatio, 
                Qt.SmoothTransformation
            ))

    def closeEvent(self, event):
        """Dipanggil saat jendela GUI ditutup"""
        self.joy_timer.stop()
        self.status_timer.stop()
        self.ctrl.shutdown()
        event.accept()