# Product Requirements Document (PRD) — CanChill (Kantin Fasilkom UI)

## 1. Ringkasan Produk
**CanChill** adalah aplikasi web *full-stack* pemesanan makanan dan minuman digital untuk ekosistem **Kantin Fakultas Ilmu Komputer Universitas Indonesia (Fasilkom UI)** yang dibangun dengan arsitektur **backend 100% Python menggunakan framework Flask**. Aplikasi ini dirancang dengan pendekatan *mobile-first* untuk meminimalkan antrean fisik antar-jam kuliah melalui pemesanan jarak jauh, penjadwalan *Pre-Order*, *Group Order* (titip bareng dengan pembagian pembayaran per anggota), *QR Pick-Up Verification*, serta dasbor operasional gerai secara *real-time*.

### Tumpukan Teknologi (*Tech Stack*)
* **Backend (100% Python):** Python 3.10+, Flask 3.1.0, Flask-SQLAlchemy 3.1.1, Werkzeug Security (`generate_password_hash` / `check_password_hash`)
* **Basis Data:** SQLite (`kantin.db`) dengan migrasi skema otomatis non-destruktif saat *startup* (kompatibel untuk migrasi ke PostgreSQL/MySQL)
* **Autentikasi & Keamanan (Hibrida):**
  * Manajemen sesi Flask terstandar & aman (`login_user`, `logout_user`, cookie `HttpOnly`, `SameSite=Lax`, rotasi token CSRF)
  * Autentikasi Lokal Modern: Registrasi dengan **Role Switcher** (`Mahasiswa` vs `Penjual Stan`), login dengan **Email atau Username** + Password Hash, serta *auto-setup* toko pertama kali (`/merchant/setup`)
  * Integrasi **SSO UI (CAS v2)** menggunakan pustaka `python-cas` lengkap dengan mode simulasi *localhost* (`/mock-sso-ui`)
* **Pemrosesan Media & QR Code:** Konversi dan kompresi gambar unggahan otomatis ke format **WebP** (`Pillow` + `pillow-heif`, batas maks. 10 MB, target <= 250 KB) serta pembangkitan kode QR pengambilan pesanan (`qrcode`)
* **Frontend & Optimasi Jaringan:** Server-side rendering menggunakan Jinja2 Templates, Tailwind CSS, Vanilla JavaScript, *Service Worker* (`/sw.js`), dan kompresi respons *Gzip*
* **Lokalisasi:** Dukungan dwibahasa (**Bahasa Indonesia `id`** & **Bahasa Inggris `en`**) dengan format mata uang Rupiah (`Rp`)

---

## 2. Target Pengguna & Peran (*User Roles*)

| Peran (`role`) | Deskripsi Pengguna | Hak Akses Utama |
| :--- | :--- | :--- |
| **Mahasiswa / Pelanggan (`customer`)** | Civitas akademika Fasilkom UI (daftar lokal dengan role Mahasiswa atau login instan via SSO UI). | Menjelajahi 9 gerai & katalog menu, membuat pesanan *Solo* maupun *Group Order*, memilih metode layanan (*Dine-in*, *Takeaway*, *Delivery* Gedung Baru), menggunakan keranjang per-gerai & *Reorder*, memantau status pesanan & QR pengambilan, serta memberi ulasan. |
| **Penjual / Mitra Gerai (`merchant`)** | Pengelola masing-masing gerai Kantin Fasilkom UI (Gerai A–I atau stan baru hasil registrasi). | Membuat profil stan pertama kali (`/merchant/setup`), mengelola status buka/tutup toko & jam operasional, memverifikasi pembayaran & QR pengambilan pesanan, memproses status antrean pesanan masuk secara *real-time*, mengelola katalog & stok menu, serta melihat analitik & ekspor laporan CSV. |

---

## 3. Arsitektur Basis Data (`models.py`)

