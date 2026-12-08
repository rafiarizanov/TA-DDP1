import io
import json
import secrets
from datetime import datetime, timezone
import uuid
from collections import OrderedDict
import qrcode
from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session,
    abort,
    send_file,
)
from models import (
    db,
    Stall,
    MenuItem,
    Order,
    OrderItem,
    Review,
    GroupCart,
    CATEGORY_TAGS,
    ORDER_STATUSES,
    PREORDER_SLOTS,
    wib_now,
)
from utils import (
    customer_required,
    get_current_user,
    get_cart,
    save_cart,
    compute_cart_totals,
    generate_queue_code,
    PROMO_CODES,
)

customer_bp = Blueprint("customer", __name__)


@customer_bp.route("/")
@customer_bp.route("/welcome")
def welcome():
    stalls_count = Stall.query.count()
    healthy_count = MenuItem.query.filter_by(is_healthy=True, is_available=True).count()
    budget_count = MenuItem.query.filter(
        MenuItem.price <= 15000, MenuItem.is_available.is_(True)
    ).count()
    return render_template(
        "customer/welcome.html",
        stalls_count=stalls_count,
        healthy_count=healthy_count,
        budget_count=budget_count,
    )


@customer_bp.route("/catalog")
@customer_bp.route("/katalog")
def catalog():
    selected_category = request.args.get("category", "semua").strip()
    rec_filter = request.args.get("rec", "all").strip().lower()
    if rec_filter not in ("all", "under15", "healthy"):
        rec_filter = "all"
    search_query = request.args.get("q", "").strip()

    all_stalls = Stall.query.order_by(Stall.stall_code.asc(), Stall.id.asc()).all()
    all_menus = MenuItem.query.order_by(
        MenuItem.is_popular.desc(), MenuItem.price.asc()
    ).all()

    filtered_menus = []
    for m in all_menus:
        if (
            selected_category
            and selected_category.lower() != "semua"
            and m.filter_tag.lower() != selected_category.lower()
        ):
            continue
        if rec_filter == "under15" and m.price > 15000:
            continue
        if rec_filter == "healthy" and not m.is_healthy:
            continue
        if search_query:
            ql = search_query.lower()
            if (
                ql not in m.name.lower()
                and ql not in m.description.lower()
                and ql not in m.stall.name.lower()
            ):
                continue
        filtered_menus.append(m)

    matching_menu_stall_ids = {m.stall_id for m in filtered_menus}
    stalls = []
    for s in all_stalls:
        if rec_filter in ("under15", "healthy"):
            if s.id in matching_menu_stall_ids:
                stalls.append(s)
        elif selected_category and selected_category.lower() != "semua":
            if (
                s.id in matching_menu_stall_ids
                or selected_category.lower() in s.category.lower()
            ):
                stalls.append(s)
        elif search_query:
            ql = search_query.lower()
            if (
                ql in s.name.lower()
                or ql in s.category.lower()
                or s.id in matching_menu_stall_ids
            ):
                stalls.append(s)
        else:
            stalls.append(s)

    featured_menus = (
        filtered_menus[:12]
        if (rec_filter != "all" or search_query or selected_category != "semua")
        else [m for m in all_menus if m.is_popular and m.is_orderable()][:8]
    )

    cart = get_cart()
    return render_template(
        "customer/index.html",
        stalls=stalls,
        featured_menus=featured_menus,
        categories=CATEGORY_TAGS,
        selected_category=selected_category,
        rec_filter=rec_filter,
        search_query=search_query,
        cart=cart,
    )


