import json
import secrets
from flask import Blueprint, request, jsonify, session
from models import db, MenuItem, Stall, Order, ORDER_STATUSES
from utils import (
    get_current_user,
    get_cart,
    save_cart,
    compute_cart_totals,
    calculate_promo_discount,
    format_rupiah,
    customer_required,
    merchant_required,
    NEXT_STATUS_MAP,
    NEXT_ACTION_LABEL,
)

api_bp = Blueprint("api", __name__, url_prefix="/api")


@api_bp.route("/search")
def search():
    q = (request.args.get("q") or "").strip()
    category = (request.args.get("category") or "semua").strip()
    rec = (request.args.get("rec") or "all").strip().lower()

    all_stalls = Stall.query.order_by(Stall.stall_code.asc(), Stall.id.asc()).all()
    all_menus = MenuItem.query.order_by(
        MenuItem.is_popular.desc(), MenuItem.price.asc()
    ).all()

    matched_menus = []
    for m in all_menus:
        if (
            category
            and category.lower() != "semua"
            and m.filter_tag.lower() != category.lower()
        ):
            continue
        if rec == "under15" and m.price > 15000:
            continue
        if rec == "healthy" and not m.is_healthy:
            continue
        if q:
            ql = q.lower()
            if (
                ql not in m.name.lower()
                and ql not in m.description.lower()
                and ql not in m.stall.name.lower()
            ):
                continue
        matched_menus.append(m)

    matching_stall_ids = {m.stall_id for m in matched_menus}
    stalls = []
    for s in all_stalls:
        if rec in ("under15", "healthy"):
            if s.id in matching_stall_ids:
                stalls.append(s)
        elif category and category.lower() != "semua":
            if (
                s.id in matching_stall_ids
                or category.lower() in s.category.lower()
            ):
                stalls.append(s)
        elif q:
            ql = q.lower()
            if (
                ql in s.name.lower()
                or ql in s.category.lower()
                or s.id in matching_stall_ids
            ):
                stalls.append(s)
        else:
            stalls.append(s)

    menu_results = [
        {
            "id": m.id,
            "name": m.name,
            "price": m.price,
            "price_formatted": format_rupiah(m.price),
            "description": m.description,
            "stock": m.stock,
            "image_url": m.image_url,
            "variants": m.variant_list(),
            "stall_name": m.stall.name,
            "stall_slug": m.stall.slug,
            "is_healthy": m.is_healthy,
            "is_orderable": m.is_orderable() and m.stall.is_open,
        }
        for m in matched_menus[:12]
    ]

    stall_results = [
        {
            "id": s.id,
            "stall_code": s.stall_code,
            "name": s.name,
            "slug": s.slug,
            "category": s.category,
            "description": s.description,
            "banner_url": s.banner_url,
            "rating": s.rating,
            "review_count": s.review_count,
            "delivery_time": s.delivery_time,
            "distance": s.distance,
            "badge": s.badge,
            "is_open": s.is_open,
        }
        for s in stalls
    ]

    return jsonify({"stalls": stall_results, "menus": menu_results})


@api_bp.route("/cart")
def api_get_cart():
    cart = get_cart()
    fulfillment = session.get("fulfillment_method", "pickup")
    totals = compute_cart_totals(cart, fulfillment)
    return jsonify({"cart": cart, "totals": totals})


@api_bp.route("/cart/group", methods=["POST"])
def api_toggle_group():
    data = request.get_json(silent=True) or {}
    cart = get_cart()

    if "group_mode" in data:
        cart["group_mode"] = bool(data["group_mode"])
        if cart["group_mode"] and not cart.get("group_code"):
            cart["group_code"] = f"GRP-{secrets.token_hex(2).upper()}"

    if "active_member" in data:
        member = (data.get("active_member") or "").strip()
        if member:
            cart["active_member"] = member[:40]

    save_cart(cart)
    fulfillment = session.get("fulfillment_method", "pickup")
    totals = compute_cart_totals(cart, fulfillment)
    return jsonify({"ok": True, "cart": cart, "totals": totals})


@api_bp.route("/cart/schedule", methods=["POST"])
def api_set_schedule():
    data = request.get_json(silent=True) or {}
    order_time_type = data.get("order_time_type", "ASAP")
    scheduled_time = (data.get("scheduled_time") or "").strip()

    if order_time_type not in ("ASAP", "PREORDER"):
        return jsonify({"error": "Tipe waktu pesanan tidak valid."}), 400

    session["order_time_type"] = order_time_type
    if order_time_type == "PREORDER" and scheduled_time:
        session["scheduled_time"] = scheduled_time
    elif order_time_type == "ASAP":
        session["scheduled_time"] = None
    session.modified = True

    return jsonify(
        {
            "ok": True,
            "order_time_type": session["order_time_type"],
            "scheduled_time": session.get("scheduled_time"),
        }
    )