* **`users`**: Menyimpan data akun pelanggan dan penjual:
  * `id` (Primary Key)
  * `full_name` (String, wajib; memiliki alias properti `name`)
  * `username` (String, unik, wajib, terindeks)
  * `email` (String, unik, wajib, terindeks)
  * `password_hash` (String, wajib — di-hash via `werkzeug.security`)
  * `has_local_password` (Boolean, default `True`; bernilai `False` untuk akun baru dari SSO UI hingga pengguna menambahkan password lokal)
  * `role` (String: `'customer'` atau `'merchant'`)
  * `phone` (String, opsional; memiliki alias properti `whatsapp`)
  * `npm` (String, opsional, terindeks — terisi otomatis saat login SSO UI)
  * `fakultas_org` (String, opsional — terisi otomatis saat login SSO UI)
  * `default_location` (String, default `'Gedung Baru Fasilkom UI'`)
  * `created_at` (DateTime WIB)
* **`stalls`** (alias `Merchant`): Menyimpan profil gerai kantin (`id`, `merchant_id`, `stall_code` A–Z, `name`, `slug`, `category`, `description`, `banner_url`, `rating`, `review_count`, `delivery_time`, `distance`, `open_hours`, `badge`, `is_open`, `is_open_manual`, `open_time`, `close_time`, `accept_dine_in`, `accept_takeaway`, `accept_delivery`).
* **`menu_items`**: Menyimpan daftar menu per gerai (`id`, `stall_id`, `name`, `category`, `filter_tag`, `price`, `description`, `stock`, `image_url`, `variants`, `is_available`, `is_popular`, `is_healthy`).
* **`orders`**: Menyimpan transaksi utama (`id`, `order_code` format `CNC-YYYYMMDD-XXXXX`, `queue_code` format `A-01`, `pickup_token` format `PKP-XXXXXX`, `customer_id`, `stall_id`, `fulfillment_method`, `service_type`, `delivery_location`, `delivery_floor`, `delivery_room`, `delivery_note`, `customer_whatsapp`, `order_time_type` ASAP/PREORDER, `scheduled_time`, `is_group_order`, `group_summary`, `payment_method`, `payment_channel`, `payment_status`, `payment_proof_status`, `subtotal`, `delivery_fee`, `service_fee`, `promo_code`, `discount_amount`, `total_amount`, `order_status`, `created_at`, `updated_at`).
* **`order_items`**: Rincian item dalam satu pesanan (`id`, `order_id`, `menu_item_id`, `menu_name`, `member_name`, `unit_price`, `quantity`, `variant`, `note`, `subtotal`).
* **`group_orders`, `group_order_members`, `group_order_items` & `group_carts`**: Mendukung sesi pemesanan bersama multi-pengguna lewat tautan berbagi (`/group/<group_code>`), pencatatan item per anggota (pengguna *login* maupun tamu *guest*), serta pelacakan status pembayaran individu sebelum *Host* mengirim pesanan.
* **`reviews`**: Menyimpan ulasan bintang (1–5) dan komentar pelanggan setelah pesanan berstatus `Selesai`, sekaligus memperbarui rata-rata *rating* gerai secara otomatis.

---

## 4. Spesifikasi Fitur Fungsional & Blueprint Flask

### A. Autentikasi Hibrida & Manajemen Sesi (`routes/auth.py`, `utils.py`)
* **Registrasi Multi-Role (`GET/POST /register`, alias `/signup`):**
  * Pemilih peran (**Role Switcher**) interaktif: **Mahasiswa (`customer`)** atau **Penjual Stan Kantin (`merchant`)**.
  * Validasi ketat: keunikan `email` & `username` (3–40 karakter alfanumerik/`.`/`_`), format email valid, panjang password minimal 6 karakter, dan kecocokan konfirmasi password.
  * Untuk peran `merchant`, tersedia kolom opsional **Nama Stan Kantin** (`stall_name`): jika diisi, stan langsung dibuat dan terhubung; jika dikosongkan, penjual otomatis diarahkan ke `/merchant/setup`.
* **Login Terpadu (`GET/POST /login` & `/merchant/login`):**
  * Mendukung login menggunakan **Email atau Username** + Password dengan tombol *show/hide password*.
  * Redirect cerdas setelah login:
    * `merchant` dengan stan -> `/merchant/dashboard`
    * `merchant` tanpa stan -> `/merchant/setup`
    * `customer` -> URL `next` yang aman atau Beranda Kantin Fasilkom (`/`)
  * Menyediakan akun demo cepat (`@mahasiswa` dan `@penjual1` s.d. `@penjual9`, password `password123`).
