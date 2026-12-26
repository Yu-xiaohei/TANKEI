"""Core application factory keeps A-11 WebSocket opt-in."""

import unittest

from tankei_core.server import create_app


class CoreServerAppTest(unittest.TestCase):
    def test_default_core_app_does_not_open_device_route(self):
        app = create_app(None)
        self.assertFalse(any(route.path == "/v1/devices/connect" for route in app.routes))

    def test_device_route_requires_explicit_transport_injection(self):
        app = create_app(None, device_transport_factory=lambda: None)
        routes = [route for route in app.routes if route.path == "/v1/devices/connect"]
        self.assertEqual(len(routes), 1)
        self.assertTrue(type(routes[0]).__name__.endswith("WebSocketRoute"))


if __name__ == "__main__":
    unittest.main()
