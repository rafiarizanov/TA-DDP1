from collections import OrderedDict
import csv
from datetime import timedelta
import io
import json
import re
from flask import Blueprint, render_template, request, redirect, url_for, flash, Response, jsonify
from models import db, MenuItem, Order, ORDER_STATUSES, wib_now
from utils import (
    merchant_required,
    merchant_account_required,
    create_stall_for_merchant,
    get_current_user,
    logout_user,
    apply_no_cache_headers,
    NEXT_STATUS_MAP,
    NEXT_ACTION_LABEL,
    save_compressed_image,
)

merchant_bp = Blueprint("merchant", __name__, url_prefix="/merchant")


@merchant_bp.route("/logout", methods=["GET", "POST"])
def logout():
    logout_user()
    flash("Anda telah keluar dari akun penjual.", "info")
    return apply_no_cache_headers(redirect(url_for("auth.login")))


@merchant_bp.route("/setup", methods=["GET", "POST"])
@merchant_account_required
def setup_store():
    user = get_current_user()
    if user.stall:
        return redirect(url_for("merchant.dashboard"))

    if request.method == "POST":
        stall_name = request.form.get("stall_name", "").strip()
        category = request.form.get("category", "Makanan & Minuman").strip()
        description = request.form.get("description", "").strip()
        open_time = request.form.get("open_time", "07:30").strip() or "07:30"
        close_time = request.form.get("close_time", "17:00").strip() or "17:00"
        accept_dine_in = request.form.get("accept_dine_in") in ("on", "true", "1", "yes")
        accept_takeaway = request.form.get("accept_takeaway") in ("on", "true", "1", "yes")
        accept_delivery = request.form.get("accept_delivery") in ("on", "true", "1", "yes")

        if not stall_name:
            flash("Nama stan kantin wajib diisi.", "danger")
            return render_template("merchant/setup_store.html", user=user)

        if not (accept_dine_in or accept_takeaway or accept_delivery):
            accept_takeaway = True

        stall = create_stall_for_merchant(
            user=user,
            stall_name=stall_name,
            category=category,
            description=description or "Stan kuliner pilihan di Kantin Fasilkom UI.",
            open_time=open_time,
            close_time=close_time,
            accept_dine_in=accept_dine_in,
            accept_takeaway=accept_takeaway,
            accept_delivery=accept_delivery,
        )
        flash(f"Stan '{stall.name}' berhasil dibuat! Mulai tambahkan menu Anda.", "success")
        return redirect(url_for("merchant.dashboard"))

    return render_template("merchant/setup_store.html", user=user)


@merchant_bp.route("/dashboard")
@merchant_required
def dashboard():
    user = get_current_user()
    stall = user.stall
    status_filter = request.args.get("status", "all")

    all_orders = (
        Order.query.filter_by(stall_id=stall.id)
        .order_by(Order.created_at.desc())
        .all()
    )

    active_statuses = set(ORDER_STATUSES[:3])
    if status_filter == "active":
        orders = [o for o in all_orders if o.order_status in active_statuses]
    elif status_filter == "done":
        orders = [o for o in all_orders if o.order_status == "Selesai"]
    else:
        orders = all_orders

    order_groups = {}
    for o in orders:
        if o.is_group_order and o.group_summary:
            try:
                order_groups[o.id] = json.loads(o.group_summary)
            except json.JSONDecodeError:
                order_groups[o.id] = []

    active_count = sum(1 for o in all_orders if o.order_status in active_statuses)
    done_count = sum(1 for o in all_orders if o.order_status == "Selesai")
    revenue = sum(o.subtotal for o in all_orders if o.order_status != "Dibatalkan")
    available_menus = MenuItem.query.filter_by(
        stall_id=stall.id, is_available=True
    ).count()

    return render_template(
        "merchant/dashboard.html",
        stall=stall,
        orders=orders,
        order_groups=order_groups,
        status_filter=status_filter,
        active_count=active_count,
        done_count=done_count,
        revenue=revenue,
        available_menus=available_menus,
        next_status_map=NEXT_STATUS_MAP,
        next_action_label=NEXT_ACTION_LABEL,
    )


