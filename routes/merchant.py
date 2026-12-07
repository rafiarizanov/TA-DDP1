import json
from flask import Blueprint, render_template, request, redirect, url_for, flash
from models import db, MenuItem, Order, ORDER_STATUSES
from utils import (
    merchant_required,
    get_current_user,
    NEXT_STATUS_MAP,
    NEXT_ACTION_LABEL,
)

merchant_bp = Blueprint("merchant", __name__, url_prefix="/merchant")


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


@merchant_bp.route("/stall/toggle", methods=["POST"])
@merchant_required
def toggle_stall():
    user = get_current_user()
    stall = user.stall
    stall.is_open = not stall.is_open
    db.session.commit()
    state_label = "BUKA" if stall.is_open else "TUTUP"
    flash(f"Status gerai {stall.name} diubah menjadi {state_label}.", "success")
    return redirect(url_for("merchant.dashboard"))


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
