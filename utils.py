from collections import OrderedDict
from functools import wraps
import secrets
from flask import session, redirect, url_for, flash, jsonify, request
from models import User, Order, wib_now

DELIVERY_FEE = 2000
SERVICE_FEE = 0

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


def get_cart():
    cart = session.get("cart")
    if not isinstance(cart, dict):
        return {
            "stall_id": None,
            "stall_name": None,
            "group_mode": False,
            "group_code": None,
            "active_member": "Saya",
            "items": [],
        }
    cart.setdefault("stall_id", None)
    cart.setdefault("stall_name", None)
    cart.setdefault("group_mode", False)
    cart.setdefault("group_code", None)
    cart.setdefault("active_member", "Saya")
    if "items" not in cart or not isinstance(cart["items"], list):
        cart["items"] = []
    return cart


def save_cart(cart):
    if not cart or not cart.get("items"):
        session["cart"] = {
            "stall_id": None,
            "stall_name": None,
            "group_mode": bool(cart.get("group_mode", False)) if cart else False,
            "group_code": cart.get("group_code") if cart else None,
            "active_member": cart.get("active_member", "Saya") if cart else "Saya",
            "items": [],
        }
    else:
        if cart.get("group_mode") and not cart.get("group_code"):
            cart["group_code"] = f"GRP-{secrets.token_hex(2).upper()}"
        session["cart"] = cart
    session.modified = True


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
            "total": 0,
            "total_qty": 0,
            "fulfillment_method": fulfillment_method,
            "group_breakdown": [],
        }
    delivery_fee = DELIVERY_FEE if fulfillment_method == "delivery" else 0
    service_fee = SERVICE_FEE
    total = subtotal + delivery_fee + service_fee
    group_breakdown = compute_group_breakdown(cart, delivery_fee)
    return {
        "subtotal": subtotal,
        "delivery_fee": delivery_fee,
        "service_fee": service_fee,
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
            return redirect(url_for("merchant.dashboard"))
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
            return redirect(url_for("auth.merchant_login", next=request.full_path))
        if user.role != "merchant" or not user.stall:
            if request.path.startswith("/api/"):
                return jsonify({"error": "Akses ditolak. Khusus akun penjual."}), 403
            flash("Halaman ini khusus akun penjual.", "danger")
            return redirect(url_for("customer.catalog"))
        return view_func(*args, **kwargs)

    return wrapper