@merchant_bp.route("/orders/<int:order_id>/advance", methods=["POST"])
@merchant_required
def advance_order(order_id):
    user = get_current_user()
    order = Order.query.filter_by(id=order_id, stall_id=user.stall.id).first_or_404()
    next_status = NEXT_STATUS_MAP.get(order.order_status)
    if next_status:
        order.order_status = next_status
        db.session.commit()
        flash(
            f"Antrean {order.queue_code} ({order.order_code}) diperbarui menjadi '{next_status}'.",
            "success",
        )
    else:
        flash("Status pesanan sudah selesai atau tidak dapat diubah.", "info")
    return redirect(url_for("merchant.dashboard"))


@merchant_bp.route("/orders/<int:order_id>/cancel", methods=["POST"])
@merchant_required
def cancel_order(order_id):
    user = get_current_user()
    order = Order.query.filter_by(id=order_id, stall_id=user.stall.id).first_or_404()
    if order.order_status == "Sudah Masuk":
        order.order_status = "Dibatalkan"
        for item in order.items:
            if item.menu_item_id:
                menu_item = MenuItem.query.get(item.menu_item_id)
                if menu_item:
                    menu_item.stock += item.quantity
                    menu_item.is_available = True
        db.session.commit()
        flash(f"Pesanan {order.queue_code} dibatalkan dan stok dikembalikan.", "warning")
    else:
        flash("Hanya pesanan dengan status 'Sudah Masuk' yang dapat dibatalkan.", "danger")
    return redirect(url_for("merchant.dashboard"))


@merchant_bp.route("/orders/<int:order_id>/verify-payment", methods=["POST"])
@merchant_required
def verify_payment(order_id):
    user = get_current_user()
    order = Order.query.filter_by(id=order_id, stall_id=user.stall.id).first_or_404()
    if order.payment_proof_status == "pending_verification":
        order.payment_proof_status = "verified"
        order.payment_status = "Lunas (Verified)"
        db.session.commit()
        flash(
            f"Pembayaran pesanan {order.queue_code} ({order.order_code}) berhasil diverifikasi.",
            "success",
        )
    else:
        flash("Pembayaran pesanan ini sudah diverifikasi atau tidak menunggu verifikasi.", "info")
    return redirect(url_for("merchant.dashboard"))


@merchant_bp.route("/store/toggle-status", methods=["POST"])
@merchant_required
def toggle_store_status():
    user = get_current_user()
    stall = user.stall
    stall.is_open_manual = not stall.is_open_manual
    stall.is_open = stall.is_open_manual
    db.session.commit()

    currently_open = stall.is_currently_open()
    reason = stall.open_status_reason()
    wants_json = (
        request.is_json
        or request.headers.get("X-Requested-With") == "XMLHttpRequest"
    )
    if wants_json:
        return jsonify(
            {
                "ok": True,
                "is_open_manual": stall.is_open_manual,
                "is_currently_open": currently_open,
                "status_reason": reason,
            }
        )

    if stall.is_open_manual:
        flash(f"Toko {stall.name} diaktifkan ({reason}).", "success")
    else:
        flash(f"Toko {stall.name} ditutup sementara (Manual).", "warning")
    return redirect(request.referrer or url_for("merchant.dashboard"))


@merchant_bp.route("/store/settings", methods=["GET", "POST"])
@merchant_required
def store_settings():
    user = get_current_user()
    stall = user.stall

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        category = request.form.get("category", "").strip()
        description = request.form.get("description", "").strip()
        delivery_time = request.form.get("delivery_time", "").strip()
        open_time = request.form.get("open_time", "").strip()
        close_time = request.form.get("close_time", "").strip()

        accept_dine_in = request.form.get("accept_dine_in") == "on"
        accept_takeaway = request.form.get("accept_takeaway") == "on"
        accept_delivery = request.form.get("accept_delivery") == "on"

        if not name:
            flash("Nama gerai tidak boleh kosong.", "danger")
            return redirect(url_for("merchant.store_settings"))

        hhmm_re = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
        if not hhmm_re.match(open_time) or not hhmm_re.match(close_time):
            flash("Format jam buka dan jam tutup harus valid (HH:MM).", "danger")
            return redirect(url_for("merchant.store_settings"))

        if not (accept_dine_in or accept_takeaway or accept_delivery):
            flash(
                "Aktifkan minimal satu opsi layanan (Dine-in, Takeaway, atau Delivery Kampus).",
                "danger",
            )
            return redirect(url_for("merchant.store_settings"))

        banner_file = request.files.get("banner_file")
        if banner_file and banner_file.filename:
            saved_url, err = save_compressed_image(banner_file, prefix=f"stall_{stall.id}")
            if err:
                flash(err, "danger")
                return redirect(url_for("merchant.store_settings"))
            stall.banner_url = saved_url

        stall.name = name[:120]
        if category:
            stall.category = category[:80]
        if description:
            stall.description = description
        if delivery_time:
            stall.delivery_time = delivery_time[:40]
        stall.open_time = open_time
        stall.close_time = close_time
        stall.open_hours = f"{open_time} - {close_time}"
        stall.accept_dine_in = accept_dine_in
        stall.accept_takeaway = accept_takeaway
        stall.accept_delivery = accept_delivery

        db.session.commit()
        flash("Pengaturan toko, jadwal operasional, dan opsi layanan berhasil disimpan.", "success")
        return redirect(url_for("merchant.store_settings"))

    return render_template(
        "merchant/store_settings.html",
        stall=stall,
        now_wib=wib_now().strftime("%H:%M"),
    )


