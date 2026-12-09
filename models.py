from datetime import datetime, timezone, timedelta
import hashlib
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

FOOD_MASCOT_AVATARS = [
    {"slug": "geprek", "name": "Si Geprek", "url": "/static/images/avatars/geprek.svg"},
    {"slug": "bakso", "name": "Si Bakso", "url": "/static/images/avatars/bakso.svg"},
    {"slug": "kopi", "name": "Si Kopi", "url": "/static/images/avatars/kopi.svg"},
    {"slug": "onigiri", "name": "Si Nasi", "url": "/static/images/avatars/onigiri.svg"},
    {"slug": "roti", "name": "Si Roti", "url": "/static/images/avatars/roti.svg"},
    {"slug": "jus", "name": "Si Jus", "url": "/static/images/avatars/jus.svg"},
    {"slug": "mie", "name": "Si Mie", "url": "/static/images/avatars/mie.svg"},
    {"slug": "esteh", "name": "Si Es Teh", "url": "/static/images/avatars/esteh.svg"},
]
VALID_MASCOT_SLUGS = {m["slug"] for m in FOOD_MASCOT_AVATARS}

WIB = timezone(timedelta(hours=7))

ORDER_STATUSES = [
    "Sudah Masuk",
    "Sedang Disiapkan",
    "Ready Diambil",
    "Selesai",
]

PREORDER_SLOTS = [
    "10:00",
    "11:50",
    "12:30",
    "14:00",
    "15:50",
]

CATEGORY_TAGS = [
    {"name": "Semua", "slug": "semua"},
    {"name": "Nasi & Lauk", "slug": "Nasi & Lauk"},
    {"name": "Mie & Bakso", "slug": "Mie & Bakso"},
    {"name": "Ayam & Bebek", "slug": "Ayam & Bebek"},
    {"name": "Minuman", "slug": "Minuman"},
    {"name": "Kopi & Teh", "slug": "Kopi & Teh"},
    {"name": "Cemilan", "slug": "Cemilan"},
]


def wib_now():
    return datetime.now(WIB).replace(tzinfo=None)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(256), nullable=False)
    has_local_password = db.Column(db.Boolean, nullable=False, default=True)
    phone = db.Column(db.String(30), nullable=True)
    npm = db.Column(db.String(30), nullable=True, index=True)
    fakultas_org = db.Column(db.String(100), nullable=True)
    role = db.Column(db.String(20), nullable=False, default="customer")
    default_location = db.Column(
        db.String(140),
        nullable=False,
        default="Gedung Baru Fasilkom UI",
    )
    avatar_mascot = db.Column(db.String(40), nullable=True)
    created_at = db.Column(db.DateTime, default=wib_now)

    stall = db.relationship("Stall", backref="merchant", uselist=False, lazy=True)
    orders = db.relationship(
        "Order", backref="customer", lazy=True, order_by="Order.created_at.desc()"
    )

    @property
    def name(self) -> str:
        return self.full_name

    @name.setter
    def name(self, value: str) -> None:
        self.full_name = value

    @property
    def whatsapp(self):
        return self.phone

    @whatsapp.setter
    def whatsapp(self, value) -> None:
        self.phone = value

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    def get_avatar_slug(self) -> str:
        if self.avatar_mascot in VALID_MASCOT_SLUGS:
            return self.avatar_mascot
        seed_str = f"{self.id or 0}:{(self.email or self.name or '').lower()}"
        digest = int(hashlib.md5(seed_str.encode("utf-8")).hexdigest(), 16)
        return FOOD_MASCOT_AVATARS[digest % len(FOOD_MASCOT_AVATARS)]["slug"]

    def get_avatar_url(self) -> str:
        return f"/static/images/avatars/{self.get_avatar_slug()}.svg"


