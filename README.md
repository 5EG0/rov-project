# ROV Project - Monorepo

<<<<<<< HEAD
Perangkat lunak **Remotely Operated Vehicle (ROV)**: dashboard GUI taktis, computer vision (YOLO), dan kontrol thruster lewat Pixhawk (ArduRover) + MAVProxy.
=======
Repositori utama untuk pengembangan sistem perangkat lunak **Remotely Operated Vehicle (ROV)** yang mencakup antarmuka pengguna (GUI), *Computer Vision*, dan kontrol *Thruster*.
>>>>>>> origin/main

## 📂 Struktur Direktori

```text
<<<<<<< HEAD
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
=======
├── gui/                # Kode antarmuka operator (Ground Control Station)
├── computer-vision/    # Kode pemrosesan gambar & deteksi objek bawah air
├── thruster-control/   # Kode kontrol motor, sensor, & mikrokontroler
└── .gitignore          # Daftar file/folder yang diabaikan oleh Git
>>>>>>> origin/main
```

---

<<<<<<< HEAD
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
| Stick kiri atas/bawah (axis 1) | Maju / mundur (thruster 1 dan 2 searah) |
| Stick kiri kiri/kanan (axis 0) | **Roll**: miring kiri/kanan (thruster 3 dan 4 berlawanan) |
| Stick kanan kiri/kanan (axis 2) | Putar (yaw) kiri/kanan (thruster 1 dan 2 berlawanan) |
| Stick kanan atas/bawah (axis 3) | Naik / turun (thruster 3 dan 4 searah) |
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

## 🔧 Kalibrasi ESC & penyamaan motor (bangku, baling-baling LEPAS)

1. Tutup `main.py` (port 14550 hanya bisa dipakai satu program), MAVProxy tetap jalan.
2. `python kalibrasi_esc.py` lalu pilih **1. Kalibrasi ESC**. Urutan sinyal ada di `CAL_SEQUENCE`; cocokkan dengan manual ESC-mu.
3. Pilih **3** (netral 1500): semua motor harus DIAM.
4. Pilih **2. Tes putaran motor** untuk mengukur tiap motor pada persen yang sama (mis. 20%).
5. Isi `MOTOR_SCALE` di `thruster_control/driver.py`: motor yang lebih kencang diberi angka lebih kecil (mis. 0.9) sampai putarannya sama. `MOTOR_TRIM` menggeser titik diam, `DEADBAND_US` mencegah motor berdesis.

### Satu thruster lebih lambat (mis. MAIN OUT 4)

Kode mengirim PWM yang sama ke keempat output (semua `MOTOR_SCALE` = 1.0), jadi beda kecepatan hampir pasti
datang dari luar logika. Cara membedakan penyebabnya:

1. **Parameter Pixhawk.** Saat connect, log GUI mencetak `SERVOn_MIN/MAX/TRIM/REVERSED` tiap output dan memberi
   peringatan kalau tidak sama. Nilai yang beda bisa membuat satu motor lebih lemah.
2. **Tukar kabel sinyal** output 3 dan 4 (atau tukar thrusternya). Kalau lemahnya **ikut berpindah**, penyebabnya
   ESC / motor / baling-baling / kabel daya. Kalau **tetap di MAIN OUT 4**, penyebabnya Pixhawk (parameter / output).
3. **Arus.** Ukur tegangan di ESC itu saat motor jalan penuh. Tegangan turun banyak = kabel daya terlalu kecil,
   konektor longgar, atau baterai/PDB tidak kuat.
4. Samakan lewat software dengan `kalibrasi_esc.py` **menu 6**: 4 motor jalan bersamaan, kamu naikkan skala motor
   yang lambat. Jalankan dua kali (maju, lalu mundur). Hasilnya ditempel ke `MOTOR_SCALE` dan `MOTOR_SCALE_REV`.
   Skala bisa sampai 2.0 karena `MAX_THRUST` baru memakai separuh rentang PWM. Ini cuma meratakan; kalau
   penyebabnya kekurangan arus, motor itu tetap tidak punya daya cadangan.

### Mode IDLE

Saat ARMED dan joystick tidak disentuh, keempat thruster berputar pelan dengan kecepatan sama (`IDLE_US`, default 40 us
di atas 1500, sudah dikalikan skala kalibrasi). DISARM / MATI TOTAL / STOP DARURAT tetap mematikan motor total.
Idle tidak aktif selama urutan awal ESC, kalau link Pixhawk putus, atau saat kill. Atur di `driver.py`:

| Konstanta | Default | Arti |
|---|---|---|
| `IDLE_ENABLED` | `True` | `False` = tanpa idle, motor diam di 1500 saat joystick dilepas |
| `IDLE_US` | `40` | Kecepatan idle. Naikkan kalau motor tidak berputar (di bawah deadband ESC) |
| `IDLE_DIR` | semua `+1` | Arah idle per motor. Idle searah maju/naik mendorong ROV; balik sebagian ke `-1` kalau ROV tidak boleh bergeser |

