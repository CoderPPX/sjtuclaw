"""Browser trust checks cover state changes, tunnels and external login returns."""
from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from gateway.BrowserAccess import BrowserAccessMiddleware
from gateway.AuthRouter import AuthRouter


class BrowserAccessTest(unittest.TestCase):
    def app(self) -> FastAPI:
        app = FastAPI()
        app.add_middleware(BrowserAccessMiddleware)
        self.writes = []

        @app.post("/change")
        def change() -> dict[str, bool]:
            self.writes.append(True)
            return {"ok":True}

        @app.get("/")
        def index() -> dict[str, bool]:
            return {"ok":True}

        app.include_router(AuthRouter().createRouter())
        return app

    def test_cross_origin_requests_do_not_reach_mutating_handler(self) -> None:
        with TestClient(self.app(), base_url="http://localhost:8000") as client:
            for origin in ("https://untrusted.example", "null", "http://localhost:9000", "http://localhost:8000.attacker.example"):
                response = client.post("/change", headers={"Origin":origin}, data={"x":"form"})
                self.assertEqual(response.status_code, 403)
                self.assertNotIn("access-control-allow-origin", response.headers)
            self.assertEqual(client.post("/change", headers={"Sec-Fetch-Site":"cross-site"}).status_code, 403)
            self.assertEqual(client.post("/change", headers={"Referer":"https://untrusted.example/form"}).status_code, 403)
            self.assertEqual(client.options("/change", headers={"Origin":"https://untrusted.example", "Access-Control-Request-Method":"POST"}).status_code, 403)
            self.assertEqual(client.get("/", headers={"Origin":"https://untrusted.example"}).status_code, 403)
            self.assertEqual(self.writes, [])
            self.assertEqual(client.post("/change", headers={"Origin":"http://localhost:8000"}).status_code, 200)
            self.assertEqual(len(self.writes), 1)

    def test_host_rebinding_is_rejected(self) -> None:
        with TestClient(self.app(), base_url="http://localhost:8000") as client:
            self.assertEqual(client.post("/change", headers={"Host":"attacker.example:8000", "Origin":"http://attacker.example:8000"}).status_code, 400)
            self.assertEqual(self.writes, [])

    def test_tunnel_ports_and_icourse_login_return_remain_usable(self) -> None:
        with TestClient(self.app(), base_url="http://127.0.0.1:18000") as client:
            response = client.post("/auth/sjtu/icourse/begin", headers={"Origin":"http://127.0.0.1:18000", "Sec-Fetch-Site":"same-origin"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["capture_domain"], "icourse163.org")
            self.assertEqual(client.get("/?entry=webgui&auth=complete&site=icourse", headers={"Sec-Fetch-Site":"cross-site", "Sec-Fetch-Mode":"navigate", "Referer":"https://www.icourse163.org/"}).status_code, 200)
            self.assertEqual(client.post("/change").status_code, 200)  # native local clients

    def test_explicit_proxy_hostname_and_https_same_origin(self) -> None:
        with patch.dict(os.environ, {"SJTUCLAW_ALLOWED_HOSTS":"agent.example"}), TestClient(self.app(), base_url="https://agent.example") as client:
            self.assertEqual(client.post("/change", headers={"Origin":"https://agent.example"}).status_code, 200)
            self.assertEqual(client.post("/change", headers={"Origin":"http://agent.example"}).status_code, 403)
