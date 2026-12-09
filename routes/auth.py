import re
import secrets
from cas import CASClient
from flask import (
    Blueprint,
    render_template,
    request,
    redirect,
    url_for,
    flash,
    session,
)
from sqlalchemy import or_
from models import db, User
from seed import DEMO_MERCHANTS
from utils import (
    get_current_user,
    login_user,
    logout_user,
    apply_no_cache_headers,
    is_safe_next_url,
    create_stall_for_merchant,
)
from translations import SUPPORTED_LANGS, get_lang

auth_bp = Blueprint("auth", __name__)

CAS_SERVER_URL = "https://sso.ui.ac.id/cas2/"
USERNAME_RE = re.compile(r"^[a-z0-9._]{3,40}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

DUMMY_SSO_USERS = [
    {
        "username": "budi.santoso",
        "nama": "Budi Santoso",
        "npm": "2206012345",
        "kd_org": "01.00.12.01 (Fasilkom UI)",
    },
    {
        "username": "siti.aminah",
        "nama": "Siti Aminah",
        "npm": "2306054321",
        "kd_org": "01.00.12.01 (Fasilkom UI)",
    },
    {
        "username": "andi.pratama",
        "nama": "Andi Pratama",
        "npm": "2106098765",
        "kd_org": "01.00.12.01 (Fasilkom UI)",
    },
]


def _redirect_for_user(user: User, next_url: str = None):
    if user.role == "merchant":
        if not user.stall:
            return redirect(url_for("merchant.setup_store"))
        return redirect(url_for("merchant.dashboard"))
    if is_safe_next_url(next_url):
        return redirect(next_url)
    return redirect(url_for("customer.welcome"))


def _extract_attr(attributes: dict, key: str, default: str = "") -> str:
    val = (attributes or {}).get(key, default)
    if isinstance(val, (list, tuple)):
        return str(val[0]).strip() if val else default
    return str(val).strip() if val is not None else default


def _build_cas_client():
    service_url = url_for("auth.login_sso", _external=True)
    return CASClient(
        version=2,
        service_url=service_url,
        server_url=CAS_SERVER_URL,
    )


def _unique_username_from_cas(raw_username: str) -> str:
    base = re.sub(r"[^a-z0-9._]", "", (raw_username or "").strip().lower())
    if len(base) < 3:
        base = f"ui.{base or 'user'}"
    cand = base[:40]
    suffix = 1
    while User.query.filter_by(username=cand).first():
        suffix += 1
        cand = f"{base[:34]}_{suffix}"
    return cand


@auth_bp.route("/set-lang/<lang_code>")
def set_language(lang_code):
    if lang_code in SUPPORTED_LANGS:
        session["lang"] = lang_code
        session.modified = True
    next_url = request.args.get("next") or request.referrer
    if next_url and (
        next_url.startswith("/") or next_url.startswith(request.host_url)
    ):
        return redirect(next_url)
    return redirect(url_for("customer.welcome"))


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    current = get_current_user()
    if current:
        return _redirect_for_user(current)

    if request.method == "POST":
        full_name = (request.form.get("full_name") or request.form.get("name") or "").strip()
        username = (request.form.get("username") or "").strip().lower()
        email = (request.form.get("email") or "").strip().lower()
        phone = (request.form.get("phone") or request.form.get("whatsapp") or "").strip()
        role = (request.form.get("role") or "customer").strip().lower()
        stall_name = (request.form.get("stall_name") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if role not in ("customer", "merchant"):
            role = "customer"

        form_data = {
            "full_name": full_name,
            "username": username,
            "email": email,
            "phone": phone,
            "role": role,
            "stall_name": stall_name,
        }

        if not full_name or not username or not email or not password:
            flash("Nama lengkap, username, email, dan password wajib diisi.", "danger")
            return render_template("auth/register.html", form_data=form_data)

        if not USERNAME_RE.match(username):
            flash(
                "Username harus 3-40 karakter (huruf kecil, angka, titik, atau garis bawah).",
                "danger",
            )
            return render_template("auth/register.html", form_data=form_data)

        if not EMAIL_RE.match(email):
            flash("Format alamat email tidak valid.", "danger")
            return render_template("auth/register.html", form_data=form_data)

        if len(password) < 6:
            flash("Password minimal 6 karakter.", "danger")
            return render_template("auth/register.html", form_data=form_data)

        if password != confirm_password:
            flash("Konfirmasi password tidak cocok.", "danger")
            return render_template("auth/register.html", form_data=form_data)

        if User.query.filter_by(username=username).first():
            flash("Username sudah digunakan. Silakan pilih username lain.", "warning")
            return render_template("auth/register.html", form_data=form_data)

        if User.query.filter_by(email=email).first():
            flash("Email sudah terdaftar. Silakan login atau gunakan email lain.", "warning")
            return render_template("auth/register.html", form_data=form_data)

        user = User(
            full_name=full_name[:120],
            username=username,
            email=email,
            phone=phone[:30] if phone else None,
            role=role,
            has_local_password=True,
            default_location=(
                "Kantin Fasilkom UI" if role == "merchant" else "Gedung Baru Fasilkom UI"
            ),
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        if role == "merchant" and stall_name:
            create_stall_for_merchant(user, stall_name)

        login_user(user)
        if role == "merchant":
            if user.stall:
                flash(
                    f"Akun penjual dan stan '{user.stall.name}' berhasil dibuat!",
                    "success",
                )
                return redirect(url_for("merchant.dashboard"))
            flash(
                "Akun penjual berhasil dibuat! Lengkapi informasi stan kantin Anda terlebih dahulu.",
                "success",
            )
            return redirect(url_for("merchant.setup_store"))

        flash(f"Selamat datang di CanChill, {user.full_name}!", "success")
        return redirect(url_for("customer.welcome"))

    initial_role = (request.args.get("role") or "customer").strip().lower()
    if initial_role not in ("customer", "merchant"):
        initial_role = "customer"
    return render_template("auth/register.html", form_data={"role": initial_role})


@auth_bp.route("/signup", methods=["GET", "POST"])
def signup():
    """Compatibility alias directing to /register."""
    if request.method == "POST":
        return register()
    return redirect(url_for("auth.register", role=request.args.get("role", "customer")))


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    current = get_current_user()
    if current:
        return _redirect_for_user(current)

    next_url = request.form.get("next") or request.args.get("next") or ""

    if request.method == "POST":
        identifier = (
            request.form.get("identifier")
            or request.form.get("email")
            or request.form.get("username")
            or ""
        ).strip().lower()
        password = request.form.get("password") or ""

        if not identifier or not password:
            flash(
                "Email/username and password are required."
                if get_lang() == "en"
                else "Email/username dan password wajib diisi.",
                "danger",
            )
            return render_template(
                "auth/login.html",
                demo_merchants=DEMO_MERCHANTS,
                identifier=identifier,
                email=identifier,
                next_url=next_url,
            )

        user = User.query.filter(
            or_(User.email == identifier, User.username == identifier)
        ).first()
        if not user or not user.check_password(password):
            flash(
                "Invalid email/username or password."
                if get_lang() == "en"
                else "Email/username atau password salah.",
                "danger",
            )
            return render_template(
                "auth/login.html",
                demo_merchants=DEMO_MERCHANTS,
                identifier=identifier,
                email=identifier,
                next_url=next_url,
            )

        login_user(user)
        flash(
            f"Welcome back, {user.full_name}!"
            if get_lang() == "en"
            else f"Selamat datang kembali, {user.full_name}!",
            "success",
        )
        return _redirect_for_user(user, next_url=next_url)

    return render_template(
        "auth/login.html",
        demo_merchants=DEMO_MERCHANTS,
        identifier="",
        email="",
        next_url=next_url,
    )


@auth_bp.route("/merchant/login", methods=["GET", "POST"])
def merchant_login():
    current = get_current_user()
    if current and current.role == "merchant":
        return _redirect_for_user(current)

    if request.method == "POST":
        identifier = (
            request.form.get("identifier")
            or request.form.get("email")
            or request.form.get("username")
            or ""
        ).strip().lower()
        password = request.form.get("password") or ""
        user = User.query.filter(
            User.role == "merchant",
            or_(User.email == identifier, User.username == identifier),
        ).first()

        if not user or not user.check_password(password):
            flash(
                "Email/username penjual atau password salah."
                if get_lang() == "id"
                else "Invalid merchant credentials.",
                "danger",
            )
            return render_template(
                "auth/merchant_login.html",
                demo_merchants=DEMO_MERCHANTS,
                email=identifier,
            )

        login_user(user)
        if not user.stall:
            flash("Lengkapi profil stan kantin Anda terlebih dahulu.", "info")
            return redirect(url_for("merchant.setup_store"))
        flash(f"Login berhasil! Mengelola gerai {user.stall.name}.", "success")
        return redirect(url_for("merchant.dashboard"))

    return render_template("auth/merchant_login.html", demo_merchants=DEMO_MERCHANTS)


@auth_bp.route("/login-sso")
def login_sso():
    ticket = request.args.get("ticket", "").strip()
    cas_client = _build_cas_client()

    if not ticket:
        return redirect(cas_client.get_login_url())

    is_mock = False
    if (
        ticket.startswith("ST-MOCK-UI-")
        and session.get("mock_sso_ticket") == ticket
    ):
        is_mock = True
        payload = session.pop("mock_sso_payload", {})
        session.pop("mock_sso_ticket", None)
        cas_username = payload.get("username", "mahasiswa.ui")
        attributes = {
            "nama": payload.get("nama", "Mahasiswa UI"),
            "npm": payload.get("npm", "2206012345"),
            "kd_org": payload.get("kd_org", "01.00.12.01 (Fasilkom UI)"),
        }
    else:
        try:
            cas_username, attributes, _ = cas_client.verify_ticket(ticket)
        except Exception:
            flash(
                "Gagal menghubungi server CAS SSO UI. Gunakan Simulasi SSO UI di localhost."
                if get_lang() == "id"
                else "Failed to reach SSO UI CAS server. Use SSO UI Simulation on localhost.",
                "danger",
            )
            return redirect(url_for("auth.login"))

        if not cas_username:
            flash(
                "Validasi tiket SSO UI gagal. Silakan coba lagi."
                if get_lang() == "id"
                else "SSO UI ticket validation failed. Please try again.",
                "danger",
            )
            return redirect(url_for("auth.login"))

    nama = _extract_attr(attributes, "nama", cas_username)
    npm = _extract_attr(attributes, "npm", "")
    kd_org = _extract_attr(attributes, "kd_org", "")

    sso_email = f"{cas_username.lower()}@ui.ac.id"
    user = None
    if npm:
        user = User.query.filter_by(npm=npm).first()
    if not user:
        user = User.query.filter_by(email=sso_email).first()

    if user:
        user.full_name = (nama or user.full_name)[:120]
        if npm:
            user.npm = npm
        if kd_org:
            user.fakultas_org = kd_org
        user.role = "customer"
    else:
        user = User(
            full_name=(nama or cas_username)[:120],
            username=_unique_username_from_cas(cas_username),
            email=sso_email,
            npm=npm or None,
            fakultas_org=kd_org or None,
            role="customer",
            default_location="Gedung Baru Fasilkom UI",
            has_local_password=False,
        )
        user.set_password(secrets.token_hex(24))
        db.session.add(user)

    db.session.commit()
    login_user(user)
    session["sso_logged_in"] = True
    session["sso_is_mock"] = is_mock
    session.modified = True

    flash(
        f"Login SSO UI berhasil! Selamat datang, {user.full_name} (NPM: {user.npm or '-'})"
        if get_lang() == "id"
        else f"SSO UI login successful! Welcome, {user.full_name} (NPM: {user.npm or '-'})",
        "success",
    )
    return redirect(url_for("customer.welcome"))


@auth_bp.route("/logout-sso", methods=["GET", "POST"])
def logout_sso():
    lang = get_lang()
    was_sso = session.get("sso_logged_in", False)
    is_mock = session.get("sso_is_mock", False)
    logout_user()

    if was_sso and not is_mock:
        cas_client = _build_cas_client()
        return apply_no_cache_headers(
            redirect(
                cas_client.get_logout_url(
                    redirect_url=url_for("auth.login", _external=True)
                )
            )
        )

    flash(
        "Anda telah keluar dari sesi SSO UI."
        if lang == "id"
        else "You have signed out from your SSO UI session.",
        "info",
    )
    return apply_no_cache_headers(redirect(url_for("auth.login")))


@auth_bp.route("/mock-sso-ui", methods=["GET", "POST"])
def mock_sso_ui():
    if request.method == "POST":
        username = request.form.get("username", "").strip() or "budi.santoso"
        nama = request.form.get("nama", "").strip() or "Budi Santoso"
        npm = request.form.get("npm", "").strip() or "2206012345"
        kd_org = request.form.get("kd_org", "").strip() or "01.00.12.01 (Fasilkom UI)"

        mock_ticket = f"ST-MOCK-UI-{secrets.token_hex(6)}"
        session["mock_sso_ticket"] = mock_ticket
        session["mock_sso_payload"] = {
            "username": username,
            "nama": nama,
            "npm": npm,
            "kd_org": kd_org,
        }
        session.modified = True
        return redirect(url_for("auth.login_sso", ticket=mock_ticket))

    return render_template("auth/mock_sso_ui.html", dummy_users=DUMMY_SSO_USERS)


@auth_bp.route("/logout", methods=["GET", "POST"])
def logout():
    if session.get("sso_logged_in") and session.get("user_role") != "merchant":
        return apply_no_cache_headers(redirect(url_for("auth.logout_sso")))
    lang = get_lang()
    logout_user()
    flash(
        "Anda telah keluar dari akun."
        if lang == "id"
        else "You have signed out.",
        "info",
    )
    return apply_no_cache_headers(redirect(url_for("auth.login")))
