# Fasilkom Eats — Aplikasi Web Pemesanan Makanan Kantin Fasilkom UI

Aplikasi web full-stack pemesanan makanan jarak jauh untuk ekosistem **Kantin Fasilkom UI** bergaya **GrabFood** (`#00B14F`) menggunakan **Python Flask**, **SQLite (SQLAlchemy)**, **Tailwind CSS (CDN)**, **Jinja2**, dan **JavaScript**.

## Cara Menjalankan Aplikasi

1. Pastikan Python 3.10+ sudah terpasang.
2. Instal dependensi:
   ```bash
   pip install -r requirements.txt
   ```
3. Jalankan server Flask:
   ```bash
   python app.py
   ```
4. Buka browser dan akses:
   ```
   http://127.0.0.1:5000
   ```

Saat aplikasi pertama kali dijalankan, `kantin.db` otomatis dibuat dan fungsi `seed_database()` akan mengisi 5 akun penjual, 5 gerai Kantin Fasilkom UI (`A`–`E`), 30 menu lengkap, dan 1 akun pelanggan demo.

## Akun Demo Testing

Password semua akun demo: **`password123`**

### Pelanggan Demo
- `mahasiswa@kantin.com` (Rafi Mahasiswa UI)

### 5 Akun Penjual Kantin Fasilkom UI
1. `penjual1@kantin.com` &rarr; **Gerai A: Ayam Geprek & Penyet Fasilkom**
2. `penjual2@kantin.com` &rarr; **Gerai B: Mie Ayam & Bakso Pacil**
3. `penjual3@kantin.com` &rarr; **Gerai C: Nasi Goreng & Kwetiau Mas**
4. `penjual4@kantin.com` &rarr; **Gerai D: Kedai Kopi & Roti Bakar Fasilkom**
5. `penjual5@kantin.com` &rarr; **Gerai E: Jus Buah & Minuman Segar**

## Fitur Utama
- **5 Titik Lokasi Fasilkom UI:** Gedung Lama (Gedung A), Gedung Baru (Gedung B), Perpustakaan Fasilkom UI, Sekretariat BEM/Ristek/Lab Komputer, serta **Ambil Sendiri di Kantin (Self Pick-Up)** (Ongkir Rp 0).
- **Pembayaran QRIS & E-Wallet:** QRIS (`KANTIN FASILKOM UI`) & E-Wallet (GoPay, OVO, DANA, ShopeePay) dengan status otomatis **Lunas (Paid)**.
- **Kode Antrean Otomatis (`A-01`, `B-01`, ...) & 4 Tahap Status Sinkron:** `Sudah Masuk` &rarr; `Sedang Disiapkan` &rarr; `Ready Diambil` &rarr; `Selesai`.
- **SSO UI (CAS):** `/login-sso` & `/logout-sso` (`python-cas` ke `https://sso.ui.ac.id/cas2/`) serta `/mock-sso-ui` saat `DEBUG=True`.
- **Multi-Bahasa (ID | EN):** Pengubah bahasa di navbar atas dengan format mata uang tetap Rupiah (`Rp`).
