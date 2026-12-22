"""Route real disposable Docker services through loopback TLS and run public probes."""

import http.client
import os
import ssl
import subprocess
import tempfile
import threading
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from launch import public_checks
from recovery import run


class Proxy(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/health/"):
            self.send_error(404)
            return
        upstream = http.client.HTTPConnection(self.server.target, timeout=6)
        try:
            upstream.request("GET", self.path, headers={"Host": self.server.origin})
            result = upstream.getresponse()
            self.send_response(result.status)
            for key in ("Content-Type", "Cache-Control", "X-Folio-Tenant"):
                for val in result.headers.get_all(key, []):
                    self.send_header(key, val)
            self.end_headers()
            self.wfile.write(result.read())
        finally:
            upstream.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
        key = temp + "/key"
        cert = temp + "/cert"
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-days",
                "1",
                "-subj",
                "/CN=127.0.0.1",
                "-addext",
                "subjectAltName=IP:127.0.0.1",
                "-keyout",
                key,
                "-out",
                cert,
            ],
            check=True,
            capture_output=True,
        )
        os.environ["SSL_CERT_FILE"] = cert
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(cert, key)
        origins = []
        for role, port in (("web", "3001"), ("api", "3000")):
            server = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Proxy))
            server.socket = ctx.wrap_socket(server.socket, server_side=True)
            server.target = run("docker", "compose", "port", role, port)
            server.origin = urlsplit(os.environ[role.upper() + "_ORIGIN"]).hostname
            threading.Thread(target=server.serve_forever, daemon=True).start()
            stack.callback(server.shutdown)
            origins.append(f"https://127.0.0.1:{server.server_port}")
        public_checks(os.environ["TENANT_ID"], *origins)
        print("Tenant HTTPS probes passed")
