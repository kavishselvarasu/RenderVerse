import io
import zipfile
from fastapi.testclient import TestClient
from main import app

client = TestClient(app)

def test_security_headers_present():
    response = client.get("/docs")
    assert response.headers.get("X-Content-Type-Options") == "nosniff"
    assert response.headers.get("X-Frame-Options") == "DENY"

def test_block_engine_code_injection():
    fake_blend = io.BytesIO(b"BLENDER-v300")
    response = client.post(
        "/render",
        data={
            "client_id": "validclient123",
            "engine": "CYCLES'\nimport os; os.system('calc')#",
            "samples": 16,
            "start_frame": 1,
            "end_frame": 1,
            "output_format": "ZIP",
        },
        files={"file": ("scene.blend", fake_blend, "application/octet-stream")},
    )
    assert response.status_code == 400
    assert "Invalid render engine" in response.json()["error"]

def test_block_invalid_file_extension():
    malicious_exe = io.BytesIO(b"MZ...")
    response = client.post(
        "/render",
        data={"client_id": "validclient123", "engine": "CYCLES"},
        files={"file": ("exploit.exe", malicious_exe, "application/octet-stream")},
    )
    assert response.status_code == 400

def test_block_zip_slip_traversal():
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w") as zf:
        zf.writestr("../../escaped.blend", b"malicious content")
    zip_buffer.seek(0)

    response = client.post(
        "/render",
        data={"client_id": "validclient123", "engine": "CYCLES"},
        files={"file": ("payload.zip", zip_buffer, "application/zip")},
    )
    assert response.status_code == 400
    assert "traversal" in response.json()["error"].lower()