@customer_bp.route("/stall/<slug>")
def stall_detail(slug):
    stall = Stall.query.filter_by(slug=slug).first_or_404()
    rec_filter = request.args.get("rec", "all").strip().lower()
    if rec_filter not in ("all", "under15", "healthy"):
        rec_filter = "all"

    menus = (
        MenuItem.query.filter_by(stall_id=stall.id)
        .order_by(MenuItem.is_popular.desc(), MenuItem.category.asc(), MenuItem.id.asc())
        .all()
    )

    if rec_filter == "under15":
        menus = [m for m in menus if m.price <= 15000]
    elif rec_filter == "healthy":
        menus = [m for m in menus if m.is_healthy]

    grouped_menus = OrderedDict()
    for menu in menus:
        grouped_menus.setdefault(menu.category, []).append(menu)

    cart = get_cart()
    fulfillment = session.get("fulfillment_method", "pickup")
    totals = compute_cart_totals(cart, fulfillment)
    reviews = (
        Review.query.filter_by(stall_id=stall.id)
        .order_by(Review.created_at.desc())
        .limit(10)
        .all()
    )

    return render_template(
        "customer/stall_detail.html",
        stall=stall,
        grouped_menus=grouped_menus,
        rec_filter=rec_filter,
        cart=cart,
        totals=totals,
        reviews=reviews,
    )


@customer_bp.route("/cart")
def cart_page():
    cart = get_cart()
    fulfillment = session.get("fulfillment_method", "pickup")
    order_time_type = session.get("order_time_type", "ASAP")
    scheduled_time = session.get("scheduled_time", PREORDER_SLOTS[1])
    totals = compute_cart_totals(cart, fulfillment)
    stall = Stall.query.get(cart["stall_id"]) if cart.get("stall_id") else None

    return render_template(
        "customer/cart.html",
        cart=cart,
        stall=stall,
        totals=totals,
        fulfillment=fulfillment,
        order_time_type=order_time_type,
        scheduled_time=scheduled_time,
        preorder_slots=PREORDER_SLOTS,
        promo_codes=PROMO_CODES,
    )


@customer_bp.route("/group/<group_code>")
def join_group(group_code):
    code = group_code.strip().upper()
    gc = GroupCart.query.filter_by(code=code).first()
    if not gc:
        flash(f"Grup pesanan '{code}' tidak ditemukan atau sudah selesai.", "danger")
        return redirect(url_for("customer.catalog"))

    user = get_current_user()
    member_name = (
        request.args.get("name", "").strip()
        or (user.name.split()[0] if user else "")
        or "Teman"
    )
    try:
        items = json.loads(gc.items_json or "[]")
    except json.JSONDecodeError:
        items = []

    save_cart(
        {
            "stall_id": gc.stall_id,
            "stall_name": gc.stall_name,
            "group_mode": True,
            "group_code": gc.code,
            "active_member": member_name[:40],
            "promo_code": None,
            "items": items,
        }
    )
    flash(f"Berhasil bergabung ke Group Order {gc.code} sebagai '{member_name}'!", "success")
    if gc.stall_id:
        stall = Stall.query.get(gc.stall_id)
        if stall:
            return redirect(url_for("customer.stall_detail", slug=stall.slug))
    return redirect(url_for("customer.catalog"))