@api_bp.route("/cart/add", methods=["POST"])
def api_add_to_cart():
    data = request.get_json(silent=True) or {}
    menu_id = data.get("menu_id")
    raw_qty = data.get("quantity", 1)
    try:
        quantity = int(raw_qty if raw_qty is not None and raw_qty != "" else 1)
    except (TypeError, ValueError):
        return jsonify({"error": "Jumlah pesanan harus berupa angka valid."}), 400
    variant = (data.get("variant") or "").strip()
    note = (data.get("note") or "").strip()
    member_name = (data.get("member_name") or "").strip()
    replace_stall = bool(data.get("replace_stall", False))

    if quantity < 1:
        quantity = 1

    menu_item = MenuItem.query.get(menu_id)
    if not menu_item:
        return jsonify({"error": "Menu tidak ditemukan."}), 404

    if not menu_item.stall.is_currently_open():
        return jsonify({"error": f"{menu_item.stall.name}: {menu_item.stall.open_status_reason()}."}), 400

    if not menu_item.is_orderable():
        return jsonify({"error": "Menu ini sedang habis atau tidak tersedia."}), 400

    cart = get_cart()
    if (
        cart.get("stall_id")
        and cart["stall_id"] != menu_item.stall_id
        and cart.get("items")
    ):
        if not replace_stall:
            return (
                jsonify(
                    {
                        "conflict": True,
                        "current_stall_name": cart.get("stall_name"),
                        "new_stall_name": menu_item.stall.name,
                    }
                ),
                409,
            )
        cart["items"] = []

    if cart.get("group_mode"):
        if not member_name:
            member_name = cart.get("active_member") or "Saya"
        else:
            cart["active_member"] = member_name
    elif member_name:
        cart["group_mode"] = True
        cart["active_member"] = member_name

    cart["stall_id"] = menu_item.stall_id
    cart["stall_name"] = menu_item.stall.name

    item_key = f"{menu_item.id}__{variant}__{note}__{member_name}"
    existing = next((i for i in cart["items"] if i["key"] == item_key), None)
    new_qty = (existing["quantity"] if existing else 0) + quantity

    other_qty = sum(
        i["quantity"]
        for i in cart["items"]
        if i["menu_id"] == menu_item.id and i["key"] != item_key
    )
    if other_qty + new_qty > menu_item.stock:
        return (
            jsonify(
                {
                    "error": f"Stok {menu_item.name} hanya tersisa {menu_item.stock} porsi."
                }
            ),
            400,
        )

    if existing:
        existing["quantity"] = new_qty
    else:
        cart["items"].append(
            {
                "key": item_key,
                "menu_id": menu_item.id,
                "name": menu_item.name,
                "price": menu_item.price,
                "quantity": quantity,
                "variant": variant,
                "note": note,
                "member_name": member_name,
                "image_url": menu_item.image_url,
            }
        )

    save_cart(cart)
    fulfillment = session.get("fulfillment_method", "pickup")
    totals = compute_cart_totals(cart, fulfillment)
    return jsonify({"ok": True, "cart": cart, "totals": totals})


@api_bp.route("/cart/update", methods=["POST"])
def api_update_cart():
    data = request.get_json(silent=True) or {}
    key = data.get("key")
    raw_qty = data.get("quantity", 0)
    try:
        quantity = int(raw_qty if raw_qty is not None and raw_qty != "" else 0)
    except (TypeError, ValueError):
        return jsonify({"error": "Jumlah item harus berupa angka valid."}), 400

    cart = get_cart()
    item = next((i for i in cart["items"] if i["key"] == key), None)
    if not item:
        return jsonify({"error": "Item tidak ditemukan di keranjang."}), 404

    if quantity <= 0:
        cart["items"] = [i for i in cart["items"] if i["key"] != key]
    else:
        menu_item = MenuItem.query.get(item["menu_id"])
        if menu_item:
            other_qty = sum(
                i["quantity"]
                for i in cart["items"]
                if i["menu_id"] == menu_item.id and i["key"] != key
            )
            if other_qty + quantity > menu_item.stock:
                return (
                    jsonify(
                        {
                            "error": f"Stok {menu_item.name} maksimal {menu_item.stock}."
                        }
                    ),
                    400,
                )
        item["quantity"] = quantity

    save_cart(cart)
    fulfillment = session.get("fulfillment_method", "pickup")
    totals = compute_cart_totals(cart, fulfillment)
    return jsonify({"ok": True, "cart": cart, "totals": totals})


