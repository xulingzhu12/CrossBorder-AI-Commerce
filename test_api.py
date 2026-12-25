import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
import uvicorn


class Commerce(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        env = patch.dict(os.environ, OLLAMA_MODEL="", DB_HOST="", DEMO_DB=str(Path(tmp.name)/"test.db"),
                         STRIPE_SECRET_KEY="", STRIPE_WEBHOOK_SECRET="")
        env.start()
        cls.addClassCleanup(env.stop)
        from app.main import app
        from app.database import engine
        assert engine.dialect.name == "sqlite" and engine.url.database == os.environ["DEMO_DB"]
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        cls.url = "http://127.0.0.1:" + str(sock.getsockname()[1])
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 5)
        cls.addClassCleanup(setattr, server, "should_exit", True)
        for _ in range(200):
            if server.started:
                return
            time.sleep(.025)
        raise RuntimeError("Startup failed")

    def post(self, path, data, expected=201):
        r = requests.post(self.url + path, json=data, timeout=5)
        self.assertEqual(r.status_code, expected, r.text)
        return r.json()

    def test_health_and_dashboard(self):
        for path in ("/", "/health", "/dashboard", "/openapi.json"):
            self.assertEqual(requests.get(self.url + path, timeout=5).status_code, 200)

    def test_assistant(self):
        product = self.post("/products", dict(name="无线耳机", price=39.95, description="含充电盒"))
        data = dict(task="copy", language="en", product_id=product["id"])
        draft = self.post("/assistant", data, 200)["result"]
        self.assertIn("Charging case included", draft)
        self.assertIn("USD 39.95", draft)
        data.update(task="support", text="多少钱？")
        self.assertIn("39.95", self.post("/assistant", data, 200)["result"])
        data.update(text="明天能送达吗？")
        self.assertIn("contact support", self.post("/assistant", data, 200)["result"])
        self.post("/assistant", dict(data, product_id=99999), 404)
        self.post("/assistant", dict(data, text=" "), 422)

    def test_translation(self):
        data = dict(task="translate", text="无线耳机，含充电盒")
        for lang, keyword in zip(("zh","en","ja","es"), ("耳机","Earbuds","イヤホン","Auriculares")):
            self.assertIn(keyword, self.post("/assistant", dict(data, language=lang), 200)["result"])
        self.post("/assistant", dict(data, language="fr"), 422)
        self.post("/assistant", dict(task="translate", text="未知", language="en"), 422)

    def test_ollama_adapter(self):
        data = dict(task="translate", language="en", text="一款新品")
        with patch.dict(os.environ, OLLAMA_MODEL="demo"), patch("requests.Session.post") as call:
            call.return_value.json.return_value = {"message": {"content": "New arrival"}}
            self.assertEqual(self.post("/assistant", data, 200)["result"], "New arrival")
            self.assertIn("一款新品", call.call_args.kwargs["json"]["messages"][1]["content"])
            call.side_effect = requests.Timeout()
            self.post("/assistant", data, 503)

    def test_validation(self):
        for price in (-1, 0, 0.001):
            self.post("/products", dict(name="Pen", price=price), 422)
        self.post("/orders", dict(product_id=1, quantity=0), 422)
        self.post("/orders", dict(product_id=9999, quantity=1), 404)

    def test_order_and_payment(self):
        p = self.post("/products", dict(name="Earbuds", price=29.90))
        order = self.post("/orders", dict(product_id=p["id"], quantity=2))
        self.assertEqual(order["total_amount"], 59.8)
        oid = str(order["id"])
        self.post("/payments/checkout/"+oid, {}, 503)
        self.post("/webhooks/stripe", {}, 400)
        session = dict(metadata={"order_id":oid}, currency="usd", amount_total=5980)
        event = {"type":"checkout.session.completed", "data":{"object":session}}
        with patch("app.main.STRIPE_WEBHOOK_SECRET", "mock"), patch(
                "stripe.Webhook.construct_event", return_value=event):
            for status, amount, expected in [
                ("unpaid",5980,"pending"), ("paid",1,"pending"),
                ("paid",5980,"paid"), ("paid",5980,"paid")
            ]:
                session.update(payment_status=status, amount_total=amount)
                r = requests.post(self.url+"/webhooks/stripe", json={},
                                  headers={"stripe-signature":"mock"}, timeout=5)
                self.assertEqual(r.status_code, 200)
                result = requests.get(self.url+"/orders/"+oid, timeout=5).json()
                self.assertEqual(result["status"], expected)


if __name__ == "__main__":
    unittest.main()