### Tombol MATI TOTAL
Di GUI, di bawah STOP DARURAT. Klik pertama mengunci: motor netral, DISARM, lalu sinyal motor dilepas (0 µs). Selama terkunci, ARM dan semua perintah gerak ditolak dan chip status menjadi MATI TOTAL. Klik lagi untuk RESET (status tetap DISARMED, ARM lagi bila siap). STOP DARURAT (SPASI) tetap seperti semula.

Mode pelepasan diatur `KILL_OUTPUT_MODE` di `driver.py` (`"release"` = 0 µs, `"neutral"` = tetap 1500). **Uji dulu dengan `kalibrasi_esc.py` menu 5** (baling-baling lepas): kalau motor tidak berhenti di 0 µs, pakai `"neutral"`. Jaminan mutlak mati total hanya pemutus daya fisik ke ESC.

### Motor masih berputar saat DISARM / netral 1500
Driver mengirim 1500 µs saat DISARM. Kalau motor tetap berputar padahal bar GUI menunjukkan 1500, ESC-nya tidak menganggap 1500 sebagai diam. Pakai `kalibrasi_esc.py` **menu 4 (Cari titik diam)**, baling-baling lepas:
1. Pilih motornya, lalu turunkan/naikkan PWM pelan-pelan (`-5`, `+5`, atau angka langsung).
2. Ketik `d` di nilai TERENDAH dan TERTINGGI saat motor diam, lalu `s`.
3. Hasil: titik diam bergeser sedikit (sampai ±80 µs) -> isi `MOTOR_TRIM` di `driver.py`. Titik diam jauh dari 1500 (mis. motor baru diam di ~1100) -> ESC bekerja SEARAH / belum mode dua arah, trim tidak bisa memperbaikinya; ESC harus diatur ke mode 3D/bidirectional atau diganti.

`FORCE_ARM = True` di `driver.py` membuat ARM melewati pre-arm Pixhawk. Ubah ke `False` kalau pre-arm sudah beres.

### Urutan awal ESC saat ARM (meniru kode teman)
Semua di bagian atas `thruster_control/driver.py`:

| Konstanta | Default | Fungsi |
|---|---|---|
| `ARM_INIT_ENABLED` | `True` | Setelah ARMED, semua motor dikunci 1500 selama `ARM_INIT_LOCK_S` (2 s, waktu ESC menyelesaikan bip awal). Perintah joystick diabaikan selama itu. |
| `ARM_INIT_SWEEP` | `{}` (mati) | Sapuan "bangun" ESC dari PWM rendah ke 1500 lalu turun lagi. Kode teman: `{"V_LEFT": 1310, "V_RIGHT": 1310}`. **1310 = reverse kuat, aktifkan hanya dengan baling-baling lepas.** |
| `DISARM_RELEASE_OUTPUT` | `True` | Selama DISARMED motor tidak diberi sinyal sama sekali (0 µs, GUI menampilkan OFF); sinyal baru muncul setelah ARM. Belum terbukti di Pixhawk-mu: uji dengan `kalibrasi_esc.py` menu 5. `False` = tetap kirim 1500. |
| `MOTOR_SCALE_REV` | semua `1.0` | Skala saat motor berputar mundur/turun (diisi terpisah dari `MOTOR_SCALE`, hasil menu 6 arah mundur). |
| `MOTOR_SCALE` | semua `1.0` | Semua motor sama kuat, tidak ada yang diredam. Turunkan hanya motor yang terukur lebih kencang. |

Saat konek, driver juga memberi peringatan di log kalau `BRD_SAFETY_DEFLT = 1` (safety switch bisa menahan output).

## 📷 Webcam di mini PC (stream ke laptop)

Webcam yang dicolok ke mini PC harus dikirim lewat jaringan, karena YOLO berjalan di laptop.

1. Copy `minipc/camera_stream.py` ke mini PC (folder yang sama dengan `link_guard.py`).
2. Di mini PC: `python camera_stream.py` (webcam `/dev/video0`, port 8080, 640x480). Opsi: `--device`, `--port`, `--width`, `--height`, `--fps`, `--quality`. `--demo` = gambar uji tanpa webcam.
3. Cek dari browser laptop: `http://IP_MINIPC:8080/` (gambar harus muncul).
4. Di laptop, `main.py`: `CAMERA_SOURCE = "http://IP_MINIPC:8080/video"`.

Kalau webcam terlepas, stream ditutup (GUI menampilkan KAMERA PUTUS) dan webcam dibuka ulang otomatis begitu dicolok lagi. IP mini PC dari router bisa berubah (DHCP): kunci IP-nya di pengaturan router (DHCP reservation).