* **Integrasi SSO UI (CAS v2 & Simulasi Localhost):**
  * Autentikasi melalui `https://sso.ui.ac.id/cas2/` (`/login-sso`, `/logout-sso`) yang otomatis mengekstrak atribut `nama`, `npm`, `kd_org`, serta membuat `username` unik otomatis.
  * Mode simulasi lokal (`/mock-sso-ui`) dengan 3 akun mahasiswa UI dummy dan formulir data kustom.
  * Pengguna SSO UI dapat menambahkan password lokal melalui halaman profil (`/profile/password`) agar dapat login langsung dengan email/username.
* **Logout (`GET /logout` & `/logout-sso`):** Menghapus sesi secara aman via `logout_user()` dan mengarahkan kembali ke `/login` disertai pesan flash konfirmasi.
* **Proteksi Keamanan & Rute:**
  * Validasi token `csrf_token` pada seluruh permintaan `POST` (form & header `X-CSRFToken`/`X-CSRF-Token`).
  * `@login_required`: Memproteksi `/cart`, `/checkout`, `/orders`, `/orders/<order_code>`, `/profile`.
  * `@customer_required`: Memastikan transaksi pembeli hanya diakses oleh akun `customer`.
  * `@merchant_required` & `@merchant_account_required`: Memproteksi seluruh rute `/merchant/*` agar akun pembeli tidak dapat mengakses dasbor penjual, sekaligus mengarahkan penjual baru ke `/merchant/setup` bila belum memiliki stan.

### B. Eksplorasi Katalog & Pemesanan Pelanggan (`routes/customer.py` & `routes/api.py`)
* **Beranda & Katalog Pintar (`/`, `/kantin`, `/categories`):**
  * Menampilkan 9 gerai Kantin Fasilkom UI (Gerai A–I) tanpa informasi jarak (`45 m`), banner promo, kategori eksplorasi dengan highlight saat diarahkan (*hover/active*), tab filter cepat (`Semua`, `Hemat`, `Terlaris`, `Nasi`, `Ayam`, `Mie & Bakso`, `Minuman`, `Kopi & Teh`, `Menu Sehat`, `Cemilan`, `Pedas`, `Western`), serta pencarian *real-time* (`/api/search`).
  * Carousel menu di halaman utama dan katalog tidak menampilkan tombol `+` (klik kartu membuka detail menu/gerai).
* **Detail Gerai & Kustomisasi Menu (`/stall/<slug>`):** Menampilkan status buka/tutup gerai berdasarkan *toggle* manual maupun jam operasional WIB (`is_currently_open()`), ulasan pelanggan, tombol `+` untuk tambah cepat, pilihan varian/level pedas, serta catatan khusus penjual.
* **Keranjang Belanja 2-Tab & Reorder (`/cart`, diproteksi `@login_required`):**
  * **Tab Keranjang:** Mengelompokkan item per gerai (tampilan awal berupa kartu gerai; klik gerai membuka rincian item `- / +`, opsi layanan, jadwal, promo, dan tombol Checkout).
  * **Tab Reorder:** Menampilkan riwayat pesanan sebelumnya dengan tombol **Pesan Lagi** (`/orders/<order_code>/reorder`).
  * Pengaturan tipe waktu pesanan: **ASAP** atau **Pre-Order** pada slot jam jeda kuliah (`10:00`, `11:50`, `12:30`, `14:00`, `15:50`).
  * Penerapan kode promo (`/api/cart/promo`): `PACILHEMAT` (diskon 10% maks Rp 5.000, min. belanja Rp 15.000), `MABA2K` (potongan Rp 2.000, min. Rp 10.000), dan `FREEONGKIR` (gratis ongkir Rp 2.000 untuk layanan antar Gedung Baru, min. Rp 12.000).
* **Multi-User Group Order (`/group/<group_code>`):**
  * Host membuat sesi grup dari halaman gerai dan membagikan tautan unik (`GRP-XXXXXX`).
  * Teman dapat bergabung sebagai pengguna terdaftar maupun tamu (*guest*), menambahkan menu masing-masing, dan mengonfirmasi pembayaran individu (QRIS / E-Wallet).
  * Tombol kirim pesanan oleh Host aktif setelah seluruh anggota yang memiliki item berstatus **Paid**, menggabungkan seluruh pesanan menjadi satu kode antrean.
