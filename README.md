# ROV Project - Monorepo

Perangkat lunak **Remotely Operated Vehicle (ROV)**: dashboard GUI taktis, computer vision (YOLO), dan kontrol thruster lewat Pixhawk (ArduRover) + MAVProxy.

## 📂 Struktur Direktori

```text
├── main.py                 # Program utama (jalankan di LAPTOP)
├── best.pt                 # Model YOLO deteksi payload
├── backend/                # Kontrak data antar modul (communication.py)
├── computer_vision/        # Kamera + YOLO (vision.py) dan requirements.txt
├── gui/                    # Dashboard (rov_gui.py), controller, joystick
├── thruster_control/       # Driver MAVLink (driver.py) dan mixing (movement.py)
├── minipc/link_guard.py    # Pengaman di MINI PC (motor netral kalau laptop hilang)
├── test_gui.py             # Tes GUI tanpa Pixhawk & kamera
├── lihat_tampilan.py       # Lihat semua panel dengan data sensor palsu
└── rekaman/                # Hasil SNAPSHOT dan REKAM (dibuat otomatis)
```

Alur kendali:

```text
Joystick / tombol GUI -> gui_controller -> movement (mixing) -> driver
  -> MAVLink UDP 14550 -> MAVProxy (mini PC) -> Pixhawk -> MAIN OUT 1-4 -> ESC -> motor
```

---

## 🛠️ Instalasi (laptop, sekali saja)

```powershell
cd rov-project
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r computer_vision\requirements.txt
```

### torch versi CUDA (supaya YOLO pakai GPU NVIDIA)
`torch` sengaja tidak ada di `requirements.txt` supaya versi CUDA tidak tertimpa.

1. Cek GPU: `nvidia-smi` (lihat **CUDA Version** di kanan atas).
2. Ambil perintah dari https://pytorch.org/get-started/locally/ (Stable, Windows, Pip, Python, CUDA). Contoh:
   ```powershell
   python -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu132
   ```
3. Cek: `python -c "import torch; print(torch.__version__, torch.cuda.is_available())"` harus `True`.

Tanpa GPU NVIDIA: `python -m pip install torch torchvision` (versi CPU, lebih lambat).

---

## 🚀 Menjalankan

### 1. Mini PC (tempat Pixhawk dicolok)
Terminal 1, MAVProxy dengan **dua** output (ke laptop dan ke pengaman):

```bash
# Linux
mavproxy.py --master=/dev/ttyACM0 --baudrate=115200 --out=udp:IP_LAPTOP:14550 --out=udp:127.0.0.1:14551
# Windows
mavproxy --master=COMx --baudrate=115200 --out=udp:IP_LAPTOP:14550 --out=udp:127.0.0.1:14551
```

Terminal 2, pengaman link:

```bash
python3 minipc/link_guard.py
```

Syarat parameter Pixhawk: `SERVO1_FUNCTION` s.d. `SERVO4_FUNCTION` = **0**.
Firewall mini PC harus mengizinkan UDP masuk port **14600**; firewall laptop UDP masuk port **14550**.

### 2. Laptop

```powershell
.\.venv\Scripts\Activate.ps1
python main.py
```

Kalau MAVProxy belum jalan, GUI tetap terbuka. Nyalakan MAVProxy lalu tekan **KONEK ULANG PIXHAWK**.

### Tes tanpa hardware
```powershell
python test_gui.py        # driver simulasi + kamera palsu
python lihat_tampilan.py  # sama, plus data sensor palsu
```

---

## 🎮 Kontrol

| Input | Fungsi |
|---|---|
| Stick kiri atas/bawah (axis 1) | Maju / mundur |
| Stick kanan kiri/kanan (axis 2) | Belok |
| Stick kanan atas/bawah (axis 3) | Naik / turun |
| Tombol 0 | Stop pelan |
| Tombol 2 atau 6 | STOP DARURAT (netral + DISARM) |
| Tombol 3 | ARM (stick harus di tengah) |
| Tombol 4 / 5 | Gain −5% / +5% (awal 20%, maks 50%) |
| Tombol layar MAJU dll. | Bergerak **selama ditahan** (tenaga 50% × gain) |
| **SPASI** | STOP DARURAT |

Aturan keselamatan di kode:
- ARM ditolak kalau stick didorong atau tombol gerak ditahan.
- Setelah ARM / stop pelan, stick harus kembali ke tengah dulu.
- Kalibrasi joystick menunggu stick dilepas.
- Tanpa perintah 1 detik → motor netral. Tanpa heartbeat Pixhawk 2 detik → netral + DISARM.
- Laptop hilang lebih dari 1 detik → `link_guard.py` menetralkan motor + DISARM.

---

## ⚙️ Pengaturan yang bisa diubah

| Apa | File | Nama |
|---|---|---|
| Port MAVLink | `thruster_control/driver.py` | `CONNECTION_STRING` |
| Nomor MAIN OUT / arah motor | `thruster_control/driver.py` | `ACTUATOR_MAP`, `REVERSED` |
| Nomor kamera / stream | `main.py` | `CAMERA_SOURCE` |
| File model | `main.py` | `MODEL_PATH` |
| Nomor axis & tombol joystick | `gui/rov_joystick.py`, `gui/gui_controller.py` | `AXIS_*`, `BTN_*` |
| Sudut pandang kamera (radar) | `gui/rov_gui.py` | `CAMERA_HFOV_DEG` |
| Isi checklist misi | `gui/rov_gui.py` | `CHECKLIST_MISI` |

Data yang tampil `N/A`: kedalaman (perlu sensor tekanan air), baterai (perlu power module ke Pixhawk), sikap/heading (muncul kalau Pixhawk mengirim ATTITUDE/VFR_HUD).

## ⚠️ Sebelum uji di air
1. Lepas baling-baling. Tes ARM, DISARM, STOP DARURAT, SPASI, dan semua tombol joystick.
2. Tes **cabut kabel jaringan laptop** saat motor berputar: motor harus berhenti ±1 detik.
3. Siapkan **saklar pemutus daya fisik** yang mudah dijangkau.

---

## 🚀 Panduan Push Kode & Kolaborasi Tim

Branch `main` dilindungi. **Dilarang `git push` langsung ke `main`.**

```bash
git checkout main && git pull origin main          # 1. ambil kode terbaru
git checkout -b gui/nama-fitur                     # 2. branch baru (gui/, cv/, thruster/)
git add . && git commit -m "Deskripsi perubahan"   # 3. commit
git push origin gui/nama-fitur                     # 4. push, lalu buat Pull Request
```

> Jangan upload folder `.venv/` atau `rekaman/`.