@api_bp.route("/cart/fulfillment", methods=["POST"])
def api_set_fulfillment():
    data = request.get_json(silent=True) or {}
    service_type = (data.get("service_type") or "").strip()
    if service_type in ("dine_in", "takeaway", "delivery"):
        session["service_type"] = service_type
        method = "delivery" if service_type == "delivery" else "pickup"
    else:
        method = data.get("fulfillment_method", "pickup")
        if method not in ("delivery", "pickup"):
            return jsonify({"error": "Metode pengambilan tidak valid."}), 400
        session["service_type"] = "delivery" if method == "delivery" else "takeaway"
    session["fulfillment_method"] = method
    session.modified = True
    cart = get_cart()
    totals = compute_cart_totals(cart, method)
    return jsonify(
        {
            "ok": True,
            "totals": totals,
            "fulfillment_method": method,
            "service_type": session.get("service_type"),
        }
    )


@api_bp.route("/cart/clear", methods=["POST"])
def api_clear_cart():
    save_cart(
        {
            "stall_id": None,
            "stall_name": None,
            "group_mode": False,
            "group_code": None,
            "active_member": "Saya",
            "promo_code": None,
            "items": [],
        }
    )
    return jsonify({"ok": True})


@api_bp.route("/cart/promo", methods=["POST"])
def api_apply_promo():
    data = request.get_json(silent=True) or {}
    raw_code = (data.get("promo_code") or "").strip().upper()
    cart = get_cart()
    fulfillment = session.get("fulfillment_method", "pickup")

    if not raw_code:
        cart["promo_code"] = None
        save_cart(cart)
        totals = compute_cart_totals(cart, fulfillment)
        return jsonify({"ok": True, "removed": True, "totals": totals})

    totals_before = compute_cart_totals({**cart, "promo_code": None}, fulfillment)
    discount, valid_code, err = calculate_promo_discount(
        raw_code, totals_before["subtotal"], totals_before["delivery_fee"]
    )
    if err:
        return jsonify({"error": err}), 400

    cart["promo_code"] = valid_code
    save_cart(cart)
    totals = compute_cart_totals(cart, fulfillment)
    return jsonify(
        {
            "ok": True,
            "promo_code": valid_code,
            "discount": discount,
            "discount_formatted": format_rupiah(discount),
            "totals": totals,
        }
    )


@api_bp.route("/orders/<order_code>/status")
@customer_required
def api_order_status(order_code):
    user = get_current_user()
    order = Order.query.filter_by(order_code=order_code).first()
    if not order:
        return jsonify({"error": "Pesanan tidak ditemukan."}), 404
    if order.customer_id != user.id:
        return jsonify({"error": "Akses ditolak."}), 403

    step_index = (
        ORDER_STATUSES.index(order.order_status)
        if order.order_status in ORDER_STATUSES
        else -1
    )
    return jsonify(
        {
            "order_code": order.order_code,
            "queue_code": order.queue_code,
            "payment_status": order.payment_status,
            "order_status": order.order_status,
            "status": order.order_status,
            "order_time_type": order.order_time_type,
            "scheduled_time": order.scheduled_time,
            "step_index": step_index,
            "updated_at": order.updated_at.strftime("%H:%M:%S")
            if order.updated_at
            else "",
        }
    )


@api_bp.route("/merchant/orders")
@merchant_required
def api_merchant_orders():
    user = get_current_user()
    stall = user.stall
    orders = (
        Order.query.filter_by(stall_id=stall.id)
        .order_by(Order.created_at.desc())
        .all()
    )
    active_statuses = set(ORDER_STATUSES[:3])

    serialized = []
    for o in orders:
        group_members = []
        if o.is_group_order and o.group_summary:
            try:
                group_members = json.loads(o.group_summary)
            except json.JSONDecodeError:
                group_members = []

        serialized.append(
            {
                "id": o.id,
                "order_code": o.order_code,
                "queue_code": o.queue_code,
                "customer_name": o.customer.name,
                "customer_whatsapp": o.customer_whatsapp,
                "fulfillment_method": o.fulfillment_method,
                "service_type": o.service_type,
                "delivery_location": o.delivery_location,
                "delivery_floor": o.delivery_floor or "",
                "delivery_room": o.delivery_room or "",
                "delivery_note": o.delivery_note or "",
                "order_time_type": o.order_time_type,
                "scheduled_time": o.scheduled_time or "",
                "is_group_order": o.is_group_order,
                "group_members": group_members,
                "payment_method": o.payment_method,
                "payment_channel": o.payment_channel or "",
                "payment_status": o.payment_status,
                "payment_proof_status": o.payment_proof_status,
                "subtotal": o.subtotal,
                "subtotal_formatted": format_rupiah(o.subtotal),
                "total_amount": o.total_amount,
                "total_formatted": format_rupiah(o.total_amount),
                "order_status": o.order_status,
                "status": o.order_status,
                "next_status": NEXT_STATUS_MAP.get(o.order_status),
                "next_action_label": NEXT_ACTION_LABEL.get(o.order_status),
                "created_at": o.created_at.strftime("%d %b %Y, %H:%M")
                if o.created_at
                else "",
                "items": [
                    {
                        "name": it.menu_name,
                        "member_name": it.member_name or "",
                        "quantity": it.quantity,
                        "variant": it.variant or "",
                        "note": it.note or "",
                        "subtotal_formatted": format_rupiah(it.subtotal),
                    }
                    for it in o.items
                ],
            }
        )

    return jsonify(
        {
            "orders": serialized,
            "active_count": sum(1 for o in orders if o.order_status in active_statuses),
            "done_count": sum(1 for o in orders if o.order_status == "Selesai"),
            "revenue": sum(o.subtotal for o in orders if o.order_status != "Dibatalkan"),
            "revenue_formatted": format_rupiah(
                sum(o.subtotal for o in orders if o.order_status != "Dibatalkan")
            ),
        }
    )