class Stall(db.Model):
    __tablename__ = "stalls"

    id = db.Column(db.Integer, primary_key=True)
    merchant_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False
    )
    stall_code = db.Column(db.String(5), nullable=False, default="A")
    name = db.Column(db.String(120), nullable=False)
    slug = db.Column(db.String(120), unique=True, nullable=False, index=True)
    category = db.Column(db.String(80), nullable=False)
    description = db.Column(db.Text, nullable=False)
    banner_url = db.Column(db.String(500), nullable=False)
    rating = db.Column(db.Float, default=4.8)
    review_count = db.Column(db.Integer, default=120)
    delivery_time = db.Column(db.String(40), default="10-15 mnt")
    distance = db.Column(db.String(30), default="50 m")
    open_hours = db.Column(db.String(50), default="07:30 - 17:00")
    badge = db.Column(db.String(40), nullable=True)
    is_open = db.Column(db.Boolean, default=True)
    is_open_manual = db.Column(db.Boolean, nullable=False, default=True)
    open_time = db.Column(db.String(10), nullable=False, default="07:30")
    close_time = db.Column(db.String(10), nullable=False, default="17:00")
    accept_dine_in = db.Column(db.Boolean, nullable=False, default=True)
    accept_takeaway = db.Column(db.Boolean, nullable=False, default=True)
    accept_delivery = db.Column(db.Boolean, nullable=False, default=False)

    menus = db.relationship(
        "MenuItem", backref="stall", lazy=True, cascade="all, delete-orphan"
    )
    orders = db.relationship(
        "Order", backref="stall", lazy=True, order_by="Order.created_at.desc()"
    )
    reviews = db.relationship(
        "Review", backref="stall", lazy=True, order_by="Review.created_at.desc()"
    )

    @staticmethod
    def _parse_hhmm(value: str, fallback: tuple):
        try:
            parts = (value or "").strip().split(":")
            if len(parts) >= 2:
                h = int(parts[0])
                m = int(parts[1])
                if 0 <= h <= 23 and 0 <= m <= 59:
                    return (h, m)
        except (TypeError, ValueError):
            pass
        return fallback

    def is_currently_open(self, now=None) -> bool:
        if not self.is_open_manual:
            return False
        current = now or wib_now()
        now_hm = (current.hour, current.minute)
        open_hm = self._parse_hhmm(self.open_time, (7, 30))
        close_hm = self._parse_hhmm(self.close_time, (17, 0))
        if open_hm <= close_hm:
            return open_hm <= now_hm <= close_hm
        return now_hm >= open_hm or now_hm <= close_hm

    def open_status_reason(self, now=None) -> str:
        if not self.is_open_manual:
            return "Tutup Sementara (Manual)"
        if self.is_currently_open(now):
            return f"Buka ({self.open_time} - {self.close_time} WIB)"
        return f"Tutup (Jam Operasional {self.open_time} - {self.close_time} WIB)"

    def supported_services(self):
        services = []
        if self.accept_dine_in:
            services.append({"code": "dine_in", "label": "Dine-in", "fee": 0})
        if self.accept_takeaway:
            services.append({"code": "takeaway", "label": "Takeaway", "fee": 0})
        if self.accept_delivery:
            services.append({"code": "delivery", "label": "Delivery Kampus", "fee": 2000})
        return services

    def supported_service_codes(self):
        return [s["code"] for s in self.supported_services()]


class MenuItem(db.Model):
    __tablename__ = "menu_items"

    id = db.Column(db.Integer, primary_key=True)
    stall_id = db.Column(db.Integer, db.ForeignKey("stalls.id"), nullable=False)
    name = db.Column(db.String(120), nullable=False)
    category = db.Column(db.String(60), nullable=False, default="Makanan Utama")
    filter_tag = db.Column(db.String(40), nullable=False, default="Nasi")
    price = db.Column(db.Integer, nullable=False)
    description = db.Column(db.Text, nullable=False)
    stock = db.Column(db.Integer, nullable=False, default=20)
    image_url = db.Column(db.String(500), nullable=False)
    variants = db.Column(db.String(300), nullable=True)
    is_available = db.Column(db.Boolean, default=True)
    is_popular = db.Column(db.Boolean, default=False)
    is_healthy = db.Column(db.Boolean, default=False)

    def variant_list(self):
        if not self.variants:
            return []
        return [v.strip() for v in self.variants.split(",") if v.strip()]

    def is_orderable(self):
        return bool(self.is_available and self.stock > 0)


