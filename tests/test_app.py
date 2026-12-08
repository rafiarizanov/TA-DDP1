import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app import create_app
from models import db, MenuItem, Order, Stall
from seed import seed_database


class CanChillTestCase(unittest.TestCase):
    def setUp(self):
        fd, self.tmp_db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.app = create_app()
        self.app.config["TESTING"] = True
        self.app.config["DEBUG"] = True
        self.app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{self.tmp_db}"
        with self.app.app_context():
            db.drop_all()
            db.create_all()
            seed_database()
        self.client = self.app.test_client()

    def tearDown(self):
        if os.path.exists(self.tmp_db):
            try:
                os.remove(self.tmp_db)
            except OSError:
                pass

    def test_public_pages_and_gzip_cache(self):
        r = self.client.get("/catalog", headers={"Accept-Encoding": "gzip"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers.get("Content-Encoding"), "gzip")

        sw = self.client.get("/sw.js")
        self.assertEqual(sw.status_code, 200)
        self.assertIn("javascript", sw.content_type)

        css = self.client.get("/static/css/style.css")
        self.assertEqual(css.status_code, 200)
        self.assertIn("max-age=604800", css.headers.get("Cache-Control", ""))

    def test_promo_voucher_flow(self):
        self.client.post("/login", data={"email": "mahasiswa@kantin.com", "password": "password123"})
        with self.app.app_context():
            menu = MenuItem.query.filter(MenuItem.price >= 15000).first()
            menu_id, price = menu.id, menu.price

        self.client.post("/api/cart/add", json={"menu_id": menu_id, "quantity": 1})
        # Apply PACILHEMAT (10% off, max 5000)
        r = self.client.post("/api/cart/promo", json={"promo_code": "PACILHEMAT"})
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        self.assertTrue(data["ok"])
        self.assertGreater(data["discount"], 0)
        self.assertEqual(data["totals"]["total"], price - data["discount"])

        # Invalid promo rejected
        r_bad = self.client.post("/api/cart/promo", json={"promo_code": "TIDAKADA"})
        self.assertEqual(r_bad.status_code, 400)

        # Checkout persists promo_code and discount_amount
        r_chk = self.client.post(
            "/checkout",
            data={
                "fulfillment_method": "pickup",
                "order_time_type": "ASAP",
                "customer_whatsapp": "08123456789",
                "payment_method": "QRIS",
            },
            follow_redirects=False,
        )
        self.assertEqual(r_chk.status_code, 302)
        order_code = r_chk.location.split("/orders/")[1]
        with self.app.app_context():
            order = Order.query.filter_by(order_code=order_code).first()
            self.assertEqual(order.promo_code, "PACILHEMAT")
            self.assertEqual(order.discount_amount, data["discount"])

    def test_multidevice_group_order_join(self):
        with self.app.app_context():
            menu = MenuItem.query.first()
            menu_id = menu.id

        # Device 1 (Host) enables group mode and adds an item
        c1 = self.app.test_client()
        c1.post("/api/cart/group", json={"group_mode": True, "active_member": "Host"})
        r1 = c1.post("/api/cart/add", json={"menu_id": menu_id, "quantity": 1, "member_name": "Host"})
        group_code = r1.get_json()["cart"]["group_code"]
        self.assertTrue(group_code.startswith("GRP-"))

        # Device 2 (Friend) joins via /group/<group_code> and adds their item
        c2 = self.app.test_client()
        r_join = c2.get(f"/group/{group_code}?name=Rina", follow_redirects=False)
        self.assertEqual(r_join.status_code, 302)
        c2.post("/api/cart/add", json={"menu_id": menu_id, "quantity": 1, "member_name": "Rina"})

        # Device 1 sees both items synced from DB
        c1_cart = c1.get("/api/cart").get_json()
        self.assertEqual(c1_cart["totals"]["total_qty"], 2)
        members = {g["member_name"] for g in c1_cart["totals"]["group_breakdown"]}
        self.assertEqual(members, {"Host", "Rina"})

    def test_csrf_protection_enforced_in_production_mode(self):
        self.app.config["TESTING"] = False
        c = self.app.test_client()
        # Fetch a page to get session & csrf_token
        c.get("/catalog")
        # POST without CSRF token -> 403
        r_fail = c.post("/api/cart/clear")
        self.assertEqual(r_fail.status_code, 403)
        # POST with valid CSRF token -> 200
        with c.session_transaction() as sess:
            token = sess["csrf_token"]
        r_ok = c.post("/api/cart/clear", headers={"X-CSRFToken": token})
        self.assertEqual(r_ok.status_code, 200)


if __name__ == "__main__":
    unittest.main()
