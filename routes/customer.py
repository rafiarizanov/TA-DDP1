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
    jsonify,
)
from models import (
    db,
    Stall,
    MenuItem,
    Order,
    OrderItem,
    Review,
    GroupCart,
    GroupOrder,
    GroupOrderMember,
    GroupOrderItem,
    CATEGORY_TAGS,
    ORDER_STATUSES,
    PREORDER_SLOTS,
    FOOD_MASCOT_AVATARS,
    VALID_MASCOT_SLUGS,
    wib_now,
)
from utils import (
    login_required,
    customer_required,
    get_current_user,
    get_cart,
    save_cart,
    compute_cart_totals,
    generate_queue_code,
    format_rupiah,
    DELIVERY_FEE,
    PROMO_CODES,
)

customer_bp = Blueprint("customer", __name__)


HOME_ROUND_CATEGORIES = [
    {
        "name": "Makanan",
        "slug": "makanan",
        "image_url": "https://images.unsplash.com/photo-1668839746796-c5bca3982957?auto=format&fit=crop&w=300&q=80",
    },
    {
        "name": "Minuman",
        "slug": "minuman",
        "image_url": "https://images.unsplash.com/photo-1534778101976-62847782c213?auto=format&fit=crop&w=300&q=80",
    },
    {
        "name": "Western",
        "slug": "western",
        "image_url": "https://images.unsplash.com/photo-1752922151020-ae72047af7ee?auto=format&fit=crop&w=300&q=80",
    },
    {
        "name": "Rice",
        "slug": "rice",
        "image_url": "https://images.unsplash.com/photo-1542095496-1ee6599fe563?auto=format&fit=crop&w=300&q=80",
    },
    {
        "name": "Chicken",
        "slug": "chicken",
        "image_url": "https://images.unsplash.com/photo-1626082927389-6cd097cdc6ec?auto=format&fit=crop&w=300&q=80",
    },
    {
        "name": "Mie & Bakso",
        "slug": "mie-bakso",
        "image_url": "https://images.unsplash.com/photo-1623341214825-9f4f963727da?auto=format&fit=crop&w=300&q=80",
    },
    {
        "name": "Beef",
        "slug": "beef",
        "image_url": "https://images.unsplash.com/photo-1701480253822-1842236c9a97?auto=format&fit=crop&w=300&q=80",
    },
    {
        "name": "Snack",
        "slug": "snack",
        "image_url": "https://images.unsplash.com/photo-1493770348161-369560ae357d?auto=format&fit=crop&w=300&q=80",
    },
    {
        "name": "Menu Sehat",
        "slug": "menu-sehat",
        "image_url": "https://images.unsplash.com/photo-1569419910356-f63064754fc9?auto=format&fit=crop&w=300&q=80",
    },
]

EXPLORE_CATEGORIES = [
    {"name": "Hemat", "slug": "hemat", "desc": "Menu ≤ Rp 15.000", "icon": "tag"},
    {"name": "Terlaris", "slug": "terlaris", "desc": "Favorit mahasiswa", "icon": "fire"},
    {"name": "Nasi", "slug": "rice", "desc": "Nasi & lauk kenyang", "icon": "bowl"},
    {"name": "Ayam", "slug": "chicken", "desc": "Geprek, penyet, bakar", "icon": "drumstick"},
    {"name": "Mie & Bakso", "slug": "mie-bakso", "desc": "Berkuah & goreng", "icon": "noodle"},
    {"name": "Minuman", "slug": "minuman", "desc": "Jus & minuman dingin", "icon": "drink"},
    {"name": "Kopi & Teh", "slug": "kopi-teh", "desc": "Teman nugas & ngoding", "icon": "coffee"},
    {"name": "Menu Sehat", "slug": "menu-sehat", "desc": "Rendah minyak & segar", "icon": "leaf"},
    {"name": "Cemilan", "slug": "snack", "desc": "Roti bakar & jajanan", "icon": "snack"},
    {"name": "Pedas", "slug": "pedas", "desc": "Sambal & level pedas", "icon": "flame"},
    {"name": "Western", "slug": "western", "desc": "Toast, keju & salad", "icon": "burger"},
]

KANTIN_TABS = [
    {"name": "Semua", "slug": "semua"},
    {"name": "Hemat", "slug": "hemat"},
    {"name": "Terlaris", "slug": "terlaris"},
    {"name": "Nasi", "slug": "rice"},
    {"name": "Ayam", "slug": "chicken"},
    {"name": "Mie & Bakso", "slug": "mie-bakso"},
    {"name": "Minuman", "slug": "minuman"},
    {"name": "Kopi & Teh", "slug": "kopi-teh"},
    {"name": "Menu Sehat", "slug": "menu-sehat"},
    {"name": "Cemilan", "slug": "snack"},
    {"name": "Pedas", "slug": "pedas"},
    {"name": "Western", "slug": "western"},
    {"name": "Makanan", "slug": "makanan"},
]


