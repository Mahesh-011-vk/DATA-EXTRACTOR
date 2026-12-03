from __future__ import annotations

import io
import socketserver
import stat
import struct
import threading
import time

from PIL import Image
import pytest

from app.core.config import Settings
from app.core.exceptions import ValidationRejectedError
from app.services.malware import ClamAVScanner, scan_uploaded_bytes
from app.services.storage import LocalPrivateStorage, validate_storage_key
from tests.conftest import login_as

EICAR_BYTES = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"


def _run_clamd_socket_fixture(handler_cls):
    class _ReuseTCPServer(socketserver.TCPServer):
        allow_reuse_address = True

    server = _ReuseTCPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


def _read_instream_payload(sock) -> bytes:
    header = sock.recv(10)  # b"zINSTREAM\x00"
    assert header == b"zINSTREAM\x00"
    received = bytearray()
    while True:
        len_bytes = sock.recv(4)
        if not len_bytes:
            break
        size = struct.unpack("!I", len_bytes)[0]
        if size == 0:
            break
        while len(received) < size:
            chunk = sock.recv(size - len(received))
            if not chunk:
                break
            received.extend(chunk)
    return bytes(received)


def test_real_clamav_tcp_protocol_clean_eicar_timeout_and_invalid_responses() -> None:
    # 1. Clean + EICAR detection over real TCP zINSTREAM
    class _ClamHandler(socketserver.BaseRequestHandler):
        def handle(self) -> None:
            peek = self.request.recv(5, 0x02)  # MSG_PEEK
            if peek.startswith(b"zPING"):
                self.request.recv(6)
                self.request.sendall(b"PONG\x00")
                return
            data = _read_instream_payload(self.request)
            if EICAR_BYTES in data:
                self.request.sendall(b"stream: Win.Test.EICAR_HDB-1 FOUND\x00")
            else:
                self.request.sendall(b"stream: OK\x00")

    srv, port = _run_clamd_socket_fixture(_ClamHandler)
    try:
        settings = Settings(_env_file=None, app_env="development", malware_scan_policy="quarantine_if_unavailable", clamav_host="127.0.0.1", clamav_port=port)
        scanner = ClamAVScanner(host="127.0.0.1", port=port, timeout_seconds=2.0)
        assert scanner.ping()["status"] == "ok"
        assert scan_uploaded_bytes(b"Safe document body", settings, scanner=scanner).status == "clean"
        infected = scan_uploaded_bytes(EICAR_BYTES, settings, scanner=scanner)
        assert infected.status == "infected"
        assert "EICAR" in (infected.signature or "")
    finally:
        srv.shutdown()
        srv.server_close()

    # 2. Timeout -> quarantined
    class _SlowHandler(socketserver.BaseRequestHandler):
        def handle(self) -> None:
            _read_instream_payload(self.request)
            time.sleep(0.8)

    slow_srv, slow_port = _run_clamd_socket_fixture(_SlowHandler)
    try:
        settings = Settings(_env_file=None, app_env="development", malware_scan_policy="quarantine_if_unavailable", clamav_host="127.0.0.1", clamav_port=slow_port, clamav_timeout_seconds=1.0)
        scanner = ClamAVScanner(host="127.0.0.1", port=slow_port, timeout_seconds=0.2)
        res = scan_uploaded_bytes(b"data", settings, scanner=scanner)
        assert res.status == "quarantined"
        assert res.detail == "clamav_timeout"
    finally:
        slow_srv.shutdown()
        slow_srv.server_close()

    # 3. Invalid / corrupt response -> quarantined
    class _BadHandler(socketserver.BaseRequestHandler):
        def handle(self) -> None:
            _read_instream_payload(self.request)
            self.request.sendall(b"CORRUPT_PROTOCOL_ERROR\x00")

    bad_srv, bad_port = _run_clamd_socket_fixture(_BadHandler)
    try:
        settings = Settings(_env_file=None, app_env="development", malware_scan_policy="quarantine_if_unavailable", clamav_host="127.0.0.1", clamav_port=bad_port)
        scanner = ClamAVScanner(host="127.0.0.1", port=bad_port, timeout_seconds=1.0)
        res = scan_uploaded_bytes(b"data", settings, scanner=scanner)
        assert res.status == "quarantined"
        assert res.detail.startswith("clamav_error:")
    finally:
        bad_srv.shutdown()
        bad_srv.server_close()


def test_real_clamav_scanner_unreachable_yields_quarantined() -> None:
    settings = Settings(
        _env_file=None,
        app_env="development",
        malware_scan_policy="quarantine_if_unavailable",
        clamav_host="127.0.0.1",
        clamav_port=39999,
        clamav_timeout_seconds=1.0,
    )
    scanner = ClamAVScanner(host="127.0.0.1", port=39999, timeout_seconds=1.0)
    ping = scanner.ping()
    assert ping["status"] == "unavailable"

    result = scan_uploaded_bytes(b"hello world", settings, scanner=scanner)
    assert result.status == "quarantined"
    assert result.detail.startswith("clamav_unavailable:")


