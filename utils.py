from collections import OrderedDict
from functools import wraps
import io
import json
import os
import re
import secrets
from flask import session, redirect, url_for, flash, jsonify, request, current_app
from PIL import Image, ImageOps
from models import db, User, Stall, Order, GroupCart, wib_now

try:
    import pillow_heif
    pillow_heif.register_heif_opener()
    HEIF_SUPPORTED = True
except ImportError:
    HEIF_SUPPORTED = False

ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif"}
BLOCKED_VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".3gp", ".wmv", ".flv"}
MAX_IMAGE_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB raw limit
TARGET_COMPRESSED_BYTES = 250 * 1024       # Auto-compress target ~250 KB
MAX_IMAGE_DIMENSION = 1000                 # Max width/height in px

DELIVERY_FEE = 2000
SERVICE_FEE = 0

PROMO_CODES = {
    "PACILHEMAT": {
        "type": "percent",
        "value": 10,
        "max_discount": 5000,
        "min_subtotal": 15000,
        "label": "Diskon 10% (maks Rp 5.000, min. belanja Rp 15.000)",
    },
    "MABA2K": {
        "type": "flat",
        "value": 2000,
        "min_subtotal": 10000,
        "label": "Potongan langsung Rp 2.000 (min. belanja Rp 10.000)",
    },
    "FREEONGKIR": {
        "type": "delivery",
        "value": 2000,
        "min_subtotal": 12000,
        "label": "Gratis Ongkir Gedung Baru Rp 2.000 (min. Rp 12.000)",
    },
}


def calculate_promo_discount(promo_code: str, subtotal: int, delivery_fee: int):
    code = (promo_code or "").strip().upper()
    if not code or code not in PROMO_CODES:
        return 0, None, "Kode promo tidak ditemukan."
    promo = PROMO_CODES[code]
    if subtotal < promo.get("min_subtotal", 0):
        return (
            0,
            None,
            f"Minimal belanja {format_rupiah(promo['min_subtotal'])} untuk kode {code}.",
        )
    if promo["type"] == "percent":
        disc = int(round(subtotal * promo["value"] / 100))
        disc = min(disc, promo.get("max_discount", disc))
    elif promo["type"] == "delivery":
        if delivery_fee <= 0:
            return 0, None, "Kode FREEONGKIR hanya berlaku untuk metode Antar Gedung Baru."
        disc = min(delivery_fee, promo["value"])
    else:
        disc = min(subtotal, promo["value"])
    return disc, code, None

NEXT_STATUS_MAP = {
    "Sudah Masuk": "Sedang Disiapkan",
    "Sedang Disiapkan": "Ready Diambil",
    "Ready Diambil": "Selesai",
}

NEXT_ACTION_LABEL = {
    "Sudah Masuk": "Terima & Siapkan",
    "Sedang Disiapkan": "Tandai Ready Diambil",
    "Ready Diambil": "Selesaikan Pesanan",
}


def format_rupiah(value) -> str:
    try:
        amount = int(round(float(value or 0)))
    except (TypeError, ValueError):
        amount = 0
    formatted = f"{amount:,}".replace(",", ".")
    return f"Rp {formatted}"