@customer_bp.route("/checkout", methods=["GET", "POST"])
@customer_required
def checkout():
    user = get_current_user()
    cart = get_cart()
    if not cart.get("items"):
        flash("Keranjang belanja Anda masih kosong.", "warning")
        return redirect(url_for("customer.catalog"))

    stall = Stall.query.get(cart["stall_id"])
    if not stall:
        save_cart({"stall_id": None, "stall_name": None, "items": []})
        flash("Gerai tidak ditemukan. Silakan pilih menu kembali.", "danger")
        return redirect(url_for("customer.catalog"))

    if not stall.is_open:
        flash(f"Maaf, {stall.name} sedang tutup saat ini.", "danger")
        return redirect(url_for("customer.stall_detail", slug=stall.slug))

    fulfillment = request.form.get(
        "fulfillment_method", session.get("fulfillment_method", "pickup")
    )
    if fulfillment not in ("delivery", "pickup"):
        fulfillment = "pickup"
    session["fulfillment_method"] = fulfillment

    order_time_type = request.form.get(
        "order_time_type", session.get("order_time_type", "ASAP")
    )
    if order_time_type not in ("ASAP", "PREORDER"):
        order_time_type = "ASAP"
    scheduled_time = (
        request.form.get("scheduled_time")
        or session.get("scheduled_time")
        or PREORDER_SLOTS[1]
    ).strip()

    totals = compute_cart_totals(cart, fulfillment)
    is_group = bool(cart.get("group_mode")) or len(totals["group_breakdown"]) > 1

    if request.method == "POST":
        delivery_floor = request.form.get("delivery_floor", "").strip()
        delivery_room = request.form.get("delivery_room", "").strip()
        delivery_note = request.form.get("delivery_note", "").strip()
        customer_whatsapp = request.form.get("customer_whatsapp", "").strip()

        if order_time_type == "PREORDER" and not scheduled_time:
            flash("Silakan pilih jam pengambilan/pengantaran untuk Pre-Order.", "danger")
            return render_template(
                "customer/checkout.html",
                cart=cart,
                stall=stall,
                totals=totals,
                fulfillment=fulfillment,
                order_time_type=order_time_type,
                scheduled_time=scheduled_time,
                preorder_slots=PREORDER_SLOTS,
                is_group=is_group,
                user=user,
            )

        if fulfillment == "delivery":
            if not delivery_floor or not delivery_room:
                flash(
                    "Mohon isi Lantai dan Ruang untuk pengantaran ke Gedung Baru Fasilkom UI.",
                    "danger",
                )
                return render_template(
                    "customer/checkout.html",
                    cart=cart,
                    stall=stall,
                    totals=totals,
                    fulfillment=fulfillment,
                    order_time_type=order_time_type,
                    scheduled_time=scheduled_time,
                    preorder_slots=PREORDER_SLOTS,
                    is_group=is_group,
                    user=user,
                )
            delivery_location = (
                f"Gedung Baru Fasilkom UI — {delivery_floor}, {delivery_room}"
            )
        else:
            delivery_floor = None
            delivery_room = None
            delivery_location = f"Self Pick-Up di {stall.name}"

        if not customer_whatsapp:
            flash("Nomor WhatsApp wajib diisi untuk koordinasi pesanan.", "danger")
            return render_template(
                "customer/checkout.html",
                cart=cart,
                stall=stall,
                totals=totals,
                fulfillment=fulfillment,
                order_time_type=order_time_type,
                scheduled_time=scheduled_time,
                preorder_slots=PREORDER_SLOTS,
                is_group=is_group,
                user=user,
            )

        # Payment validation (Group Order per-member vs Solo)
        group_summary_json = None
        if is_group:
            raw_group_payments = request.form.get("group_payments_json", "").strip()
            try:
                member_payments = json.loads(raw_group_payments) if raw_group_payments else []
            except json.JSONDecodeError:
                member_payments = []

            paid_map = {m.get("member_name"): m for m in member_payments if m.get("paid")}
            missing = [
                g["member_name"]
                for g in totals["group_breakdown"]
                if g["member_name"] not in paid_map
            ]
            if missing:
                flash(
                    f"Anggota berikut belum konfirmasi pembayaran: {', '.join(missing)}.",
                    "danger",
                )
                return render_template(
                    "customer/checkout.html",
                    cart=cart,
                    stall=stall,
                    totals=totals,
                    fulfillment=fulfillment,
                    order_time_type=order_time_type,
                    scheduled_time=scheduled_time,
                    preorder_slots=PREORDER_SLOTS,
                    is_group=is_group,
                    user=user,
                )

            summary_list = []
            for g in totals["group_breakdown"]:
                pm = paid_map[g["member_name"]]
                summary_list.append(
                    {
                        "member_name": g["member_name"],
                        "items_subtotal": g["items_subtotal"],
                        "delivery_share": g["delivery_share"],
                        "member_total": g["member_total"],
                        "payment_method": pm.get("payment_method", "QRIS"),
                        "payment_channel": pm.get("payment_channel", "KANTIN FASILKOM UI"),
                        "status": "Sudah Bayar",
                    }
                )
            group_summary_json = json.dumps(summary_list)
            payment_method = "Group Split (QRIS/E-Wallet)"
            payment_channel = f"{len(summary_list)} Anggota Lunas"
            payment_account = "Group Order"
        else:
            payment_method = request.form.get("payment_method", "QRIS").strip()
            payment_channel = request.form.get(
                "payment_channel", "KANTIN FASILKOM UI"
            ).strip()
            ewallet_phone = request.form.get("ewallet_phone", "").strip()
            if payment_method == "E-Wallet":
                payment_account = ewallet_phone or customer_whatsapp
                if payment_channel not in ("GoPay", "OVO", "DANA", "ShopeePay"):
                    payment_channel = "GoPay"
            else:
                payment_method = "QRIS"
                payment_channel = "KANTIN FASILKOM UI"
                payment_account = "QRIS"

        # Validate menu availability & stock atomically
        verified_items = []
        for item in cart["items"]:
            menu_item = MenuItem.query.get(item["menu_id"])
            qty = int(item["quantity"])
            if not menu_item or not menu_item.is_available:
                flash(
                    f"Menu '{item['name']}' sedang tidak tersedia. Silakan perbarui keranjang.",
                    "danger",
                )
                return redirect(url_for("customer.cart_page"))
            if menu_item.stock < qty:
                flash(
                    f"Stok '{menu_item.name}' tersisa {menu_item.stock}. Kurangi jumlah di keranjang.",
                    "danger",
                )
                return redirect(url_for("customer.cart_page"))
            verified_items.append((menu_item, qty, item))

        date_part = wib_now().strftime("%Y%m%d")
        rand_part = uuid.uuid4().hex[:5].upper()
        order_code = f"CNC-{date_part}-{rand_part}"
        queue_code = generate_queue_code(stall)
        pickup_token = f"PKP-{secrets.token_hex(6).upper()}"

        order = Order(
            order_code=order_code,
            queue_code=queue_code,
            pickup_token=pickup_token,
            customer_id=user.id,
            stall_id=stall.id,
            fulfillment_method=fulfillment,
            delivery_location=delivery_location,
            delivery_floor=delivery_floor,
            delivery_room=delivery_room,
            delivery_note=delivery_note,
            customer_whatsapp=customer_whatsapp,
            order_time_type=order_time_type,
            scheduled_time=scheduled_time if order_time_type == "PREORDER" else None,
            is_group_order=is_group,
            group_summary=group_summary_json,
            payment_method=payment_method,
            payment_channel=payment_channel,
            payment_account=payment_account,
            payment_status="Lunas (Paid)",
            subtotal=totals["subtotal"],
            delivery_fee=totals["delivery_fee"],
            service_fee=totals["service_fee"],
            promo_code=totals.get("promo_code"),
            discount_amount=totals.get("discount", 0),
            total_amount=totals["total"],
            order_status=ORDER_STATUSES[0],
        )
        db.session.add(order)
        db.session.flush()

        for menu_item, qty, raw_item in verified_items:
            menu_item.stock -= qty
            if menu_item.stock <= 0:
                menu_item.stock = 0
                menu_item.is_available = False

            order_item = OrderItem(
                order_id=order.id,
                menu_item_id=menu_item.id,
                menu_name=menu_item.name,
                member_name=raw_item.get("member_name") or None,
                unit_price=menu_item.price,
                quantity=qty,
                variant=raw_item.get("variant") or "",
                note=raw_item.get("note") or "",
                subtotal=menu_item.price * qty,
            )
            db.session.add(order_item)

        db.session.commit()
        save_cart(
            {
                "stall_id": None,
                "stall_name": None,
                "group_mode": False,
                "group_code": None,
                "active_member": "Saya",
                "items": [],
            }
        )
        session["order_time_type"] = "ASAP"
        flash(
            f"Pembayaran Lunas! Kode antrean Anda: {queue_code}",
            "success",
        )
        return redirect(url_for("customer.order_tracking", order_code=order.order_code))

    return render_template(
        "customer/checkout.html",
        cart=cart,
        stall=stall,
        totals=totals,
        fulfillment=fulfillment,
        order_time_type=order_time_type,
        scheduled_time=scheduled_time,
        preorder_slots=PREORDER_SLOTS,
        is_group=is_group,
        user=user,
    )