@merchant_bp.route("/stall/toggle", methods=["POST"])
@merchant_required
def toggle_stall():
    user = get_current_user()
    stall = user.stall
    stall.is_open_manual = not stall.is_open_manual
    stall.is_open = stall.is_open_manual
    db.session.commit()
    state_label = "BUKA" if stall.is_open_manual else "TUTUP"
    flash(f"Status gerai {stall.name} diubah menjadi {state_label}.", "success")
    return redirect(url_for("merchant.dashboard"))


@merchant_bp.route("/stall/edit", methods=["POST"])
@merchant_required
def edit_stall():
    user = get_current_user()
    stall = user.stall

    name = request.form.get("name", "").strip()
    category = request.form.get("category", "").strip()
    description = request.form.get("description", "").strip()
    open_hours = request.form.get("open_hours", "").strip()
    delivery_time = request.form.get("delivery_time", "").strip()

    if not name:
        flash("Nama gerai tidak boleh kosong.", "danger")
        return redirect(url_for("merchant.dashboard"))

    banner_file = request.files.get("banner_file")
    if banner_file and banner_file.filename:
        saved_url, err = save_compressed_image(banner_file, prefix=f"stall_{stall.id}")
        if err:
            flash(err, "danger")
            return redirect(url_for("merchant.dashboard"))
        stall.banner_url = saved_url

    stall.name = name[:120]
    if category:
        stall.category = category[:80]
    if description:
        stall.description = description
    if open_hours:
        stall.open_hours = open_hours[:50]
    if delivery_time:
        stall.delivery_time = delivery_time[:40]

    db.session.commit()
    flash("Profil gerai berhasil diperbarui.", "success")
    return redirect(url_for("merchant.dashboard"))