def test_local_private_storage_rejects_traversal_and_writes_0600(tmp_path) -> None:
    storage = LocalPrivateStorage(tmp_path / "vault")
    assert stat.S_IMODE(storage.root.stat().st_mode) == 0o700
    storage.put_bytes("org/doc/ver/file.bin", b"secret")
    saved = storage.root / "org/doc/ver/file.bin"
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    with pytest.raises(ValidationRejectedError):
        validate_storage_key("../escape.bin")
    with pytest.raises(ValidationRejectedError):
        storage.put_bytes("/abs/path.bin", b"data")
    with pytest.raises(ValidationRejectedError):
        storage.put_bytes("org/../../escape.bin", b"data")


def test_group_acl_and_health_readiness_endpoints(test_env) -> None:
    app, _, _, world = test_env
    eng1, eng1_csrf = login_as(app, "eng1@acme.com")
    hr1, _ = login_as(app, "hr1@acme.com")
    admin, admin_csrf = login_as(app, "admin@acme.com")

    # Health endpoints
    live = admin.get("/api/v1/health/live")
    assert live.status_code == 200
    assert live.json()["status"] == "ok"

    ready = admin.get("/api/v1/health/ready")
    assert ready.status_code == 200
    body = ready.json()
    assert body["components"]["database"]["status"] == "ok"
    assert body["components"]["storage"]["status"] == "ok"
    assert body["components"]["ai_provider"]["embedding_model"] == "bge-m3"
    assert body["components"]["ai_provider"]["chat_model"] == "qwen3.5:4b"
    assert body["components"]["ai_provider"]["external_ai_enabled"] is False

    # Restricted document shared via group (hr1 is in world.shared_group)
    up = eng1.post(
        "/api/v1/documents",
        data={"classification_level": "restricted"},
        files={"file": ("board_minutes.txt", b"Board approved Q4 budget.", "text/plain")},
        headers={"X-CSRF-Token": eng1_csrf},
    )
    assert up.status_code == 201
    doc_id = up.json()["id"]

    assert hr1.get(f"/api/v1/documents/{doc_id}").status_code == 403

    grant = eng1.post(
        f"/api/v1/documents/{doc_id}/policies",
        json={"principal_type": "group", "principal_id": str(world.shared_group.id), "permission": "read"},
        headers={"X-CSRF-Token": eng1_csrf},
    )
    assert grant.status_code == 201
    assert hr1.get(f"/api/v1/documents/{doc_id}").status_code == 200

    # Department creation by system_admin
    dept_res = admin.post(
        "/api/v1/admin/departments",
        json={"name": "Finance", "code": "FIN"},
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert dept_res.status_code == 201


def test_oversized_image_dimensions_and_spoofed_png_rejected(test_env) -> None:
    app, settings, _, _ = test_env
    settings.max_image_pixels = 100
    client, csrf = login_as(app, "eng1@acme.com")

    img = Image.new("RGB", (20, 20), color=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")

    res = client.post(
        "/api/v1/documents",
        files={"file": ("too_many_pixels.png", buf.getvalue(), "image/png")},
        headers={"X-CSRF-Token": csrf},
    )
    assert res.status_code == 422

    res_spoof = client.post(
        "/api/v1/documents",
        files={"file": ("fake.png", b"not a png", "image/png")},
        headers={"X-CSRF-Token": csrf},
    )
    assert res_spoof.status_code == 415


def test_cli_bootstrap_admin_creates_org_dept_and_admin(tmp_path, monkeypatch) -> None:
    import os
    import subprocess
    from pathlib import Path

    backend_dir = Path(__file__).resolve().parents[1]
    db_path = tmp_path / "cli_boot.db"
    env = {
        **os.environ,
        "APP_ENV": "test",
        "DATABASE_URL": f"sqlite+pysqlite:///{db_path}",
        "BOOTSTRAP_ADMIN_PASSWORD": "BootstrapAdminPassword123!",
    }
    subprocess.run(
        [str(backend_dir / ".venv" / "bin" / "alembic"), "upgrade", "head"],
        cwd=str(backend_dir),
        env=env,
        check=True,
    )
    proc = subprocess.run(
        [
            str(backend_dir / ".venv" / "bin" / "python"),
            "-m",
            "app.cli",
            "bootstrap-admin",
            "--email",
            "root@enterprise.local",
            "--password-stdin",
        ],
        cwd=str(backend_dir),
        env=env,
        input="BootstrapAdminPassword123!\n",
        capture_output=True,
        text=True,
        check=True,
    )
    assert "system_admin 'root@enterprise.local'" in proc.stdout