@customer_bp.route("/orders")
@customer_required
def order_history():
    user = get_current_user()
    orders = (
        Order.query.filter_by(customer_id=user.id)
        .order_by(Order.created_at.desc())
        .all()
    )
    return render_template("customer/order_history.html", orders=orders)


@customer_bp.route("/orders/<order_code>")
@customer_required
def order_tracking(order_code):
    user = get_current_user()
    order = Order.query.filter_by(order_code=order_code).first_or_404()
    if order.customer_id != user.id:
        abort(403)

    if not order.pickup_token:
        order.pickup_token = f"PKP-{secrets.token_hex(6).upper()}"
        db.session.commit()

    group_members = []
    if order.is_group_order and order.group_summary:
        try:
            group_members = json.loads(order.group_summary)
        except json.JSONDecodeError:
            group_members = []

    return render_template(
        "customer/order_tracking.html",
        order=order,
        statuses=ORDER_STATUSES,
        group_members=group_members,
    )


@customer_bp.route("/orders/<order_code>/qr")
@customer_required
def order_pickup_qr(order_code):
    user = get_current_user()
    order = Order.query.filter_by(order_code=order_code).first_or_404()
    if order.customer_id != user.id:
        abort(403)

    if not order.pickup_token:
        order.pickup_token = f"PKP-{secrets.token_hex(6).upper()}"
        db.session.commit()

    payload = f"CANCHILL|{order.order_code}|{order.pickup_token}"
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0B0E17", back_color="#FFFFFF")

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return send_file(buf, mimetype="image/png")


