from datetime import timedelta
import gzip
import os
import re
import secrets
import socket
from flask import Flask, session, request, abort, jsonify, send_from_directory
from sqlalchemy import text
from models import db
from seed import seed_database
from routes import auth_bp, customer_bp, merchant_bp, api_bp
from utils import (
    format_rupiah,
    get_current_user,
    get_cart,
    compute_cart_totals,
)
from translations import (
    get_lang,
    translate,
    translate_status,
    translate_action,
    translate_category,
    translate_badge,
    get_js_i18n,
)


def create_app():
    app = Flask(__name__)
    basedir = os.path.abspath(os.path.dirname(__file__))

    app.config["SECRET_KEY"] = os.environ.get(
        "FLASK_SECRET_KEY", "canchill-fasilkom-ui-secret-2026"
    )
    app.config["DEBUG"] = True
    app.debug = True
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(
        basedir, "kantin.db"
    )
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024  # 10 MB max upload
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 604800  # 7 days static cache

    @app.route("/sw.js")
    def service_worker():
        resp = send_from_directory(
            os.path.join(basedir, "static"), "sw.js", mimetype="application/javascript"
        )
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    @app.before_request
    def make_session_permanent_and_check_csrf():
        session.permanent = True
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(16)
        if (
            request.method == "POST"
            and not app.config.get("TESTING")
            and request.path != "/mock-sso-ui"
        ):
            token = (
                request.form.get("csrf_token")
                or request.headers.get("X-CSRFToken")
                or request.headers.get("X-CSRF-Token")
                or (request.get_json(silent=True) or {}).get("csrf_token")
            )
            if not token or token != session.get("csrf_token"):
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Sesi keamanan (CSRF) tidak valid. Muat ulang halaman."}), 403
                abort(403)

    @app.after_request
    def optimize_cache_and_gzip(response):
        # Long-lived caching for static assets & compressed WebP images
        no_store_prefixes = (
            "/merchant",
            "/logout",
            "/login",
            "/register",
            "/signup",
            "/profile",
            "/cart",
            "/checkout",
            "/orders",
        )
        if request.path.startswith("/static/"):
            response.headers["Cache-Control"] = "public, max-age=604800, stale-while-revalidate=86400"
        elif any(request.path.startswith(p) for p in no_store_prefixes):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        elif request.method == "GET" and response.status_code == 200 and not request.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "private, max-age=0, must-revalidate")

        # Lightweight Gzip compression for weak/mobile networks
        accept_encoding = request.headers.get("Accept-Encoding", "")
        if (
            "gzip" in accept_encoding.lower()
            and response.status_code == 200
            and not response.direct_passthrough
            and "Content-Encoding" not in response.headers
            and response.content_type
            and any(
                ct in response.content_type
                for ct in ("text/html", "application/json", "text/css", "javascript", "image/svg+xml")
            )
        ):
            data = response.get_data()
            if len(data) >= 500:
                compressed = gzip.compress(data, compresslevel=6)
                response.set_data(compressed)
                response.headers["Content-Encoding"] = "gzip"
                response.headers["Content-Length"] = str(len(compressed))
                response.headers["Vary"] = "Accept-Encoding"
        return response

    @app.errorhandler(413)
    def file_too_large(_e):
        from flask import flash, redirect, request, url_for
        flash("Ukuran file terlalu besar. Maksimal 10 MB per foto.", "danger")
        return redirect(request.referrer or url_for("merchant.dashboard"))

    db.init_app(app)

    app.register_blueprint(auth_bp)
    app.register_blueprint(customer_bp)
    app.register_blueprint(merchant_bp)
    app.register_blueprint(api_bp)

    app.jinja_env.filters["rupiah"] = format_rupiah

    @app.context_processor
    def inject_globals():
        cart = get_cart()
        fulfillment = session.get("fulfillment_method", "pickup")
        totals = compute_cart_totals(cart, fulfillment)
        lang = get_lang()
        return {
            "current_user": get_current_user(),
            "cart_count": totals["total_qty"],
            "cart_subtotal": totals["subtotal"],
            "cart_stall_id": cart.get("stall_id"),
            "cart_stall_name": cart.get("stall_name"),
            "cart_group_mode": bool(cart.get("group_mode")),
            "cart_group_code": cart.get("group_code"),
            "cart_active_member": cart.get("active_member", "Saya"),
            "csrf_token": session.get("csrf_token", ""),
            "current_lang": lang,
            "t": translate,
            "t_status": translate_status,
            "t_action": translate_action,
            "t_category": translate_category,
            "t_badge": translate_badge,
            "js_i18n": get_js_i18n(lang),
            "is_debug": app.debug,
        }

    with app.app_context():
        db.create_all()
        _ensure_schema()
        seed_database()

    return app