def save_compressed_image(file_storage, prefix="menu"):
    """Validate image (allow JPG/PNG/WEBP/HEIC, block videos), resize & auto-compress to WebP."""
    if not file_storage or not file_storage.filename:
        return None, None

    filename = file_storage.filename.strip()
    ext = os.path.splitext(filename)[1].lower()
    mimetype = (file_storage.mimetype or "").lower()

    if ext in BLOCKED_VIDEO_EXTS or mimetype.startswith("video/"):
        return None, "Format video tidak didukung. Hanya menerima file foto (JPG, PNG, WEBP, HEIC)."

    if ext not in ALLOWED_IMAGE_EXTS:
        return None, "Format file tidak didukung. Gunakan foto JPG, PNG, WEBP, atau HEIC."

    raw_bytes = file_storage.read()
    if not raw_bytes:
        return None, "File foto kosong."

    if len(raw_bytes) > MAX_IMAGE_UPLOAD_BYTES:
        return None, "Ukuran foto melebihi batas maksimal 10 MB."

    try:
        img = Image.open(io.BytesIO(raw_bytes))
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            if img.mode == "P":
                img = img.convert("RGBA")
            bg.paste(img, mask=img.split()[-1] if "A" in img.mode else None)
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")
    except Exception:
        return None, "File tidak dapat dibaca sebagai gambar yang valid."

    # Resize down if larger than MAX_IMAGE_DIMENSION
    img.thumbnail((MAX_IMAGE_DIMENSION, MAX_IMAGE_DIMENSION), Image.Resampling.LANCZOS)

    # Iteratively compress to WebP until <= TARGET_COMPRESSED_BYTES
    out_buf = io.BytesIO()
    for quality in (82, 70, 58, 45, 35):
        out_buf.seek(0)
        out_buf.truncate(0)
        img.save(out_buf, format="WEBP", quality=quality, method=4)
        if out_buf.tell() <= TARGET_COMPRESSED_BYTES:
            break

    upload_dir = os.path.join(current_app.root_path, "static", "uploads")
    os.makedirs(upload_dir, exist_ok=True)
    saved_name = f"{prefix}_{secrets.token_hex(8)}.webp"
    saved_path = os.path.join(upload_dir, saved_name)
    with open(saved_path, "wb") as f:
        f.write(out_buf.getvalue())

    return f"/static/uploads/{saved_name}", None


def generate_queue_code(stall) -> str:
    """Generate daily sequential queue code per stall, e.g. A-01, A-02, B-01."""
    now = wib_now()
    today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today_count = Order.query.filter(
        Order.stall_id == stall.id,
        Order.created_at >= today_start,
    ).count()
    prefix = (stall.stall_code or chr(64 + ((stall.id - 1) % 26) + 1)).upper()
    return f"{prefix}-{today_count + 1:02d}"


def get_current_user():
    user_id = session.get("user_id")
    if not user_id:
        return None
    return User.query.get(user_id)


def is_safe_next_url(target: str) -> bool:
    if not target:
        return False
    cleaned = target.strip()
    return cleaned.startswith("/") and not cleaned.startswith("//")


def login_user(user: User, preserve_sso: bool = False) -> None:
    """Standardized, secure Flask session login with CSRF rotation."""
    lang = session.get("lang", "id")
    existing_cart = session.get("cart") if user.role == "customer" else None
    fulfillment = session.get("fulfillment_method", "pickup")
    sso_logged_in = session.get("sso_logged_in", False) if preserve_sso else False
    sso_is_mock = session.get("sso_is_mock", False) if preserve_sso else False

    session.clear()
    session.permanent = True
    session["lang"] = lang
    session["csrf_token"] = secrets.token_hex(16)
    session["user_id"] = user.id
    session["user_role"] = user.role
    session["user_name"] = user.full_name
    session["username"] = user.username
    session["fulfillment_method"] = fulfillment
    if existing_cart:
        session["cart"] = existing_cart
    if preserve_sso:
        session["sso_logged_in"] = sso_logged_in
        session["sso_is_mock"] = sso_is_mock
    session.modified = True


def logout_user() -> None:
    """Cleanly clear authenticated session while preserving language preference."""
    lang = session.get("lang", "id")
    for key in (
        "user_id",
        "merchant_id",
        "user_role",
        "role",
        "user_name",
        "username",
        "sso_logged_in",
        "sso_is_mock",
        "cart",
    ):
        session.pop(key, None)
    session.clear()
    session.permanent = True
    session["lang"] = lang
    session["csrf_token"] = secrets.token_hex(16)
    session.modified = True


def apply_no_cache_headers(response):
    """Prevent browsers or proxies from caching auth/merchant responses."""
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