def _menu_category_slugs(menu):
    """Compute matching normalized category slugs for a MenuItem."""
    slugs = {"semua"}
    tag = (menu.filter_tag or "").lower()
    cat = (menu.category or "").lower()
    text = f"{menu.name or ''} {menu.description or ''} {cat} {tag} {menu.variants or ''}".lower()

    is_drink = tag in ("minuman", "kopi & teh") or cat in ("minuman", "kopi", "non-kopi")
    if is_drink:
        slugs.add("minuman")
    else:
        slugs.add("makanan")

    if (menu.price or 0) <= 15000:
        slugs.add("hemat")
    if menu.is_popular:
        slugs.add("terlaris")
    if tag == "kopi & teh" or any(k in text for k in ("kopi", "coffee", "latte", "espresso", "teh", "tea", "matcha")):
        slugs.add("kopi-teh")
    if any(k in text for k in ("geprek", "penyet", "sambal", "pedas", "level", "rawit", "rica", "balado")):
        slugs.add("pedas")
    if any(k in text for k in ("toast", "mozzarella", "keju", "salad", "smoothie", "roti bakar", "egg", "lettuce", "western")):
        slugs.add("western")
    if tag == "nasi & lauk" or "nasi" in text or "rice" in text:
        slugs.add("rice")
    if tag == "ayam & bebek" or "ayam" in text or "chicken" in text:
        slugs.add("chicken")
    if tag == "mie & bakso" or any(k in text for k in ("mie", "bakso", "kwetiau")):
        slugs.add("mie-bakso")
    if any(k in text for k in ("sapi", "beef", "bakso")):
        slugs.add("beef")
    if tag == "cemilan" or any(k in text for k in ("roti", "snack", "pangsit", "tahu", "tempe", "salad", "smoothie")):
        slugs.add("snack")
    if menu.is_healthy or "sehat" in cat:
        slugs.add("menu-sehat")

    return slugs


@customer_bp.route("/categories")
def all_categories():
    all_menus = MenuItem.query.all()
    counts = {}
    for m in all_menus:
        for slug in _menu_category_slugs(m):
            counts[slug] = counts.get(slug, 0) + 1

    enriched = [
        {**cat, "count": counts.get(cat["slug"], 0)}
        for cat in EXPLORE_CATEGORIES
    ]
    return render_template("customer/categories.html", categories=enriched)


@customer_bp.route("/locations")
def canteen_locations():
    stalls = Stall.query.all()
    open_count = sum(1 for s in stalls if s.is_currently_open())
    canteens = [
        {
            "name": "Kantin Fasilkom UI",
            "subtitle_id": "Fakultas Ilmu Komputer, Universitas Indonesia",
            "subtitle_en": "Faculty of Computer Science, Universitas Indonesia",
            "stalls_count": len(stalls),
            "open_count": open_count,
            "hours": "07:30 - 17:00 WIB",
            "url": "/kantin",
            "active": True,
        }
    ]
    return render_template("customer/locations.html", canteens=canteens)


def _build_stall_cards(all_stalls, selected_category="semua", search_query=""):
    cat_slug = (selected_category or "semua").strip().lower()
    ql = (search_query or "").strip().lower()
    cards = []

    for stall in all_stalls:
        menus = sorted(
            stall.menus,
            key=lambda m: (not m.is_orderable(), not m.is_popular, m.id),
        )
        stall_cats = set()
        menu_entries = []
        for m in menus:
            m_slugs = _menu_category_slugs(m)
            stall_cats.update(m_slugs)
            if cat_slug != "semua" and cat_slug not in m_slugs:
                continue
            if ql and (
                ql not in m.name.lower()
                and ql not in (m.description or "").lower()
                and ql not in stall.name.lower()
                and ql not in (stall.category or "").lower()
            ):
                continue
            menu_entries.append({"menu": m, "cats": sorted(m_slugs)})

        if not menu_entries:
            if not ql and cat_slug == "semua":
                menu_entries = [{"menu": m, "cats": sorted(_menu_category_slugs(m))} for m in menus]
            else:
                continue

        cards.append(
            {
                "stall": stall,
                "menus": menu_entries,
                "all_menus": [{"menu": m, "cats": sorted(_menu_category_slugs(m))} for m in menus],
                "categories": sorted(stall_cats),
            }
        )
    return cards


@customer_bp.route("/welcome")
@customer_bp.route("/")
def welcome():
    all_stalls = Stall.query.order_by(Stall.stall_code.asc(), Stall.id.asc()).all()
    stall_cards = _build_stall_cards(all_stalls, selected_category="semua", search_query="")
    fulfillment = session.get("fulfillment_method", "pickup")
    user = get_current_user()
    active_location = (
        user.default_location
        if (user and user.default_location)
        else "Gedung Baru Fasilkom UI"
    )
    return render_template(
        "customer/index.html",
        stall_cards=stall_cards,
        round_categories=HOME_ROUND_CATEGORIES,
        fulfillment=fulfillment,
        active_location=active_location,
        promo_codes=PROMO_CODES,
    )


