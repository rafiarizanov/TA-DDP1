# CanChill — Pre-Order & Order Tracking Kantin Fasilkom UI

Aplikasi web pemesanan makanan dan pemantauan status pesanan untuk ekosistem **Kantin Fasilkom UI**. CanChill dirancang agar mahasiswa bisa memesan lebih awal (pre-order) atau patungan (`group order`) sebelum jam istirahat memuncak, sekaligus memantau progres pesanan dan mengambil makanan lewat verifikasi QR tanpa antre lama di depan gerai.

## Fitur Utama
- **Pre-Order & Jadwal Pengambilan:** Pesan lebih awal (`ASAP` atau slot waktu pre-order) serta pilih titik ambil di area Fasilkom UI atau *self pick-up* di gerai.
- **Group Order (Patungan):** Buat kode grup pesanan agar teman-teman bisa memilih item masing-masing sebelum digabung saat checkout.
- **Pelacakan Status Real-Time & QR Pickup:** Pemantauan tahapan pesanan (`Sudah Masuk` → `Sedang Disiapkan` → `Ready Diambil` → `Selesai`) beserta token QR untuk validasi saat pengambilan.
- **Dashboard Pedagang:** Kelola menu dan stok, pantau pesanan masuk, verifikasi QR pengambilan, serta lihat ringkasan analitik gerai.
- **Autentikasi & Multi-Bahasa:** Mendukung login akun lokal maupun integrasi SSO UI (CAS), serta pengalihan bahasa Indonesia / Inggris (`ID` | `EN`).

## Dependensi & Tech Stack
Daftar paket Python tercatat di `requirements.txt`:
- **Flask (`3.1.0`) & Werkzeug (`3.1.3`)** — kerangka aplikasi web dan utilitas keamanan/routing.
- **Flask-SQLAlchemy (`3.1.1`)** — ORM untuk pengelolaan database relasional (SQLite secara default).
- **python-cas (`1.6.0`)** — autentikasi Single Sign-On UI berbasis protokol CAS.
- **qrcode (`8.2`)** — pembuatan kode QR untuk verifikasi pengambilan pesanan.
- **pillow (`>=10.0.0`) & pillow-heif (`>=10.0.0`)** — pemrosesan dan kompresi gambar menu yang diunggah.

Di sisi antarmuka, aplikasi menggunakan **Jinja2**, **Tailwind CSS**, **Vanilla JavaScript**, serta dukungan **PWA** (`manifest.json` & `sw.js`).

## Instalasi & Cara Menjalankan

1. **Clone repository**
   ```bash
   git clone https://github.com/rafiarizanov/TA-DDP1.git
   cd TA-DDP1
   ```

2. **Buat dan aktifkan virtual environment (disarankan)**
   ```bash
   python -m venv .venv
   # Windows (PowerShell):
   .venv\Scripts\Activate.ps1
   # macOS / Linux:
   source .venv/bin/activate
   ```

3. **Instal dependensi**
   ```bash
   pip install -r requirements.txt
   ```

4. **Jalankan aplikasi**
   ```bash
   python app.py
   ```
   Akses aplikasi melalui browser di `http://127.0.0.1:5000`. Saat pertama kali dijalankan, database SQLite (`kantin.db`) akan dibuat otomatis dan diisi data awal gerai, menu, serta akun demo melalui `seed.py`.

## Akun Demo Testing

Password default untuk akun demo: `password123`

- **Pelanggan:** `mahasiswa@kantin.com`
- **Penjual (Gerai A–I):** `penjual1@kantin.com` s.d. `penjual9@kantin.com`

## Struktur Folder

```text
TA-DDP1/
├── app.py              # Inisialisasi aplikasi Flask, konfigurasi, dan middleware
├── models.py           # Definisi model/tabel database SQLAlchemy
├── seed.py             # Data awal gerai, menu, promo, dan akun contoh
├── utils.py            # Fungsi bantu (keranjang, kode antrean, promo, gambar)
├── translations.py     # Kamus teks multi-bahasa (ID / EN)
├── requirements.txt    # Daftar dependensi Python
├── .gitignore          # Aturan file/folder yang diabaikan Git
├── routes/             # Blueprint rute aplikasi
│   ├── auth.py         # Login, registrasi, dan alur SSO CAS
│   ├── customer.py     # Katalog, keranjang, checkout, group order, tracking
│   ├── merchant.py     # Dashboard gerai, manajemen menu, verifikasi, analitik
│   └── api.py          # Endpoint JSON untuk pencarian, keranjang, status, QR
├── templates/          # Template HTML Jinja2
│   ├── base.html       # Layout dasar halaman
│   ├── auth/           # Halaman login & daftar
│   ├── customer/       # Halaman pelanggan (katalog, cart, checkout, orders, dll.)
│   └── merchant/       # Halaman pedagang (dashboard, menu, pesanan, analitik)
└── static/             # Aset statis (CSS, JS, manifest PWA, service worker)
```

## Konfigurasi `.gitignore` & Keterbacaan Kode
- File `.gitignore` mengecualikan artefak lingkungan lokal seperti `.venv/`, `__pycache__/`, `kantin.db`, `*.sqlite3`, `static/uploads/`, dan `.env` agar tidak ikut ter-commit ke repository.
- Kode dipisah berdasarkan tanggung jawab (`app.py`, `models.py`, `utils.py`, `translations.py`, serta modul di `routes/`) dan template dikelompokkan per peran (`customer/`, `merchant/`, `auth/`) sehingga alur fitur lebih mudah ditelusuri dan dirawat.

## Riwayat Commit Seluruh Anggota
Riwayat kontribusi dan commit tiap anggota tim dapat dilihat langsung pada tab **Commits** atau **Contributors** di repository GitHub (`https://github.com/rafiarizanov/TA-DDP1`), atau melalui terminal lokal dengan perintah:
```bash
git log --stat
git shortlog -sn --all
```