@customer_bp.route("/orders/<order_code>/cancel", methods=["POST"])
@customer_required
def cancel_my_order(order_code):
    user = get_current_user()
    order = Order.query.filter_by(order_code=order_code).first_or_404()
    if order.customer_id != user.id:
        abort(403)

    if order.order_status != "Sudah Masuk":
        flash(
            "Pesanan hanya dapat dibatalkan selama status masih 'Sudah Masuk'.",
            "danger",
        )
        return redirect(url_for("customer.order_tracking", order_code=order.order_code))

    order.order_status = "Dibatalkan"
    for item in order.items:
        if item.menu_item_id:
            menu_item = MenuItem.query.get(item.menu_item_id)
            if menu_item:
                menu_item.stock += item.quantity
                menu_item.is_available = True
    db.session.commit()
    flash(f"Pesanan {order.queue_code} berhasil dibatalkan.", "warning")
    return redirect(url_for("customer.order_tracking", order_code=order.order_code))


@customer_bp.route("/orders/<order_code>/reorder", methods=["POST"])
@customer_required
def reorder(order_code):
    user = get_current_user()
    order = Order.query.filter_by(order_code=order_code).first_or_404()
    if order.customer_id != user.id:
        abort(403)

    stall = order.stall
    if not stall or not stall.is_open:
        flash("Maaf, gerai sedang tutup saat ini.", "warning")
        return redirect(url_for("customer.order_history"))

    new_items = []
    skipped = []
    for it in order.items:
        menu_item = (
            MenuItem.query.get(it.menu_item_id)
            if it.menu_item_id
            else MenuItem.query.filter_by(stall_id=stall.id, name=it.menu_name).first()
        )
        if not menu_item or not menu_item.is_orderable():
            skipped.append(it.menu_name)
            continue
        qty = min(it.quantity, menu_item.stock)
        variant = it.variant or ""
        note = it.note or ""
        member_name = it.member_name or ""
        item_key = f"{menu_item.id}__{variant}__{note}__{member_name}"
        new_items.append(
            {
                "key": item_key,
                "menu_id": menu_item.id,
                "name": menu_item.name,
                "price": menu_item.price,
                "quantity": qty,
                "variant": variant,
                "note": note,
                "member_name": member_name,
                "image_url": menu_item.image_url,
            }
        )

    if not new_items:
        flash("Menu dari pesanan ini sedang habis atau tidak tersedia.", "danger")
        return redirect(url_for("customer.order_history"))

    save_cart(
        {
            "stall_id": stall.id,
            "stall_name": stall.name,
            "group_mode": False,
            "group_code": None,
            "active_member": "Saya",
            "items": new_items,
        }
    )
    if skipped:
        flash(
            f"Sebagian menu tidak tersedia dan dilewati: {', '.join(skipped)}.",
            "warning",
        )
    else:
        flash("Menu pesanan sebelumnya berhasil dimasukkan ke keranjang!", "success")
    return redirect(url_for("customer.cart_page"))