class Order(db.Model):
    __tablename__ = "orders"

    id = db.Column(db.Integer, primary_key=True)
    order_code = db.Column(db.String(30), unique=True, nullable=False, index=True)
    queue_code = db.Column(db.String(20), nullable=False, index=True)
    pickup_token = db.Column(db.String(40), nullable=True, index=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    stall_id = db.Column(db.Integer, db.ForeignKey("stalls.id"), nullable=False)
    fulfillment_method = db.Column(db.String(30), nullable=False, default="pickup")
    service_type = db.Column(db.String(20), nullable=False, default="takeaway")
    delivery_location = db.Column(db.String(180), nullable=False)
    delivery_floor = db.Column(db.String(40), nullable=True)
    delivery_room = db.Column(db.String(80), nullable=True)
    delivery_note = db.Column(db.String(255), nullable=True)
    customer_whatsapp = db.Column(db.String(30), nullable=False)
    order_time_type = db.Column(db.String(20), nullable=False, default="ASAP")
    scheduled_time = db.Column(db.String(20), nullable=True)
    is_group_order = db.Column(db.Boolean, nullable=False, default=False)
    group_summary = db.Column(db.Text, nullable=True)
    payment_method = db.Column(db.String(40), nullable=False)
    payment_channel = db.Column(db.String(60), nullable=True)
    payment_account = db.Column(db.String(60), nullable=True)
    payment_status = db.Column(db.String(40), nullable=False, default="Menunggu Verifikasi")
    payment_proof_status = db.Column(
        db.String(30), nullable=False, default="pending_verification"
    )
    subtotal = db.Column(db.Integer, nullable=False)
    delivery_fee = db.Column(db.Integer, nullable=False, default=0)
    service_fee = db.Column(db.Integer, nullable=False, default=0)
    promo_code = db.Column(db.String(30), nullable=True)
    discount_amount = db.Column(db.Integer, nullable=False, default=0)
    total_amount = db.Column(db.Integer, nullable=False)
    order_status = db.Column(db.String(50), nullable=False, default="Sudah Masuk")
    created_at = db.Column(db.DateTime, default=wib_now)
    updated_at = db.Column(db.DateTime, default=wib_now, onupdate=wib_now)

    items = db.relationship(
        "OrderItem", backref="order", lazy=True, cascade="all, delete-orphan"
    )
    review = db.relationship(
        "Review", backref="order", uselist=False, lazy=True, cascade="all, delete-orphan"
    )

    @property
    def status(self):
        return self.order_status

    @status.setter
    def status(self, value):
        self.order_status = value


class OrderItem(db.Model):
    __tablename__ = "order_items"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=False)
    menu_item_id = db.Column(
        db.Integer, db.ForeignKey("menu_items.id", ondelete="SET NULL"), nullable=True
    )
    menu_name = db.Column(db.String(120), nullable=False)
    member_name = db.Column(db.String(80), nullable=True)
    unit_price = db.Column(db.Integer, nullable=False)
    quantity = db.Column(db.Integer, nullable=False)
    variant = db.Column(db.String(100), nullable=True)
    note = db.Column(db.String(255), nullable=True)
    subtotal = db.Column(db.Integer, nullable=False)


class Review(db.Model):
    __tablename__ = "reviews"

    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(
        db.Integer, db.ForeignKey("orders.id"), unique=True, nullable=False
    )
    stall_id = db.Column(db.Integer, db.ForeignKey("stalls.id"), nullable=False)
    customer_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    rating = db.Column(db.Integer, nullable=False)
    comment = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, default=wib_now)

    customer = db.relationship("User", lazy=True)


class GroupCart(db.Model):
    __tablename__ = "group_carts"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(20), unique=True, nullable=False, index=True)
    stall_id = db.Column(db.Integer, db.ForeignKey("stalls.id"), nullable=True)
    stall_name = db.Column(db.String(120), nullable=True)
    items_json = db.Column(db.Text, nullable=False, default="[]")
    updated_at = db.Column(db.DateTime, default=wib_now, onupdate=wib_now)