def _ensure_schema():
    """Safely add newly introduced columns to existing local SQLite tables."""
    try:
        user_cols = {
            row[1]
            for row in db.session.execute(text("PRAGMA table_info(users)")).fetchall()
        }
        needs_user_rebuild = (
            "full_name" not in user_cols
            or "username" not in user_cols
            or "phone" not in user_cols
            or "name" in user_cols
        )
        if needs_user_rebuild and user_cols:
            db.session.execute(text("PRAGMA foreign_keys = OFF"))
            name_expr = "full_name" if "full_name" in user_cols else "name"
            phone_expr = "phone" if "phone" in user_cols else ("whatsapp" if "whatsapp" in user_cols else "NULL")
            username_expr = "username" if "username" in user_cols else "NULL"
            hlp_expr = "has_local_password" if "has_local_password" in user_cols else "1"
            npm_expr = "npm" if "npm" in user_cols else "NULL"
            org_expr = "fakultas_org" if "fakultas_org" in user_cols else "NULL"
            loc_expr = "default_location" if "default_location" in user_cols else "'Gedung Baru Fasilkom UI'"
            rows = db.session.execute(
                text(
                    f"SELECT id, {name_expr}, {username_expr}, email, password_hash, {hlp_expr}, {phone_expr}, {npm_expr}, {org_expr}, role, {loc_expr}, created_at FROM users"
                )
            ).fetchall()

            db.session.execute(text("DROP TABLE IF EXISTS users_new"))
            db.session.execute(
                text(
                    """
                    CREATE TABLE users_new (
                        id INTEGER PRIMARY KEY,
                        full_name VARCHAR(120) NOT NULL,
                        username VARCHAR(80) NOT NULL UNIQUE,
                        email VARCHAR(120) NOT NULL UNIQUE,
                        password_hash VARCHAR(256) NOT NULL,
                        has_local_password BOOLEAN NOT NULL DEFAULT 1,
                        phone VARCHAR(30),
                        npm VARCHAR(30),
                        fakultas_org VARCHAR(100),
                        role VARCHAR(20) NOT NULL DEFAULT 'customer',
                        default_location VARCHAR(140) NOT NULL DEFAULT 'Gedung Baru Fasilkom UI',
                        created_at DATETIME
                    )
                    """
                )
            )
            used_usernames = set()
            for r in rows:
                uid, full_name, uname, email, pw_hash, hlp, phone, npm, org, role, loc, created_at = r
                base_u = (uname or (email or f"user{uid}").split("@")[0]).strip().lower()
                base_u = re.sub(r"[^a-z0-9._]", "", base_u) or f"user{uid}"
                cand = base_u[:70]
                if cand in used_usernames:
                    cand = f"{cand}_{uid}"
                used_usernames.add(cand)
                db.session.execute(
                    text(
                        """
                        INSERT INTO users_new (id, full_name, username, email, password_hash, has_local_password, phone, npm, fakultas_org, role, default_location, created_at)
                        VALUES (:id, :full_name, :username, :email, :password_hash, :has_local_password, :phone, :npm, :fakultas_org, :role, :default_location, :created_at)
                        """
                    ),
                    {
                        "id": uid,
                        "full_name": (full_name or cand)[:120],
                        "username": cand,
                        "email": (email or f"{cand}@kantin.com").strip().lower(),
                        "password_hash": pw_hash,
                        "has_local_password": 1 if hlp is None else int(bool(hlp)),
                        "phone": phone,
                        "npm": npm,
                        "fakultas_org": org,
                        "role": role if role in ("customer", "merchant") else "customer",
                        "default_location": loc or "Gedung Baru Fasilkom UI",
                        "created_at": created_at,
                    },
                )
            db.session.execute(text("DROP TABLE users"))
            db.session.execute(text("ALTER TABLE users_new RENAME TO users"))
            db.session.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_username ON users (username)"))
            db.session.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users (email)"))
            db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_users_npm ON users (npm)"))
            db.session.execute(text("PRAGMA foreign_keys = ON"))
            db.session.commit()
            user_cols = {
                row[1]
                for row in db.session.execute(text("PRAGMA table_info(users)")).fetchall()
            }

        for col_name, col_def in [
            ("has_local_password", "BOOLEAN NOT NULL DEFAULT 1"),
            ("npm", "VARCHAR(30)"),
            ("fakultas_org", "VARCHAR(100)"),
            ("avatar_mascot", "VARCHAR(40)"),
        ]:
            if col_name not in user_cols:
                db.session.execute(text(f"ALTER TABLE users ADD COLUMN {col_name} {col_def}"))
                db.session.commit()

        order_cols = {
            row[1]
            for row in db.session.execute(text("PRAGMA table_info(orders)")).fetchall()
        }
        if "pickup_token" not in order_cols:
            db.session.execute(
                text("ALTER TABLE orders ADD COLUMN pickup_token VARCHAR(40)")
            )
            db.session.commit()
        if "promo_code" not in order_cols:
            db.session.execute(
                text("ALTER TABLE orders ADD COLUMN promo_code VARCHAR(30)")
            )
            db.session.commit()
        if "discount_amount" not in order_cols:
            db.session.execute(
                text("ALTER TABLE orders ADD COLUMN discount_amount INTEGER NOT NULL DEFAULT 0")
            )
            db.session.commit()
        if "service_type" not in order_cols:
            db.session.execute(
                text("ALTER TABLE orders ADD COLUMN service_type VARCHAR(20) NOT NULL DEFAULT 'takeaway'")
            )
            db.session.commit()
        if "payment_proof_status" not in order_cols:
            db.session.execute(
                text("ALTER TABLE orders ADD COLUMN payment_proof_status VARCHAR(30) NOT NULL DEFAULT 'verified'")
            )
            db.session.commit()

        stall_cols = {
            row[1]
            for row in db.session.execute(text("PRAGMA table_info(stalls)")).fetchall()
        }
        stall_migrations = [
            ("is_open_manual", "BOOLEAN NOT NULL DEFAULT 1"),
            ("open_time", "VARCHAR(10) NOT NULL DEFAULT '07:30'"),
            ("close_time", "VARCHAR(10) NOT NULL DEFAULT '17:00'"),
            ("accept_dine_in", "BOOLEAN NOT NULL DEFAULT 1"),
            ("accept_takeaway", "BOOLEAN NOT NULL DEFAULT 1"),
            ("accept_delivery", "BOOLEAN NOT NULL DEFAULT 0"),
        ]
        for col_name, col_def in stall_migrations:
            if col_name not in stall_cols:
                db.session.execute(
                    text(f"ALTER TABLE stalls ADD COLUMN {col_name} {col_def}")
                )
                db.session.commit()
    except Exception:
        db.session.rollback()


def _get_lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


app = create_app()

if __name__ == "__main__":
    host = os.environ.get("FLASK_HOST", "0.0.0.0")
    port = int(os.environ.get("FLASK_PORT", "5000"))
    lan_ip = _get_lan_ip()
    print(f" * Local:   http://127.0.0.1:{port}")
    print(f" * Network: http://{lan_ip}:{port}")
    app.run(debug=True, host=host, port=port)
