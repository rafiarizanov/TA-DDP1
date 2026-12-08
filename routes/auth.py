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
    current_app,
    abort,
)
from models import db, User
from seed import DEMO_MERCHANTS
from utils import get_current_user
from translations import SUPPORTED_LANGS, get_lang

auth_bp = Blueprint("auth", __name__)

CAS_SERVER_URL = "https://sso.ui.ac.id/cas2/"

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


def _login_user(user: User):
    session["user_id"] = user.id
    session["user_role"] = user.role
    session["user_name"] = user.name
    if user.role == "merchant":
        session.pop("cart", None)
    session.modified = True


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


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    current = get_current_user()
    if current:
        if current.role == "merchant":
            return redirect(url_for("merchant.dashboard"))
        return redirect(url_for("customer.catalog"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        next_url = request.form.get("next") or request.args.get("next")

        user = User.query.filter_by(email=email).first()
        if not user or not user.check_password(password):
            flash(
                "Invalid email or password."
                if get_lang() == "en"
                else "Email atau password salah.",
                "danger",
            )
            return render_template(
                "auth/login.html",
                demo_merchants=DEMO_MERCHANTS,
                email=email,
            )

        _login_user(user)
        flash(
            f"Welcome back, {user.name}!"
            if get_lang() == "en"
            else f"Selamat datang kembali, {user.name}!",
            "success",
        )
        if user.role == "merchant":
            return redirect(url_for("merchant.dashboard"))
        if next_url and next_url.startswith("/") and not next_url.startswith("//"):
            return redirect(next_url)
        return redirect(url_for("customer.catalog"))

    return render_template("auth/login.html", demo_merchants=DEMO_MERCHANTS)


@auth_bp.route("/login-sso")
def login_sso():
    ticket = request.args.get("ticket", "").strip()
    cas_client = _build_cas_client()

    if not ticket:
        return redirect(cas_client.get_login_url())

    is_mock = False
    if (
        current_app.debug
        and ticket.startswith("ST-MOCK-UI-")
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
        user.name = nama or user.name
        if npm:
            user.npm = npm
        if kd_org:
            user.fakultas_org = kd_org
        user.role = "customer"
    else:
        user = User(
            name=nama or cas_username,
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
    _login_user(user)
    session["sso_logged_in"] = True
    session["sso_is_mock"] = is_mock
    session.modified = True

    flash(
        f"Login SSO UI berhasil! Selamat datang, {user.name} (NPM: {user.npm or '-'})"
        if get_lang() == "id"
        else f"SSO UI login successful! Welcome, {user.name} (NPM: {user.npm or '-'})",
        "success",
    )
    return redirect(url_for("customer.catalog"))


@auth_bp.route("/logout-sso")
def logout_sso():
    lang = get_lang()
    was_sso = session.get("sso_logged_in", False)
    is_mock = session.get("sso_is_mock", False)
    session.clear()
    session["lang"] = lang
    session.modified = True

    if was_sso and not is_mock:
        cas_client = _build_cas_client()
        return redirect(
            cas_client.get_logout_url(
                redirect_url=url_for("customer.welcome", _external=True)
            )
        )

    flash(
        "Anda telah keluar dari sesi SSO UI."
        if lang == "id"
        else "You have signed out from your SSO UI session.",
        "info",
    )
    return redirect(url_for("customer.welcome"))


@auth_bp.route("/mock-sso-ui", methods=["GET", "POST"])
def mock_sso_ui():
    if not current_app.debug:
        abort(404)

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


@auth_bp.route("/signup", methods=["GET", "POST"])
def signup():
    current = get_current_user()
    if current:
        return redirect(url_for("customer.catalog"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        whatsapp = request.form.get("whatsapp", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        form_data = {
            "name": name,
            "email": email,
            "whatsapp": whatsapp,
        }

        if not name or not email or not whatsapp or not password:
            flash("Semua kolom wajib diisi.", "danger")
            return render_template("auth/signup.html", form_data=form_data)

        if len(password) < 6:
            flash("Password minimal 6 karakter.", "danger")
            return render_template("auth/signup.html", form_data=form_data)

        if password != confirm_password:
            flash("Konfirmasi password tidak cocok.", "danger")
            return render_template("auth/signup.html", form_data=form_data)

        if User.query.filter_by(email=email).first():
            flash("Email sudah terdaftar. Silakan login.", "warning")
            return render_template("auth/signup.html", form_data=form_data)

        user = User(
            name=name,
            email=email,
            whatsapp=whatsapp,
            role="customer",
            default_location="Gedung Baru Fasilkom UI",
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        _login_user(user)
        flash("Akun berhasil dibuat! Selamat memesan di CanChill.", "success")
        return redirect(url_for("customer.catalog"))

    return render_template("auth/signup.html", form_data={})


@auth_bp.route("/merchant/login", methods=["GET", "POST"])
def merchant_login():
    current = get_current_user()
    if current and current.role == "merchant":
        return redirect(url_for("merchant.dashboard"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email, role="merchant").first()

        if not user or not user.check_password(password):
            flash(
                "Email penjual atau password salah."
                if get_lang() == "id"
                else "Invalid merchant email or password.",
                "danger",
            )
            return render_template(
                "auth/merchant_login.html",
                demo_merchants=DEMO_MERCHANTS,
                email=email,
            )

        _login_user(user)
        flash(f"Login berhasil! Mengelola gerai {user.stall.name}.", "success")
        return redirect(url_for("merchant.dashboard"))

    return render_template("auth/merchant_login.html", demo_merchants=DEMO_MERCHANTS)


@auth_bp.route("/logout")
def logout():
    if session.get("sso_logged_in"):
        return redirect(url_for("auth.logout_sso"))
    lang = get_lang()
    session.clear()
    session["lang"] = lang
    session.modified = True
    flash(
        "Anda telah keluar dari akun."
        if lang == "id"
        else "You have signed out.",
        "info",
    )
    return redirect(url_for("customer.welcome"))
