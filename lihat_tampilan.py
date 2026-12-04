"""
lihat_tampilan.py - Lihat semua panel GUI dengan data sensor palsu.
Tanpa Pixhawk, tanpa kamera. Jalankan: python lihat_tampilan.py
"""
import os
import sys

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from test_gui import run

if __name__ == "__main__":
    run(fake_sensors=True)