class GroupOrder(db.Model):
    __tablename__ = "group_orders"

    id = db.Column(db.Integer, primary_key=True)
    group_code = db.Column(db.String(20), unique=True, nullable=False, index=True)
    stall_id = db.Column(db.Integer, db.ForeignKey("stalls.id"), nullable=False, index=True)
    host_user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    status = db.Column(db.String(20), nullable=False, default="open")
    order_id = db.Column(db.Integer, db.ForeignKey("orders.id"), nullable=True)
    created_at = db.Column(db.DateTime, default=wib_now)
    submitted_at = db.Column(db.DateTime, nullable=True)

    stall = db.relationship("Stall", lazy=True)
    host = db.relationship("User", foreign_keys=[host_user_id], lazy=True)
    order = db.relationship("Order", foreign_keys=[order_id], lazy=True)
    members = db.relationship(
        "GroupOrderMember",
        backref="group_order",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="GroupOrderMember.id.asc()",
    )
    items = db.relationship(
        "GroupOrderItem",
        backref="group_order",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="GroupOrderItem.id.asc()",
    )

    @property
    def host_member(self):
        return next((m for m in self.members if m.is_host), None)

    @property
    def active_members(self):
        return [m for m in self.members if len(m.items) > 0]

    @property
    def grand_subtotal(self):
        return sum(it.subtotal for it in self.items)

    @property
    def total_qty(self):
        return sum(it.quantity for it in self.items)

    @property
    def unpaid_members(self):
        unpaid = [m for m in self.active_members if not m.is_paid]
        host_m = self.host_member
        if host_m and not host_m.is_paid and host_m not in unpaid:
            unpaid.insert(0, host_m)
        return unpaid

    def can_submit(self):
        if self.status != "open" or not self.items:
            return False
        host_m = self.host_member
        if not host_m or not host_m.is_paid:
            return False
        return all(m.is_paid for m in self.active_members)


class GroupOrderMember(db.Model):
    __tablename__ = "group_order_members"

    id = db.Column(db.Integer, primary_key=True)
    group_order_id = db.Column(
        db.Integer, db.ForeignKey("group_orders.id"), nullable=False, index=True
    )
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    session_token = db.Column(db.String(64), nullable=True, index=True)
    member_name = db.Column(db.String(80), nullable=False)
    is_host = db.Column(db.Boolean, nullable=False, default=False)
    is_paid = db.Column(db.Boolean, nullable=False, default=False)
    payment_method = db.Column(db.String(40), nullable=True)
    payment_channel = db.Column(db.String(60), nullable=True)
    paid_amount = db.Column(db.Integer, nullable=False, default=0)
    paid_at = db.Column(db.DateTime, nullable=True)
    joined_at = db.Column(db.DateTime, default=wib_now)

    user = db.relationship("User", lazy=True)
    items = db.relationship(
        "GroupOrderItem",
        backref="member",
        lazy=True,
        cascade="all, delete-orphan",
        order_by="GroupOrderItem.id.asc()",
    )

    @property
    def subtotal(self):
        return sum(it.subtotal for it in self.items)

    @property
    def item_count(self):
        return sum(it.quantity for it in self.items)


class GroupOrderItem(db.Model):
    __tablename__ = "group_order_items"

    id = db.Column(db.Integer, primary_key=True)
    group_order_id = db.Column(
        db.Integer, db.ForeignKey("group_orders.id"), nullable=False, index=True
    )
    member_id = db.Column(
        db.Integer, db.ForeignKey("group_order_members.id"), nullable=False, index=True
    )
    menu_item_id = db.Column(
        db.Integer, db.ForeignKey("menu_items.id", ondelete="SET NULL"), nullable=True
    )
    menu_name = db.Column(db.String(120), nullable=False)
    unit_price = db.Column(db.Integer, nullable=False)
    quantity = db.Column(db.Integer, nullable=False, default=1)
    variant = db.Column(db.String(100), nullable=True)
    note = db.Column(db.String(255), nullable=True)
    image_url = db.Column(db.String(500), nullable=True)
    subtotal = db.Column(db.Integer, nullable=False)


Merchant = Stall