@customer_bp.route("/kantin")
@customer_bp.route("/catalog")
@customer_bp.route("/katalog")
def catalog():
    selected_category = (request.args.get("category") or "semua").strip().lower()
    # Map legacy category names cleanly
    legacy_map = {
        "nasi & lauk": "rice",
        "ayam & bebek": "chicken",
        "mie & bakso": "mie-bakso",
        "kopi & teh": "minuman",
        "cemilan": "snack",
        "healthy": "menu-sehat",
    }
    selected_category = legacy_map.get(selected_category, selected_category)
    valid_slugs = {t["slug"] for t in KANTIN_TABS} | {"beef"}
    if selected_category not in valid_slugs:
        selected_category = "semua"

    search_query = request.args.get("q", "").strip()
    all_stalls = Stall.query.order_by(Stall.stall_code.asc(), Stall.id.asc()).all()
    all_stall_cards = _build_stall_cards(all_stalls, selected_category="semua", search_query=search_query)
    filtered_stall_cards = _build_stall_cards(
        all_stalls, selected_category=selected_category, search_query=search_query
    )

    return render_template(
        "customer/kantin.html",
        tabs=KANTIN_TABS,
        selected_category=selected_category,
        search_query=search_query,
        stall_cards=filtered_stall_cards,
        all_stall_cards=all_stall_cards,
        fulfillment=session.get("fulfillment_method", "pickup"),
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
    user = get_current_user()
    active_group = None
    if user and user.role == "customer":
        active_group = (
            GroupOrder.query.filter_by(
                stall_id=stall.id, host_user_id=user.id, status="open"
            )
            .order_by(GroupOrder.created_at.desc())
            .first()
        )

    return render_template(
        "customer/stall_detail.html",
        stall=stall,
        grouped_menus=grouped_menus,
        rec_filter=rec_filter,
        cart=cart,
        totals=totals,
        reviews=reviews,
        active_group=active_group,
    )


@customer_bp.route("/cart")
@login_required
def cart_page():
    user = get_current_user()
    if user and user.role == "merchant":
        flash("Anda sedang login sebagai Penjual Stan. Gunakan akun Mahasiswa untuk membuka keranjang.", "warning")
        return redirect(url_for("merchant.dashboard" if user.stall else "merchant.setup_store"))
    cart = get_cart()
    active_tab = (request.args.get("tab") or "cart").strip().lower()
    if active_tab not in ("cart", "reorder"):
        active_tab = "cart"
    selected_merchant_id = request.args.get("merchant_id", type=int)

    order_time_type = session.get("order_time_type", "ASAP")
    scheduled_time = session.get("scheduled_time", PREORDER_SLOTS[1])
    stall = Stall.query.get(cart["stall_id"]) if cart.get("stall_id") else None

    # Group cart items per merchant_id
    grouped_map = OrderedDict()
    for item in cart.get("items", []):
        item_stall = stall
        if not item_stall and item.get("menu_id"):
            mi = MenuItem.query.get(item["menu_id"])
            if mi:
                item_stall = mi.stall
        if not item_stall:
            continue
        mid = item_stall.merchant_id
        entry = grouped_map.setdefault(
            mid,
            {
                "merchant_id": mid,
                "stall_id": item_stall.id,
                "stall": item_stall,
                "items": [],
                "total_qty": 0,
                "subtotal": 0,
            },
        )
        qty = int(item.get("quantity", 1))
        price = int(item.get("price", 0))
        entry["items"].append(item)
        entry["total_qty"] += qty
        entry["subtotal"] += price * qty

    merchant_groups = []
    for grp in grouped_map.values():
        names = []
        for it in grp["items"]:
            nm = it.get("name", "")
            if nm and nm not in names:
                names.append(nm)
        grp["item_summary"] = ", ".join(names[:3]) + (
            f" +{len(names) - 3} lainnya" if len(names) > 3 else ""
        )
        merchant_groups.append(grp)

    selected_group = None
    if selected_merchant_id is not None:
        for grp in merchant_groups:
            if (
                grp["merchant_id"] == selected_merchant_id
                or grp["stall_id"] == selected_merchant_id
            ):
                selected_group = grp
                break

    active_stall = selected_group["stall"] if selected_group else stall
    available_services = active_stall.supported_services() if active_stall else []
    allowed_codes = [s["code"] for s in available_services]
    requested_service = (
        request.args.get("service_type")
        or session.get("service_type")
        or ("delivery" if session.get("fulfillment_method") == "delivery" else "takeaway")
    ).strip()
    if allowed_codes:
        service_type = requested_service if requested_service in allowed_codes else allowed_codes[0]
    else:
        service_type = "takeaway"
    fulfillment = "delivery" if service_type == "delivery" else "pickup"
    session["service_type"] = service_type
    session["fulfillment_method"] = fulfillment

    totals = compute_cart_totals(cart, fulfillment)

    user = get_current_user()
    past_orders = []
    if user and user.role == "customer":
        past_orders = (
            Order.query.filter_by(customer_id=user.id)
            .order_by(Order.created_at.desc())
            .limit(15)
            .all()
        )

    return render_template(
        "customer/cart.html",
        cart=cart,
        stall=active_stall,
        totals=totals,
        fulfillment=fulfillment,
        service_type=service_type,
        available_services=available_services,
        order_time_type=order_time_type,
        scheduled_time=scheduled_time,
        preorder_slots=PREORDER_SLOTS,
        promo_codes=PROMO_CODES,
        active_tab=active_tab,
        merchant_groups=merchant_groups,
        selected_group=selected_group,
        past_orders=past_orders,
    )


def _resolve_group_member(group, auto_join_logged_in=True):
    user = get_current_user()
    if user and user.role == "customer":
        member = GroupOrderMember.query.filter_by(
            group_order_id=group.id, user_id=user.id
        ).first()
        if not member and auto_join_logged_in and group.status == "open":
            member = GroupOrderMember(
                group_order_id=group.id,
                user_id=user.id,
                member_name=user.name[:80],
                is_host=(user.id == group.host_user_id),
                is_paid=False,
            )
            db.session.add(member)
            db.session.commit()
        return member

    tokens = session.get("group_member_tokens") or {}
    tok = tokens.get(group.group_code)
    if tok:
        return GroupOrderMember.query.filter_by(
            group_order_id=group.id, session_token=tok
        ).first()
    return None


@customer_bp.route("/stall/<slug>/group-order/create", methods=["POST"])
@customer_required
def create_group_order(slug):
    user = get_current_user()
    stall = Stall.query.filter_by(slug=slug).first_or_404()
    if not stall.is_currently_open():
        flash(f"Maaf, {stall.name} sedang tutup ({stall.open_status_reason()}).", "danger")
        return redirect(url_for("customer.stall_detail", slug=stall.slug))

    group_code = f"GRP-{secrets.token_hex(3).upper()}"
    while GroupOrder.query.filter_by(group_code=group_code).first():
        group_code = f"GRP-{secrets.token_hex(3).upper()}"

    group = GroupOrder(
        group_code=group_code,
        stall_id=stall.id,
        host_user_id=user.id,
        status="open",
    )
    db.session.add(group)
    db.session.flush()

    host_member = GroupOrderMember(
        group_order_id=group.id,
        user_id=user.id,
        member_name=user.name[:80],
        is_host=True,
        is_paid=False,
    )
    db.session.add(host_member)
    db.session.commit()

    flash(
        f"Group Order {group.group_code} untuk {stall.name} dibuat! Bagikan link ke teman Anda.",
        "success",
    )
    return redirect(url_for("customer.group_order_page", group_code=group.group_code))


@customer_bp.route("/group/<group_code>")
def group_order_page(group_code):
    code = group_code.strip().upper()
    group = GroupOrder.query.filter_by(group_code=code).first()
    if not group:
        flash(f"Sesi Group Order '{code}' tidak ditemukan.", "danger")
        return redirect(url_for("customer.catalog"))

    stall = group.stall
    user = get_current_user()
    if user and user.role == "merchant":
        flash("Silakan gunakan akun pelanggan untuk ikut Group Order.", "warning")
        return redirect(url_for("merchant.dashboard"))

    current_member = _resolve_group_member(group, auto_join_logged_in=True)
    menus = (
        MenuItem.query.filter_by(stall_id=stall.id)
        .order_by(MenuItem.is_popular.desc(), MenuItem.category.asc(), MenuItem.id.asc())
        .all()
    )
    grouped_menus = OrderedDict()
    for menu in menus:
        grouped_menus.setdefault(menu.category, []).append(menu)

    share_url = url_for("customer.group_order_page", group_code=group.group_code, _external=True)

    return render_template(
        "customer/group_order.html",
        group=group,
        stall=stall,
        grouped_menus=grouped_menus,
        current_member=current_member,
        share_url=share_url,
    )


@customer_bp.route("/group/<group_code>/join", methods=["POST"])
def join_group_guest(group_code):
    code = group_code.strip().upper()
    group = GroupOrder.query.filter_by(group_code=code).first_or_404()
    if group.status != "open":
        flash("Sesi Group Order ini sudah ditutup atau dikirim ke merchant.", "warning")
        return redirect(url_for("customer.group_basket", group_code=group.group_code))

    user = get_current_user()
    if user and user.role == "customer":
        _resolve_group_member(group, auto_join_logged_in=True)
        return redirect(url_for("customer.group_order_page", group_code=group.group_code))

    member_name = (request.form.get("member_name") or "").strip()[:80]
    if not member_name:
        flash("Masukkan nama Anda terlebih dahulu untuk bergabung.", "danger")
        return redirect(url_for("customer.group_order_page", group_code=group.group_code))

    tokens = dict(session.get("group_member_tokens") or {})
    tok = tokens.get(group.group_code)
    existing = (
        GroupOrderMember.query.filter_by(
            group_order_id=group.id, session_token=tok
        ).first()
        if tok
        else None
    )
    if existing:
        existing.member_name = member_name
    else:
        tok = secrets.token_hex(16)
        tokens[group.group_code] = tok
        session["group_member_tokens"] = tokens
        session.modified = True
        member = GroupOrderMember(
            group_order_id=group.id,
            session_token=tok,
            member_name=member_name,
            is_host=False,
            is_paid=False,
        )
        db.session.add(member)
    db.session.commit()
    flash(f"Berhasil bergabung ke Group Order sebagai {member_name}.", "success")
    return redirect(url_for("customer.group_order_page", group_code=group.group_code))


@customer_bp.route("/group/<group_code>/basket/add", methods=["POST"])
def group_add_item(group_code):
    code = group_code.strip().upper()
    group = GroupOrder.query.filter_by(group_code=code).first_or_404()
    wants_json = request.is_json or request.headers.get("X-Requested-With") == "XMLHttpRequest"

    def _err(msg, status=400):
        if wants_json:
            return jsonify({"error": msg}), status
        flash(msg, "danger")
        return redirect(url_for("customer.group_order_page", group_code=group.group_code))

    if group.status != "open":
        return _err("Group Order ini sudah dikirim ke merchant dan tidak bisa diubah.")

    if not group.stall.is_currently_open():
        return _err(f"{group.stall.name}: {group.stall.open_status_reason()}.")

    member = _resolve_group_member(group, auto_join_logged_in=True)
    if not member:
        return _err("Masukkan nama Anda dulu untuk bergabung ke Group Order ini.")

    if member.is_paid:
        return _err("Pesanan Anda sudah dibayar (Paid) dan terkunci. Menunggu anggota lain & submit Host.")

    data = request.get_json(silent=True) if request.is_json else request.form
    menu_id = data.get("menu_id")
    try:
        quantity = int(data.get("quantity", 1) or 1)
    except (TypeError, ValueError):
        return _err("Jumlah pesanan harus berupa angka valid.")
    if quantity < 1:
        quantity = 1

    variant = (data.get("variant") or "").strip()[:100]
    note = (data.get("note") or "").strip()[:255]

    menu_item = MenuItem.query.filter_by(id=menu_id, stall_id=group.stall_id).first()
    if not menu_item or not menu_item.is_orderable():
        return _err("Menu tidak tersedia di gerai ini.")

    current_group_qty = sum(
        it.quantity for it in group.items if it.menu_item_id == menu_item.id
    )
    if current_group_qty + quantity > menu_item.stock:
        return _err(
            f"Stok {menu_item.name} hanya tersisa {menu_item.stock} porsi (sudah ada {current_group_qty} di basket grup)."
        )

    existing_item = GroupOrderItem.query.filter_by(
        group_order_id=group.id,
        member_id=member.id,
        menu_item_id=menu_item.id,
        variant=variant,
        note=note,
    ).first()

    if existing_item:
        existing_item.quantity += quantity
        existing_item.subtotal = existing_item.unit_price * existing_item.quantity
    else:
        db.session.add(
            GroupOrderItem(
                group_order_id=group.id,
                member_id=member.id,
                menu_item_id=menu_item.id,
                menu_name=menu_item.name,
                unit_price=menu_item.price,
                quantity=quantity,
                variant=variant,
                note=note,
                image_url=menu_item.image_url,
                subtotal=menu_item.price * quantity,
            )
        )
    db.session.commit()
    db.session.refresh(group)
    db.session.refresh(member)

    if wants_json:
        return jsonify(
            {
                "ok": True,
                "message": f"{menu_item.name} ditambahkan ke basket atas nama {member.member_name}.",
                "total_qty": group.total_qty,
                "grand_subtotal": group.grand_subtotal,
                "grand_subtotal_formatted": format_rupiah(group.grand_subtotal),
                "member_subtotal": member.subtotal,
                "member_item_count": member.item_count,
            }
        )
    flash(f"{menu_item.name} ditambahkan ke basket ({member.member_name}).", "success")
    return redirect(url_for("customer.group_order_page", group_code=group.group_code))


@customer_bp.route("/group/<group_code>/basket/item/<int:item_id>/update", methods=["POST"])
def group_update_item(group_code, item_id):
    code = group_code.strip().upper()
    group = GroupOrder.query.filter_by(group_code=code).first_or_404()
    member = _resolve_group_member(group, auto_join_logged_in=False)

    if group.status != "open":
        flash("Group Order sudah disubmit dan tidak dapat diubah.", "warning")
        return redirect(url_for("customer.group_basket", group_code=group.group_code))

    if not member or member.is_paid:
        flash("Item yang sudah dibayar tidak dapat diubah.", "warning")
        return redirect(url_for("customer.group_basket", group_code=group.group_code))

    item = GroupOrderItem.query.filter_by(
        id=item_id, group_order_id=group.id, member_id=member.id
    ).first_or_404()

    try:
        new_qty = int(request.form.get("quantity", 0))
    except (TypeError, ValueError):
        new_qty = item.quantity

    if new_qty <= 0:
        db.session.delete(item)
        db.session.commit()
        flash(f"{item.menu_name} dihapus dari pesanan Anda.", "info")
        return redirect(url_for("customer.group_basket", group_code=group.group_code))

    if item.menu_item_id:
        menu_item = MenuItem.query.get(item.menu_item_id)
        if menu_item:
            other_qty = sum(
                it.quantity
                for it in group.items
                if it.menu_item_id == menu_item.id and it.id != item.id
            )
            if other_qty + new_qty > menu_item.stock:
                flash(f"Stok {menu_item.name} maksimal {menu_item.stock} porsi.", "danger")
                return redirect(url_for("customer.group_basket", group_code=group.group_code))

    item.quantity = new_qty
    item.subtotal = item.unit_price * new_qty
    db.session.commit()
    return redirect(url_for("customer.group_basket", group_code=group.group_code))


@customer_bp.route("/group/<group_code>/basket")
def group_basket(group_code):
    code = group_code.strip().upper()
    group = GroupOrder.query.filter_by(group_code=code).first()
    if not group:
        flash(f"Sesi Group Order '{code}' tidak ditemukan.", "danger")
        return redirect(url_for("customer.catalog"))

    user = get_current_user()
    if user and user.role == "merchant":
        flash("Silakan gunakan akun pelanggan untuk melihat Group Order.", "warning")
        return redirect(url_for("merchant.dashboard"))

    current_member = _resolve_group_member(group, auto_join_logged_in=True)
    is_host = bool(
        user
        and user.role == "customer"
        and user.id == group.host_user_id
        and current_member
        and current_member.is_host
    )
    share_url = url_for("customer.group_order_page", group_code=group.group_code, _external=True)

    # Display Host first, then members who have items (and current member if joined)
    basket_members = []
    seen_ids = set()
    for m in group.members:
        if m.is_host or len(m.items) > 0 or (current_member and m.id == current_member.id):
            basket_members.append(m)
            seen_ids.add(m.id)

    unpaid_names = [m.member_name for m in group.unpaid_members]
    host_m = group.host_member

    return render_template(
        "customer/group_basket.html",
        group=group,
        stall=group.stall,
        current_member=current_member,
        is_host=is_host,
        host_member=host_m,
        basket_members=basket_members,
        unpaid_names=unpaid_names,
        can_submit=group.can_submit(),
        available_services=group.stall.supported_services(),
        share_url=share_url,
        user=user,
    )


@customer_bp.route("/group/<group_code>/pay", methods=["POST"])
def group_pay_my_order(group_code):
    code = group_code.strip().upper()
    group = GroupOrder.query.filter_by(group_code=code).first_or_404()

    if group.status != "open":
        flash("Group Order ini sudah dikirim ke merchant.", "warning")
        return redirect(url_for("customer.group_basket", group_code=group.group_code))

    member = _resolve_group_member(group, auto_join_logged_in=False)
    if not member:
        flash("Anda belum terdaftar di Group Order ini.", "danger")
        return redirect(url_for("customer.group_order_page", group_code=group.group_code))

    if member.is_paid:
        flash("Pesanan Anda sudah berstatus Sudah Bayar (Paid).", "info")
        return redirect(url_for("customer.group_basket", group_code=group.group_code))

    my_subtotal = member.subtotal
    if my_subtotal <= 0:
        flash("Tambahkan minimal 1 menu sebelum membayar pesanan Anda.", "warning")
        return redirect(url_for("customer.group_order_page", group_code=group.group_code))

    payment_method = (request.form.get("payment_method") or "QRIS").strip()
    payment_channel = (request.form.get("payment_channel") or "KANTIN FASILKOM UI").strip()
    if payment_method == "E-Wallet":
        if payment_channel not in ("GoPay", "OVO", "DANA", "ShopeePay"):
            payment_channel = "GoPay"
    else:
        payment_method = "QRIS"
        payment_channel = "KANTIN FASILKOM UI"

    member.is_paid = True
    member.payment_method = payment_method
    member.payment_channel = payment_channel
    member.paid_amount = my_subtotal
    member.paid_at = wib_now()
    db.session.commit()

    flash(
        f"Pembayaran {format_rupiah(my_subtotal)} ({payment_method}) berhasil! Status Anda kini Sudah Bayar (Paid).",
        "success",
    )
    return redirect(url_for("customer.group_basket", group_code=group.group_code))


@customer_bp.route("/group/<group_code>/submit", methods=["POST"])
@customer_required
def group_submit_order(group_code):
    user = get_current_user()
    code = group_code.strip().upper()
    group = GroupOrder.query.filter_by(group_code=code).first_or_404()

    if user.id != group.host_user_id:
        flash("Hanya Host yang dapat mengirim Group Order ke merchant.", "danger")
        return redirect(url_for("customer.group_basket", group_code=group.group_code))

    if group.status == "submitted" and group.order:
        return redirect(url_for("customer.order_tracking", order_code=group.order.order_code))

    if group.status != "open":
        flash("Sesi Group Order ini tidak aktif.", "danger")
        return redirect(url_for("customer.catalog"))

    stall = group.stall
    if not stall or not stall.is_currently_open():
        reason = stall.open_status_reason() if stall else "Tutup"
        flash(f"Maaf, {stall.name if stall else 'Gerai'} sedang tutup ({reason}).", "danger")
        return redirect(url_for("customer.group_basket", group_code=group.group_code))

    if not group.can_submit():
        unpaid_names = [m.member_name for m in group.unpaid_members]
        flash(
            f"Pesanan belum bisa dikirim. Pastikan Host dan semua anggota di basket sudah Paid (belum bayar: {', '.join(unpaid_names) or 'Host'}).",
            "danger",
        )
        return redirect(url_for("customer.group_basket", group_code=group.group_code))

    allowed_services = stall.supported_service_codes()
    if not allowed_services:
        flash("Gerai ini belum mengaktifkan metode layanan apapun.", "danger")
        return redirect(url_for("customer.group_basket", group_code=group.group_code))

    raw_service = (request.form.get("service_type") or "").strip()
    if not raw_service:
        legacy_fulfillment = (request.form.get("fulfillment_method") or "pickup").strip()
        raw_service = "delivery" if legacy_fulfillment == "delivery" else (
            "takeaway" if "takeaway" in allowed_services else allowed_services[0]
        )

    if raw_service not in allowed_services:
        flash(f"Layanan '{raw_service}' tidak diaktifkan oleh {stall.name}.", "danger")
        return redirect(url_for("customer.group_basket", group_code=group.group_code))

    service_type = raw_service
    fulfillment = "delivery" if service_type == "delivery" else "pickup"

    delivery_floor = (request.form.get("delivery_floor") or "").strip()
    delivery_room = (request.form.get("delivery_room") or "").strip()
    delivery_note = (request.form.get("delivery_note") or "").strip()[:255]
    customer_whatsapp = (
        (request.form.get("customer_whatsapp") or "").strip()
        or (user.whatsapp or "").strip()
        or "081200000000"
    )

    if service_type == "delivery":
        if not delivery_floor or not delivery_room:
            flash("Isi Lantai dan Ruang untuk pengantaran ke Gedung Baru Fasilkom UI.", "danger")
            return redirect(url_for("customer.group_basket", group_code=group.group_code))
        delivery_location = f"Gedung Baru Fasilkom UI - {delivery_floor}, {delivery_room}"
        delivery_fee = DELIVERY_FEE
    elif service_type == "dine_in":
        delivery_floor = None
        delivery_room = None
        delivery_location = f"Dine-in di {stall.name}"
        delivery_fee = 0
    else:
        delivery_floor = None
        delivery_room = None
        delivery_location = f"Takeaway di {stall.name}"
        delivery_fee = 0

    # Validate aggregated stock per menu item
    menu_qty_map = {}
    for it in group.items:
        if not it.menu_item_id:
            flash(f"Menu '{it.menu_name}' sudah tidak tersedia.", "danger")
            return redirect(url_for("customer.group_basket", group_code=group.group_code))
        menu_qty_map[it.menu_item_id] = menu_qty_map.get(it.menu_item_id, 0) + it.quantity

    verified_menus = {}
    for mid, total_needed in menu_qty_map.items():
        menu_item = MenuItem.query.get(mid)
        if not menu_item or not menu_item.is_available:
            flash("Salah satu menu di basket sedang tidak tersedia.", "danger")
            return redirect(url_for("customer.group_basket", group_code=group.group_code))
        if menu_item.stock < total_needed:
            flash(
                f"Stok '{menu_item.name}' tersisa {menu_item.stock}, dibutuhkan {total_needed}.",
                "danger",
            )
            return redirect(url_for("customer.group_basket", group_code=group.group_code))
        verified_menus[mid] = menu_item

    active_members = group.active_members
    summary_list = [
        {
            "member_name": m.member_name,
            "is_host": m.is_host,
            "items_subtotal": m.subtotal,
            "delivery_share": 0,
            "member_total": m.subtotal,
            "payment_method": m.payment_method or "QRIS",
            "payment_channel": m.payment_channel or "KANTIN FASILKOM UI",
            "status": "Sudah Bayar (Paid)",
        }
        for m in active_members
    ]

    date_part = wib_now().strftime("%Y%m%d")
    rand_part = uuid.uuid4().hex[:5].upper()
    order_code = f"CNC-{date_part}-{rand_part}"
    queue_code = generate_queue_code(stall)
    pickup_token = f"PKP-{secrets.token_hex(6).upper()}"
    grand_subtotal = group.grand_subtotal

    order = Order(
        order_code=order_code,
        queue_code=queue_code,
        pickup_token=pickup_token,
        customer_id=user.id,
        stall_id=stall.id,
        fulfillment_method=fulfillment,
        service_type=service_type,
        delivery_location=delivery_location,
        delivery_floor=delivery_floor,
        delivery_room=delivery_room,
        delivery_note=delivery_note,
        customer_whatsapp=customer_whatsapp,
        order_time_type="ASAP",
        scheduled_time=None,
        is_group_order=True,
        group_summary=json.dumps(summary_list),
        payment_method="Group Split Payment",
        payment_channel=f"{len(active_members)} Anggota Paid ({group.group_code})",
        payment_account=group.group_code,
        payment_status="Menunggu Verifikasi",
        payment_proof_status="pending_verification",
        subtotal=grand_subtotal,
        delivery_fee=delivery_fee,
        service_fee=0,
        promo_code=None,
        discount_amount=0,
        total_amount=grand_subtotal + delivery_fee,
        order_status=ORDER_STATUSES[0],
    )
    db.session.add(order)
    db.session.flush()

    for mid, total_needed in menu_qty_map.items():
        menu_item = verified_menus[mid]
        menu_item.stock -= total_needed
        if menu_item.stock <= 0:
            menu_item.stock = 0
            menu_item.is_available = False

    for it in group.items:
        db.session.add(
            OrderItem(
                order_id=order.id,
                menu_item_id=it.menu_item_id,
                menu_name=it.menu_name,
                member_name=it.member.member_name if it.member else None,
                unit_price=it.unit_price,
                quantity=it.quantity,
                variant=it.variant or "",
                note=it.note or "",
                subtotal=it.subtotal,
            )
        )

    group.status = "submitted"
    group.order_id = order.id
    group.submitted_at = wib_now()
    db.session.commit()

    flash(
        f"Group Order {group.group_code} berhasil dikirim ke {stall.name}! Kode antrean: {queue_code}",
        "success",
    )
    return redirect(url_for("customer.order_tracking", order_code=order.order_code))


@customer_bp.route("/group/<group_code>/poll")
def group_poll_state(group_code):
    code = group_code.strip().upper()
    group = GroupOrder.query.filter_by(group_code=code).first()
    if not group:
        return jsonify({"error": "Not found"}), 404
    active_members = group.active_members
    return jsonify(
        {
            "status": group.status,
            "total_qty": group.total_qty,
            "grand_subtotal": group.grand_subtotal,
            "member_count": len(group.members),
            "active_member_count": len(active_members),
            "paid_count": sum(1 for m in active_members if m.is_paid),
            "can_submit": group.can_submit(),
            "order_code": group.order.order_code if group.order else None,
        }
    )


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

    if not stall.is_currently_open():
        flash(f"Maaf, {stall.name} sedang tutup ({stall.open_status_reason()}).", "danger")
        return redirect(url_for("customer.stall_detail", slug=stall.slug))

    available_services = stall.supported_services()
    allowed_codes = [s["code"] for s in available_services]
    if not allowed_codes:
        flash(f"Maaf, {stall.name} belum mengaktifkan opsi layanan pemesanan.", "danger")
        return redirect(url_for("customer.stall_detail", slug=stall.slug))

    requested_service = (
        request.form.get("service_type")
        or request.args.get("service_type")
        or session.get("service_type")
        or ("delivery" if session.get("fulfillment_method") == "delivery" else "takeaway")
    ).strip()

    if request.method == "POST" and requested_service not in allowed_codes:
        flash(f"Opsi layanan yang dipilih tidak tersedia di {stall.name}.", "danger")
        return redirect(url_for("customer.checkout"))

    service_type = requested_service if requested_service in allowed_codes else allowed_codes[0]
    fulfillment = "delivery" if service_type == "delivery" else "pickup"
    session["service_type"] = service_type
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

    def _render_checkout():
        return render_template(
            "customer/checkout.html",
            cart=cart,
            stall=stall,
            totals=totals,
            fulfillment=fulfillment,
            service_type=service_type,
            available_services=available_services,
            order_time_type=order_time_type,
            scheduled_time=scheduled_time,
            preorder_slots=PREORDER_SLOTS,
            is_group=is_group,
            user=user,
        )

    if request.method == "POST":
        delivery_floor = request.form.get("delivery_floor", "").strip()
        delivery_room = request.form.get("delivery_room", "").strip()
        delivery_note = request.form.get("delivery_note", "").strip()
        customer_whatsapp = request.form.get("customer_whatsapp", "").strip()

        if order_time_type == "PREORDER" and not scheduled_time:
            flash("Silakan pilih jam pengambilan/pengantaran untuk Pre-Order.", "danger")
            return _render_checkout()

        if service_type == "delivery":
            if not delivery_floor or not delivery_room:
                flash(
                    "Mohon isi Lantai dan Ruang untuk pengantaran ke Gedung Baru Fasilkom UI.",
                    "danger",
                )
                return _render_checkout()
            delivery_location = (
                f"Gedung Baru Fasilkom UI - {delivery_floor}, {delivery_room}"
            )
        elif service_type == "dine_in":
            delivery_floor = None
            delivery_room = None
            delivery_location = f"Dine-in di {stall.name}"
        else:
            delivery_floor = None
            delivery_room = None
            delivery_location = f"Takeaway di {stall.name}"

        if not customer_whatsapp:
            flash("Nomor WhatsApp wajib diisi untuk koordinasi pesanan.", "danger")
            return _render_checkout()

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
                return _render_checkout()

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
            service_type=service_type,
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
            payment_status="Menunggu Verifikasi",
            payment_proof_status="pending_verification",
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

    return _render_checkout()


@customer_bp.route("/orders")
@customer_required
def order_history():
    user = get_current_user()
    active_tab = (request.args.get("tab") or "active").strip().lower()
    if active_tab not in ("active", "history"):
        active_tab = "active"

    all_orders = (
        Order.query.filter_by(customer_id=user.id)
        .order_by(Order.created_at.desc())
        .all()
    )
    active_statuses = set(ORDER_STATUSES[:3])
    active_orders = [o for o in all_orders if o.order_status in active_statuses]
    completed_orders = [o for o in all_orders if o.order_status not in active_statuses]
    orders = active_orders if active_tab == "active" else completed_orders

    return render_template(
        "customer/order_history.html",
        orders=orders,
        active_tab=active_tab,
        active_count=len(active_orders),
        completed_count=len(completed_orders),
    )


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
    if not stall or not stall.is_currently_open():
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
        full_name = (request.form.get("full_name") or request.form.get("name") or "").strip()
        phone = (request.form.get("phone") or request.form.get("whatsapp") or "").strip()
        default_location = request.form.get("default_location", "").strip()

        if not full_name:
            flash("Nama lengkap tidak boleh kosong.", "danger")
        else:
            user.full_name = full_name[:120]
            user.phone = phone[:30] if phone else None
            if default_location:
                user.default_location = default_location[:140]
            db.session.commit()
            session["user_name"] = user.full_name
            flash("Profil berhasil diperbarui.", "success")
        return redirect(url_for("customer.profile"))

    return render_template(
        "customer/profile.html",
        user=user,
        mascot_avatars=FOOD_MASCOT_AVATARS,
        active_mascot=user.get_avatar_slug(),
    )


@customer_bp.route("/profile/avatar", methods=["POST"])
@customer_required
def update_avatar():
    user = get_current_user()
    mascot = (request.form.get("avatar_mascot") or "").strip().lower()
    if mascot not in VALID_MASCOT_SLUGS:
        flash("Pilihan maskot avatar tidak valid.", "danger")
        return redirect(url_for("customer.profile"))
    user.avatar_mascot = mascot
    db.session.commit()
    flash("Avatar maskot berhasil diperbarui!", "success")
    return redirect(url_for("customer.profile"))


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