@api_bp.route("/merchant/orders/<int:order_id>/verify-payment", methods=["POST"])
@merchant_required
def api_merchant_verify_payment(order_id):
    user = get_current_user()
    order = Order.query.filter_by(id=order_id, stall_id=user.stall.id).first()
    if not order:
        return jsonify({"error": "Pesanan tidak ditemukan."}), 404
    if order.payment_proof_status != "pending_verification":
        return jsonify({"error": "Pesanan tidak dalam status menunggu verifikasi pembayaran."}), 400
    order.payment_proof_status = "verified"
    order.payment_status = "Lunas (Verified)"
    db.session.commit()
    return jsonify(
        {
            "ok": True,
            "order_id": order.id,
            "queue_code": order.queue_code,
            "payment_proof_status": order.payment_proof_status,
            "payment_status": order.payment_status,
        }
    )


@api_bp.route("/merchant/orders/<int:order_id>/advance", methods=["POST"])
@merchant_required
def api_merchant_advance(order_id):
    user = get_current_user()
    order = Order.query.filter_by(id=order_id, stall_id=user.stall.id).first()
    if not order:
        return jsonify({"error": "Pesanan tidak ditemukan."}), 404

    next_status = NEXT_STATUS_MAP.get(order.order_status)
    if not next_status:
        return jsonify({"error": "Pesanan sudah selesai atau dibatalkan."}), 400

    order.order_status = next_status
    db.session.commit()
    return jsonify(
        {
            "ok": True,
            "queue_code": order.queue_code,
            "order_status": order.order_status,
            "status": order.order_status,
            "next_status": NEXT_STATUS_MAP.get(order.order_status),
            "next_action_label": NEXT_ACTION_LABEL.get(order.order_status),
        }
    )


@api_bp.route("/merchant/orders/verify-qr", methods=["POST"])
@merchant_required
def api_merchant_verify_qr():
    user = get_current_user()
    stall = user.stall
    data = request.get_json(silent=True) or {}
    raw = (data.get("qr_data") or "").strip()
    if not raw:
        return jsonify({"error": "Kode QR atau kode pesanan tidak boleh kosong."}), 400

    order = None
    if raw.startswith("CANCHILL|"):
        parts = raw.split("|")
        if len(parts) == 3:
            _, code, token = parts
            order = Order.query.filter_by(
                order_code=code.strip(),
                pickup_token=token.strip(),
                stall_id=stall.id,
            ).first()
    else:
        # Fallback: manual entry by order_code or active queue_code
        order = Order.query.filter_by(order_code=raw.upper(), stall_id=stall.id).first()
        if not order:
            order = (
                Order.query.filter(
                    Order.stall_id == stall.id,
                    Order.queue_code == raw.upper(),
                    Order.order_status.in_(ORDER_STATUSES[:3]),
                )
                .order_by(Order.created_at.desc())
                .first()
            )

    if not order:
        return (
            jsonify(
                {
                    "error": "QR / Kode pesanan tidak valid atau bukan milik gerai Anda."
                }
            ),
            404,
        )

    if order.order_status == "Dibatalkan":
        return jsonify({"error": "Pesanan ini sudah dibatalkan."}), 400
    if order.order_status == "Selesai":
        return jsonify({"error": f"Pesanan {order.queue_code} sudah pernah diambil."}), 400

    order.order_status = "Selesai"
    db.session.commit()
    return jsonify(
        {
            "ok": True,
            "order_code": order.order_code,
            "queue_code": order.queue_code,
            "customer_name": order.customer.name,
            "order_status": order.order_status,
            "message": f"Pengambilan terverifikasi! Pesanan {order.queue_code} ({order.customer.name}) selesai.",
        }
    )
