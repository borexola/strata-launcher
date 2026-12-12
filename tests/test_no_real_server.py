"""The tests must not reach a server of the computer they run on (conftest.only_stand_in_servers)."""
import http.server
import json
import socket
import threading

from conftest import TEST_PORTS

from strata_launcher import serverctl


class LooksLikeBasalt(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        body = json.dumps({"status": "ok", "service": "basalt", "loaded": True, "model": "a-real-model"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def test_a_server_the_tests_did_not_start_is_out_of_reach():
    """A server that answers like Basalt listens on a port no test chose, as a real Basalt on port 8080 would. The
    launcher's own question "who holds this port" must get no answer from it, and no program is found by that port."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), LooksLikeBasalt)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://127.0.0.1:{port}"
        assert port not in TEST_PORTS
        assert serverctl.holder(url) == ""
        assert serverctl.basalt_processes(port) == []
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            reached = True
        except OSError:
            reached = False
        assert not reached
        TEST_PORTS.add(port)                                 # a port the test run chose: now it answers
        try:
            assert serverctl.holder(url) == "basalt"
        finally:
            TEST_PORTS.discard(port)
    finally:
        server.shutdown()
        server.server_close()