@customer_bp.route("/orders/<order_code>/review", methods=["POST"])
@customer_required
def submit_review(order_code):
    user = get_current_user()
    order = Order.query.filter_by(order_code=order_code).first_or_404()
    if order.customer_id != user.id:
        abort(403)

    if order.order_status != "Selesai":
        flash("Ulasan hanya dapat diberikan setelah pesanan selesai.", "warning")
        return redirect(url_for("customer.order_tracking", order_code=order.order_code))

    if order.review:
        flash("Anda sudah memberikan ulasan untuk pesanan ini.", "info")
        return redirect(url_for("customer.order_tracking", order_code=order.order_code))

    try:
        rating = int(request.form.get("rating", 0))
    except (TypeError, ValueError):
        rating = 0

    if rating < 1 or rating > 5:
        flash("Pilih rating antara 1 hingga 5 bintang.", "danger")
        return redirect(url_for("customer.order_tracking", order_code=order.order_code))

    comment = request.form.get("comment", "").strip()[:500]
    review = Review(
        order_id=order.id,
        stall_id=order.stall_id,
        customer_id=user.id,
        rating=rating,
        comment=comment,
    )
    db.session.add(review)

    # Update stall aggregate rating smoothly
    stall = order.stall
    old_count = int(stall.review_count or 0)
    old_rating = float(stall.rating or 4.8)
    new_count = old_count + 1
    stall.rating = round(((old_rating * old_count) + rating) / new_count, 2)
    stall.review_count = new_count

    db.session.commit()
    flash("Terima kasih! Ulasan Anda telah tersimpan.", "success")
    return redirect(url_for("customer.order_tracking", order_code=order.order_code))


@customer_bp.route("/profile", methods=["GET", "POST"])
@customer_required
def profile():
    user = get_current_user()
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        whatsapp = request.form.get("whatsapp", "").strip()
        default_location = request.form.get("default_location", "").strip()

        if not name or not whatsapp:
            flash("Nama dan nomor WhatsApp tidak boleh kosong.", "danger")
        else:
            user.name = name
            user.whatsapp = whatsapp
            if default_location:
                user.default_location = default_location[:140]
            db.session.commit()
            session["user_name"] = user.name
            flash("Profil berhasil diperbarui.", "success")
        return redirect(url_for("customer.profile"))

    return render_template("customer/profile.html", user=user)


@customer_bp.route("/profile/password", methods=["POST"])
@customer_required
def update_password():
    user = get_current_user()
    current_password = request.form.get("current_password", "")
    new_password = request.form.get("new_password", "")
    confirm_password = request.form.get("confirm_password", "")

    if user.has_local_password:
        if not current_password or not user.check_password(current_password):
            flash("Password saat ini tidak sesuai.", "danger")
            return redirect(url_for("customer.profile"))

    if len(new_password) < 6:
        flash("Password baru minimal 6 karakter.", "danger")
        return redirect(url_for("customer.profile"))

    if new_password != confirm_password:
        flash("Konfirmasi password baru tidak cocok.", "danger")
        return redirect(url_for("customer.profile"))

    first_time = not user.has_local_password
    user.set_password(new_password)
    user.has_local_password = True
    db.session.commit()

    if first_time:
        flash(
            f"Password berhasil ditambahkan! Lain kali Anda bisa login langsung pakai email {user.email} tanpa SSO UI.",
            "success",
        )
    else:
        flash("Password berhasil diperbarui.", "success")
    return redirect(url_for("customer.profile"))
