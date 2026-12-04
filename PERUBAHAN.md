# Perubahan dari versi sebelumnya

**Tidak berubah:** port `udpin:0.0.0.0:14550`, MAIN OUT 1-4, `SERVOx_FUNCTION = 0`, ARM/DISARM, ramp 25 µs, batas tenaga 50%, gain awal 20% (±5%), mixing thruster, nomor axis & tombol joystick, model `best.pt` dan cara membaca payload.

## Keselamatan
| Sebelumnya | Sekarang |
|---|---|
| Link laptop–mini PC putus → motor bisa terus berputar | `minipc/link_guard.py` menetralkan motor + DISARM ±1 detik setelah laptop hilang |
| ARM dari layar saat stick didorong → motor langsung jalan | ARM ditolak sampai stick di tengah |
| Joystick dicolok saat stick didorong → titik tengah salah | Kalibrasi menunggu stick dilepas |
| Tidak ada pintasan darurat | **SPASI** = STOP DARURAT |

## Fungsi
| Sebelumnya | Sekarang |
|---|---|
| Tombol MAJU dll. berhenti sendiri ±1 detik | Bergerak selama ditahan, berhenti saat dilepas |
| PWM di layar = perintah, bukan yang dikirim | Layar menampilkan PWM yang benar-benar dikirim |
| Kamera putus → gambar membeku | Tanda "KAMERA PUTUS" + buka ulang otomatis |
| Gagal konek / ARM ditolak hanya di terminal | Log di GUI + tombol KONEK ULANG PIXHAWK |
| Video dan YOLO satu antrean (video patah-patah) | Dua thread terpisah, FPS video dan AI ditampilkan terpisah |
| `best.pt` dicari dari folder tempat program dijalankan | Dicari dari folder proyek |

## Fitur baru di GUI
Tema hijau taktis, waktu misi, radar arah target (dari kamera), horizon buatan, heading/roll/pitch/baterai dari Pixhawk, HUD kamera, SNAPSHOT dan REKAM (folder `rekaman/`), checklist misi, log kejadian, status sistem, tombol gain.

## File
| File | Status |
|---|---|
| `gui/rov_gui.py` | Ditulis ulang |
| `gui/gui_controller.py`, `gui/rov_joystick.py` | Diperbaiki (mapping sama) |
| `thruster_control/driver.py` | Ditambah: PWM asli, status link, sensor, log, konek ulang, tanda hidup |
| `thruster_control/movement.py` | Tambahan kecil (`normalized_power`) |
| `backend/communication.py` | Tambah field opsional (`out_pwm`, `gain`, sensor, `ai_fps`) |
| `computer_vision/vision.py` | Dua thread, kamera putus, path model |
| `computer_vision/requirements.txt` | Tambah PyQt5, pymavlink, pygame; torch dikeluarkan; format UTF-8 |
| `main.py` | Baris `...` dihapus, `CAMERA_SOURCE`, layar penuh |
| `test_gui.py`, `lihat_tampilan.py` | Diperbaiki (sebelumnya error) |
| `minipc/link_guard.py` | Baru |
| `README.md` | Nama folder dan cara pakai diperbarui |
