# -*- coding: utf-8 -*-
# SPDX-FileCopyrightText: 2026 felixvons
# SPDX-License-Identifier: GPL-3.0-only
""" Behavioral tests for QGIS HTTP request and response utilities. """

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from typing import Any, Dict

from .fixtures import plugin_qgis_new_project
from ..qgis.qgis_network_requests import get, post
from ..qgis.qgis_requests_response import RequestError


class _LocalRequestHandler(BaseHTTPRequestHandler):
    """ Return request details from a local HTTP endpoint. """

    def _send(self, status: int, body: Dict[str, Any]) -> None:
        """ Send a JSON response with the requested status.

            :param status: HTTP status code
            :param body: response data
        """
        content = json.dumps(body, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self) -> None:
        """ Return the request path and custom header. """
        status = 404 if self.path.startswith("/missing") else 200
        self._send(status, {"path": self.path, "header": self.headers.get("X-Test")})

    def do_POST(self) -> None:
        """ Return the request path, custom header, and submitted body. """
        body_length = int(self.headers["Content-Length"])
        body = self.rfile.read(body_length).decode("utf-8")
        self._send(200, {"path": self.path, "header": self.headers.get("X-Test"), "body": body})

    def log_message(self, format: str, *args: Any) -> None:
        """ Keep local request logs out of pytest output.

            :param format: server log format
            :param args: values for the server log format
        """


def test_get_post_and_error_responses_against_local_http_server(plugin_qgis_new_project: None):
    """ Exercise request construction, payload handling, and status errors locally.

        :param plugin_qgis_new_project: initialized QGIS project fixture
    """
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LocalRequestHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{server.server_port}"

    try:
        get_response = get(
            f"{base_url}/resource",
            url_values={"name": "A B"},
            headers={"X-Test": "get"},
        )
        assert get_response.status_code == 200
        assert get_response.json() == {"path": "/resource?name=A+B", "header": "get"}
        assert get_response.headers["content-type"] == b"application/json; charset=utf-8"
        assert get_response.raise_for_status() is None

        post_response = post(
            f"{base_url}/submit",
            url_values={"version": 2},
            post_data=b"value=42",
            headers={"X-Test": "post"},
        )
        assert post_response.status_code == 200
        assert post_response.json() == {
            "path": "/submit?version=2",
            "header": "post",
            "body": "value=42",
        }
        assert post_response.text == post_response.content.decode("utf-8")

        error_response = get(f"{base_url}/missing")
        try:
            error_response.raise_for_status()
        except RequestError as error:
            assert "404 Client Error" in str(error)
        else:
            raise AssertionError("HTTP 404 did not raise RequestError")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