def _filter_orders_by_period(stall_id, period):
    now = wib_now()
    query = Order.query.filter_by(stall_id=stall_id)
    if period == "today":
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        query = query.filter(Order.created_at >= start)
    elif period == "week":
        start = (now - timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
        query = query.filter(Order.created_at >= start)
    elif period == "month":
        start = (now - timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
        query = query.filter(Order.created_at >= start)
    return query.order_by(Order.created_at.desc()).all()


@merchant_bp.route("/analytics")
@merchant_required
def analytics():
    user = get_current_user()
    stall = user.stall
    period = request.args.get("period", "week").strip().lower()
    if period not in ("today", "week", "month", "all"):
        period = "week"

    orders = _filter_orders_by_period(stall.id, period)
    valid_orders = [o for o in orders if o.order_status != "Dibatalkan"]
    done_orders = [o for o in orders if o.order_status == "Selesai"]
    cancelled_orders = [o for o in orders if o.order_status == "Dibatalkan"]

    total_revenue = sum(o.subtotal for o in valid_orders)
    avg_order = int(round(total_revenue / len(valid_orders))) if valid_orders else 0

    menu_stats = {}
    daily_stats = OrderedDict()
    for o in valid_orders:
        day_key = o.created_at.strftime("%d %b") if o.created_at else "-"
        if day_key not in daily_stats:
            daily_stats[day_key] = {"orders": 0, "revenue": 0}
        daily_stats[day_key]["orders"] += 1
        daily_stats[day_key]["revenue"] += o.subtotal

        for it in o.items:
            entry = menu_stats.setdefault(it.menu_name, {"name": it.menu_name, "qty": 0, "revenue": 0})
            entry["qty"] += it.quantity
            entry["revenue"] += it.subtotal

    top_menus = sorted(menu_stats.values(), key=lambda x: (-x["qty"], -x["revenue"]))[:5]

    return render_template(
        "merchant/analytics.html",
        stall=stall,
        period=period,
        total_orders=len(orders),
        valid_count=len(valid_orders),
        done_count=len(done_orders),
        cancelled_count=len(cancelled_orders),
        total_revenue=total_revenue,
        avg_order=avg_order,
        top_menus=top_menus,
        daily_stats=list(daily_stats.items()),
    )


@merchant_bp.route("/analytics/export")
@merchant_required
def export_analytics_csv():
    user = get_current_user()
    stall = user.stall
    period = request.args.get("period", "all").strip().lower()
    if period not in ("today", "week", "month", "all"):
        period = "all"

    orders = _filter_orders_by_period(stall.id, period)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Tanggal",
            "Kode Pesanan",
            "Antrean",
            "Pelanggan",
            "Metode",
            "Status",
            "Pembayaran",
            "Subtotal Menu (Rp)",
            "Total Bayar (Rp)",
        ]
    )
    for o in orders:
        writer.writerow(
            [
                o.created_at.strftime("%Y-%m-%d %H:%M") if o.created_at else "",
                o.order_code,
                o.queue_code,
                o.customer.name if o.customer else "",
                o.fulfillment_method,
                o.order_status,
                o.payment_method,
                o.subtotal,
                o.total_amount,
            ]
        )

    filename = f"laporan_{stall.slug}_{period}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@merchant_bp.route("/menus")
@merchant_required
def menus():
    user = get_current_user()
    stall = user.stall
    menu_items = (
        MenuItem.query.filter_by(stall_id=stall.id)
        .order_by(MenuItem.category.asc(), MenuItem.id.desc())
        .all()
    )
    preset_images = [
        ("/static/images/menu_a1_sate_ayam_nasi.webp", "Sate Ayam + Nasi"),
        ("/static/images/menu_c1_mie_ayam_polos.webp", "Mie Ayam / Yamin"),
        ("/static/images/menu_e1_es_teh_jumbo.webp", "Es Teh Manis Jumbo"),
        ("/static/images/menu_geprek.svg", "Ayam Geprek"),
        ("/static/images/menu_geprek_keju.svg", "Geprek Keju"),
        ("/static/images/menu_ayam_bakar.svg", "Ayam Panggang / Bakar"),
        ("/static/images/menu_nasi.svg", "Nasi / Nasi Goreng"),
        ("/static/images/menu_rendang.svg", "Nasi Spesial"),
        ("/static/images/menu_mie.svg", "Mie Ayam / Kwetiau"),
        ("/static/images/menu_bakso.svg", "Bakso / Soto Kuah"),
        ("/static/images/menu_kopi.svg", "Kopi"),
        ("/static/images/menu_matcha.svg", "Matcha"),
        ("/static/images/menu_toast.svg", "Roti Bakar / Toast"),
        ("/static/images/menu_jus.svg", "Jus Buah"),
        ("/static/images/menu_tea.svg", "Es Teh / Kelapa"),
        ("/static/images/menu_salad.svg", "Capcay / Salad / Smoothie"),
        ("/static/images/menu_snack.svg", "Snack / Rebusan"),
    ]
    return render_template(
        "merchant/menu_manage.html",
        stall=stall,
        menu_items=menu_items,
        preset_images=preset_images,
    )