* **Checkout & Metode Layanan (`/checkout`):**
  * Memblokir transaksi jika gerai sedang tutup (`not stall.is_currently_open()`).
  * Opsi layanan dinamis sesuai pengaturan gerai: **Dine-in** (Rp 0), **Takeaway / Self Pick-Up** (Rp 0), atau **Delivery Kampus ke Gedung Baru Fasilkom UI** (ongkir flat Rp 2.000 dengan input wajib Lantai dan Ruang).
  * Metode pembayaran digital: **QRIS** (`KANTIN FASILKOM UI`) dan **E-Wallet** (`GoPay`, `OVO`, `DANA`, `ShopeePay`).
* **Live Order Tracking & QR Pengambilan (`/orders/<order_code>`):**
  * Pembaruan status otomatis melalui *polling* (`/api/orders/<order_code>/status`) melewati 4 tahap: `Sudah Masuk` -> `Sedang Disiapkan` -> `Ready Diambil` -> `Selesai`.
  * Pembangkitan **QR Code Pengambilan** (`/orders/<order_code>/qr`) berisi payload `CANCHILL|<order_code>|<pickup_token>` untuk dipindai penjual saat pengambilan.
  * Pembatalan pesanan mandiri selama status `Sudah Masuk` (mengembalikan stok otomatis) serta formulir ulasan bintang 1–5 setelah status `Selesai`.

### C. Dasbor Operasional Mitra Penjual (`routes/merchant.py` & `routes/api.py`)
* **Setup Stan Pertama Kali (`/merchant/setup`):** Formulir pembuatan profil stan awal (nama, kategori, jam operasional, layanan yang diterima) untuk penjual yang mendaftar tanpa mengisi nama stan.
* **Manajemen Pesanan Masuk Real-Time (`/merchant/dashboard`):**
  * *Polling* otomatis daftar pesanan masuk (`/api/merchant/orders`) beserta filter tab (`Semua`, `Aktif`, `Selesai`), rincian anggota *Group Order*, dan jadwal *Pre-Order*.
  * Verifikasi pembayaran pelanggan (`/merchant/orders/<id>/verify-payment`), pemajuan status antrean satu klik (`/merchant/orders/<id>/advance`), dan pembatalan pesanan dengan pengembalian stok otomatis.
  * **Verifikasi QR & Kode Pengambilan (`/api/merchant/orders/verify-qr`):** Memvalidasi token QR pelanggan atau kode antrean untuk menyelesaikan pesanan secara instan.
* **Pengaturan Toko & Jam Operasional (`/merchant/store/settings`):** Mengatur nama, deskripsi, *banner* toko (otomatis terkompresi ke WebP), jam buka/tutup (`HH:MM`), *toggle* buka/tutup darurat 1-klik (`/merchant/store/toggle-status`), serta mengaktifkan/menonaktifkan layanan *Dine-in*, *Takeaway*, dan *Delivery Kampus*.
* **Manajemen Menu & Stok (`/merchant/menus`):** Tambah, ubah, hapus, dan *toggle* ketersediaan menu beserta unggah foto menu (validasi anti-video, maks 10 MB, otomatis dikonversi & dikompresi ke WebP <= 250 KB), penanda *Menu Terlaris* (`is_popular`), dan *Menu Sehat* (`is_healthy`).
* **Analitik Penjualan & Ekspor CSV (`/merchant/analytics`):** Ringkasan pendapatan, total transaksi, rata-rata nilai pesanan, 5 menu terlaris, tren harian berdasarkan periode (`Hari Ini`, `7 Hari`, `30 Hari`, `Semua`), serta unduh laporan dalam format `.csv` (`/merchant/analytics/export`).

---

## 5. Panduan Desain & Kinerja Sistem
* **Responsivitas Mobile-First:** Tata letak dioptimalkan untuk layar ponsel mahasiswa dengan floating bottom navigation, floating CTA keranjang saat berada di halaman menu/gerai, kartu menu bersih tanpa info jarak, dan indikator stok/status gerai yang jelas.
* **Optimasi Jaringan Kampus:** Aset statis dan foto menu dikompresi ke format WebP dengan *cache* jangka panjang (`max-age=604800`), didukung kompresi *Gzip* untuk respons HTML/JSON dan *Service Worker* (`/sw.js`) agar tetap cepat diakses pada jaringan seluler kampus yang padat.