## ⚠️ Sebelum uji di air
1. Lepas baling-baling. Tes ARM, DISARM, STOP DARURAT, SPASI, dan semua tombol joystick.
2. Tes **cabut kabel jaringan laptop** saat motor berputar: motor harus berhenti ±1 detik.
3. Siapkan **saklar pemutus daya fisik** yang mudah dijangkau.
=======
## 🛠️ Persiapan Awal (Dilakukan Sekali)

### 1. Clone Repositori
Pastikan SSH Key sudah terdaftar di akun GitHub Anda, lalu jalankan perintah berikut di terminal:
```bash
git clone git@github.com:USERNAME_ANDA/NAMA_REPO.git
cd NAMA_REPO
```

### 2. Pengaturan Virtual Environment (`venv`) untuk Python
Bagi divisi yang menggunakan Python (misalnya **Computer Vision** atau **GUI**), wajib membuat `venv` secara lokal agar versi *library* seragam:

1. Masuk ke folder divisi terkait (contoh: `cd computer-vision`).
2. Buat `venv`:
   * **Windows:** `python -m venv venv`
   * **Linux/macOS:** `python3 -m venv venv`
3. Aktifkan `venv`:
   * **Windows (CMD):** `venv\Scripts\activate`
   * **Windows (PowerShell):** `.\venv\Scripts\Activate.ps1`
   * **Linux/macOS/Git Bash:** `source venv/bin/activate`
4. Instal seluruh *library* yang dibutuhkan (jika file `requirements.txt` sudah tersedia):
   ```bash
   pip install -r requirements.txt
   ```

> **Catatan:** Jangan pernah meng-upload folder `venv/` ke GitHub. Jika Anda menginstal *library* baru, perbarui daftar paket dengan perintah: `pip freeze > requirements.txt`.
>>>>>>> origin/main

---

## 🚀 Panduan Push Kode & Kolaborasi Tim

<<<<<<< HEAD
Branch `main` dilindungi. **Dilarang `git push` langsung ke `main`.**

```bash
git checkout main && git pull origin main          # 1. ambil kode terbaru
git checkout -b gui/nama-fitur                     # 2. branch baru (gui/, cv/, thruster/)
git add . && git commit -m "Deskripsi perubahan"   # 3. commit
git push origin gui/nama-fitur                     # 4. push, lalu buat Pull Request
```

> Jangan upload folder `.venv/` atau `rekaman/`.
=======
Branch `main` dilindungi (*protected*). **Dilarang melakukan `git push` langsung ke `main`.** Ikuti langkah berikut setiap kali menambahkan atau mengubah kode:

### Langkah 1: Pastikan Kode Lokal Terbaru
Selalu ambil pembaruan terbaru dari `main` sebelum mulai bekerja:
```bash
git checkout main
git pull origin main
```

### Langkah 2: Buat Branch Baru
Buat *branch* baru sesuai dengan divisi dan fitur yang sedang dikerjakan. Gunakan awalan (`gui/`, `cv/`, atau `thruster/`):
```bash
# Contoh penamaan branch:
git checkout -b cv/deteksi-objek
git checkout -b gui/indikator-kedalaman
git checkout -b thruster/kalibrasi-pwm
```

### Langkah 3: Simpan Perubahan (Commit)
Setelah selesai menulis dan menguji kode di laptop masing-masing:
1. Cek file apa saja yang berubah:
   ```bash
   git status
   ```
2. Tambahkan file ke dalam *staging area* (pastikan tidak ada file sampah/log sementara):
   ```bash
   git add .
   ```
3. Buat pesan *commit* yang jelas dengan format `tipe(divisi): deskripsi singkat`:
   ```bash
   git commit -m "feat(cv): menambahkan filter warna bawah air"
   ```
   *(Gunakan awalan seperti `feat` untuk fitur baru, `fix` untuk perbaikan bug, atau `docs` untuk dokumentasi).*

### Langkah 4: Push ke GitHub
Kirim *branch* Anda ke repositori GitHub:
```bash
git push origin nama-branch-anda
# Contoh: git push origin cv/deteksi-objek
```

### Langkah 5: Buat Pull Request (PR)
1. Buka halaman repositori ini di browser (GitHub).
2. Akan muncul notifikasi kuning bertuliskan **Compare & pull request** pada *branch* yang baru saja Anda *push*. Klik tombol tersebut.
3. Tuliskan ringkasan perubahan yang Anda buat, lalu klik **Create pull request**.
4. Minta anggota tim lain untuk meninjau (*review*) kode Anda sebelum digabungkan (**Merge**) ke branch `main`.
>>>>>>> origin/main