@merchant_bp.route("/menus/add", methods=["POST"])
@merchant_required
def add_menu():
    user = get_current_user()
    stall = user.stall

    name = request.form.get("name", "").strip()
    category = request.form.get("category", "Makanan Utama").strip()
    filter_tag = request.form.get("filter_tag", "Nasi").strip()
    description = request.form.get("description", "").strip()
    variants = request.form.get("variants", "").strip()
    image_url = request.form.get("image_url", "/static/images/menu_nasi.svg").strip()
    image_file = request.files.get("image_file")
    if image_file and image_file.filename:
        saved_url, err = save_compressed_image(image_file, prefix=f"menu_{stall.id}")
        if err:
            flash(err, "danger")
            return redirect(url_for("merchant.menus"))
        image_url = saved_url
    is_popular = request.form.get("is_popular") == "on"
    is_healthy = request.form.get("is_healthy") == "on"

    try:
        price = int(request.form.get("price", 0))
        stock = max(0, int(request.form.get("stock", 10)))
    except ValueError:
        flash("Harga dan stok harus berupa angka valid.", "danger")
        return redirect(url_for("merchant.menus"))

    if not name or price <= 0:
        flash("Nama menu dan harga lebih dari 0 wajib diisi.", "danger")
        return redirect(url_for("merchant.menus"))

    menu_item = MenuItem(
        stall_id=stall.id,
        name=name,
        category=category or "Makanan Utama",
        filter_tag=filter_tag or "Nasi",
        price=price,
        description=description or f"{name} spesial dari {stall.name}.",
        stock=stock,
        image_url=image_url or "/static/images/menu_nasi.svg",
        variants=variants,
        is_available=stock > 0,
        is_popular=is_popular,
        is_healthy=is_healthy,
    )
    db.session.add(menu_item)
    db.session.commit()
    flash(f"Menu '{name}' berhasil ditambahkan.", "success")
    return redirect(url_for("merchant.menus"))


@merchant_bp.route("/menus/<int:menu_id>/edit", methods=["POST"])
@merchant_required
def edit_menu(menu_id):
    user = get_current_user()
    menu_item = MenuItem.query.filter_by(
        id=menu_id, stall_id=user.stall.id
    ).first_or_404()

    name = request.form.get("name", "").strip()
    category = request.form.get("category", "Makanan Utama").strip()
    filter_tag = request.form.get("filter_tag", "Nasi").strip()
    description = request.form.get("description", "").strip()
    variants = request.form.get("variants", "").strip()
    image_url = request.form.get("image_url", "").strip()
    image_file = request.files.get("image_file")
    if image_file and image_file.filename:
        saved_url, err = save_compressed_image(image_file, prefix=f"menu_{user.stall.id}")
        if err:
            flash(err, "danger")
            return redirect(url_for("merchant.menus"))
        image_url = saved_url
    is_popular = request.form.get("is_popular") == "on"
    is_healthy = request.form.get("is_healthy") == "on"

    try:
        price = int(request.form.get("price", menu_item.price))
        stock = max(0, int(request.form.get("stock", menu_item.stock)))
    except ValueError:
        flash("Harga dan stok harus berupa angka valid.", "danger")
        return redirect(url_for("merchant.menus"))

    if not name or price <= 0:
        flash("Nama menu dan harga valid wajib diisi.", "danger")
        return redirect(url_for("merchant.menus"))

    menu_item.name = name
    menu_item.category = category or menu_item.category
    menu_item.filter_tag = filter_tag or menu_item.filter_tag
    menu_item.price = price
    menu_item.stock = stock
    menu_item.description = description or menu_item.description
    menu_item.variants = variants
    if image_url:
        menu_item.image_url = image_url
    menu_item.is_popular = is_popular
    menu_item.is_healthy = is_healthy
    if stock == 0:
        menu_item.is_available = False

    db.session.commit()
    flash(f"Menu '{menu_item.name}' berhasil diperbarui.", "success")
    return redirect(url_for("merchant.menus"))


@merchant_bp.route("/menus/<int:menu_id>/toggle", methods=["POST"])
@merchant_required
def toggle_menu(menu_id):
    user = get_current_user()
    menu_item = MenuItem.query.filter_by(
        id=menu_id, stall_id=user.stall.id
    ).first_or_404()

    if not menu_item.is_available and menu_item.stock <= 0:
        menu_item.stock = 10
    menu_item.is_available = not menu_item.is_available
    db.session.commit()
    status_text = "Tersedia" if menu_item.is_available else "Habis"
    flash(f"Status '{menu_item.name}' diubah menjadi {status_text}.", "info")
    return redirect(url_for("merchant.menus"))


@merchant_bp.route("/menus/<int:menu_id>/delete", methods=["POST"])
@merchant_required
def delete_menu(menu_id):
    user = get_current_user()
    menu_item = MenuItem.query.filter_by(
        id=menu_id, stall_id=user.stall.id
    ).first_or_404()
    name = menu_item.name
    db.session.delete(menu_item)
    db.session.commit()
    flash(f"Menu '{name}' berhasil dihapus.", "info")
    return redirect(url_for("merchant.menus"))