def create_stall_for_merchant(
    user: User,
    stall_name: str,
    category: str = "Makanan & Minuman",
    description: str = "Stan kuliner pilihan di Kantin Fasilkom UI.",
    open_time: str = "07:30",
    close_time: str = "17:00",
    accept_dine_in: bool = True,
    accept_takeaway: bool = True,
    accept_delivery: bool = False,
) -> Stall:
    """Create and link a new Stall/Merchant store to a merchant User."""
    clean_name = (stall_name or "").strip()[:120]
    base_slug = re.sub(r"[^a-z0-9]+", "-", clean_name.lower()).strip("-") or f"stan-{user.id}"
    slug = base_slug[:100]
    suffix = 1
    while Stall.query.filter_by(slug=slug).first():
        suffix += 1
        slug = f"{base_slug[:90]}-{suffix}"

    used_codes = {s.stall_code for s in Stall.query.with_entities(Stall.stall_code).all()}
    stall_code = None
    for ch in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        if ch not in used_codes:
            stall_code = ch
            break
    if not stall_code:
        stall_code = f"S{user.id}"[:5]

    stall = Stall(
        merchant_id=user.id,
        stall_code=stall_code,
        name=clean_name,
        slug=slug,
        category=(category or "Makanan & Minuman").strip()[:80],
        description=(description or "Stan kuliner pilihan di Kantin Fasilkom UI.").strip(),
        banner_url="/static/images/stall_geprek.jpg",
        rating=5.0,
        review_count=0,
        delivery_time="10-15 mnt",
        open_hours=f"{open_time} - {close_time}",
        open_time=open_time,
        close_time=close_time,
        is_open=True,
        is_open_manual=True,
        accept_dine_in=accept_dine_in,
        accept_takeaway=accept_takeaway,
        accept_delivery=accept_delivery,
    )
    db.session.add(stall)
    db.session.commit()
    return stall


def get_cart():
    cart = session.get("cart")
    if not isinstance(cart, dict):
        cart = {
            "stall_id": None,
            "stall_name": None,
            "group_mode": False,
            "group_code": None,
            "active_member": "Saya",
            "promo_code": None,
            "items": [],
        }
    cart.setdefault("stall_id", None)
    cart.setdefault("stall_name", None)
    cart.setdefault("group_mode", False)
    cart.setdefault("group_code", None)
    cart.setdefault("active_member", "Saya")
    cart.setdefault("promo_code", None)
    if "items" not in cart or not isinstance(cart["items"], list):
        cart["items"] = []

    # Sync with shared DB GroupCart when in multi-device group mode
    if cart.get("group_mode") and cart.get("group_code"):
        gc = GroupCart.query.filter_by(code=cart["group_code"]).first()
        if gc:
            try:
                shared_items = json.loads(gc.items_json or "[]")
            except json.JSONDecodeError:
                shared_items = []
            cart["stall_id"] = gc.stall_id
            cart["stall_name"] = gc.stall_name
            cart["items"] = shared_items
    return cart


def save_cart(cart):
    if not cart or not cart.get("items"):
        group_mode = bool(cart.get("group_mode", False)) if cart else False
        group_code = cart.get("group_code") if cart else None
        if group_mode and not group_code:
            group_code = f"GRP-{secrets.token_hex(2).upper()}"
        new_cart = {
            "stall_id": None,
            "stall_name": None,
            "group_mode": group_mode,
            "group_code": group_code,
            "active_member": cart.get("active_member", "Saya") if cart else "Saya",
            "promo_code": None,
            "items": [],
        }
        session["cart"] = new_cart
        if group_mode and group_code:
            _sync_group_cart_db(new_cart)
    else:
        if cart.get("group_mode") and not cart.get("group_code"):
            cart["group_code"] = f"GRP-{secrets.token_hex(2).upper()}"
        cart.setdefault("promo_code", None)
        session["cart"] = cart
        if cart.get("group_mode") and cart.get("group_code"):
            _sync_group_cart_db(cart)
    session.modified = True


def _sync_group_cart_db(cart):
    code = cart.get("group_code")
    if not code:
        return
    try:
        gc = GroupCart.query.filter_by(code=code).first()
        if not gc:
            gc = GroupCart(code=code)
            db.session.add(gc)
        gc.stall_id = cart.get("stall_id")
        gc.stall_name = cart.get("stall_name")
        gc.items_json = json.dumps(cart.get("items", []))
        db.session.commit()
    except Exception:
        db.session.rollback()


def compute_group_breakdown(cart, delivery_fee: int):
    """Group cart items by member_name and split delivery_fee fairly."""
    items = cart.get("items", [])
    grouped = OrderedDict()
    for item in items:
        member = (item.get("member_name") or "").strip() or "Host"
        grouped.setdefault(member, []).append(item)

    members = list(grouped.keys())
    n = len(members)
    result = []
    if n == 0:
        return result

    base_share = delivery_fee // n
    rem = delivery_fee % n
    for idx, member in enumerate(members):
        m_items = grouped[member]
        items_sub = sum(int(i["price"]) * int(i["quantity"]) for i in m_items)
        share = base_share + (1 if idx < rem else 0)
        result.append(
            {
                "member_name": member,
                "items": m_items,
                "items_subtotal": items_sub,
                "delivery_share": share,
                "member_total": items_sub + share,
            }
        )
    return result


def compute_cart_totals(cart, fulfillment_method="pickup"):
    items = cart.get("items", [])
    subtotal = sum(int(item["price"]) * int(item["quantity"]) for item in items)
    total_qty = sum(int(item["quantity"]) for item in items)
    if total_qty == 0:
        return {
            "subtotal": 0,
            "delivery_fee": 0,
            "service_fee": 0,
            "promo_code": None,
            "discount": 0,
            "total": 0,
            "total_qty": 0,
            "fulfillment_method": fulfillment_method,
            "group_breakdown": [],
        }
    delivery_fee = DELIVERY_FEE if fulfillment_method == "delivery" else 0
    service_fee = SERVICE_FEE
    promo_code = cart.get("promo_code")
    discount, valid_code, _ = calculate_promo_discount(promo_code, subtotal, delivery_fee)
    total = max(0, subtotal + delivery_fee + service_fee - discount)
    group_breakdown = compute_group_breakdown(cart, delivery_fee)
    return {
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "service_fee": service_fee,
        "promo_code": valid_code,
        "discount": discount,
        "total": total,
        "total_qty": total_qty,
        "fulfillment_method": fulfillment_method,
        "group_breakdown": group_breakdown,
    }


def login_required(view_func):
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Silakan login terlebih dahulu."}), 401
            flash("Silakan login terlebih dahulu untuk melanjutkan.", "warning")
            return redirect(url_for("auth.login", next=request.full_path))
        return view_func(*args, **kwargs)

    return wrapper


def customer_required(view_func):
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Silakan login sebagai pelanggan."}), 401
            flash("Silakan login sebagai pelanggan untuk melanjutkan.", "warning")
            return redirect(url_for("auth.login", next=request.full_path))
        if user.role != "customer":
            if request.path.startswith("/api/"):
                return jsonify({"error": "Halaman ini khusus akun pelanggan."}), 403
            flash(
                "Anda login sebagai penjual. Silakan gunakan akun pelanggan untuk memesan.",
                "warning",
            )
            if not user.stall:
                return redirect(url_for("merchant.setup_store"))
            return redirect(url_for("merchant.dashboard"))
        return view_func(*args, **kwargs)

    return wrapper


def merchant_account_required(view_func):
    """Requires a logged-in merchant role, allowing first-time setup before stall exists."""
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Silakan login sebagai penjual."}), 401
            flash("Silakan login dengan akun penjual terlebih dahulu.", "warning")
            return redirect(url_for("auth.login", next=request.full_path))
        if user.role != "merchant":
            if request.path.startswith("/api/"):
                return jsonify({"error": "Akses ditolak. Khusus akun penjual."}), 403
            flash("Akses ditolak. Halaman ini khusus akun Penjual Stan.", "danger")
            return redirect(url_for("customer.welcome"))
        return view_func(*args, **kwargs)

    return wrapper


def merchant_required(view_func):
    @wraps(view_func)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if not user:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Silakan login sebagai penjual."}), 401
            flash("Silakan login dengan akun penjual terlebih dahulu.", "warning")
            return redirect(url_for("auth.login", next=request.full_path))
        if user.role != "merchant":
            if request.path.startswith("/api/"):
                return jsonify({"error": "Akses ditolak. Khusus akun penjual."}), 403
            flash("Akses ditolak. Halaman ini khusus akun Penjual Stan.", "danger")
            return redirect(url_for("customer.welcome"))
        if not user.stall:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Lengkapi profil stan kantin terlebih dahulu."}), 400
            flash("Lengkapi profil stan kantin Anda terlebih dahulu.", "info")
            return redirect(url_for("merchant.setup_store"))
        return view_func(*args, **kwargs)

    return wrapper
