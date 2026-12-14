# Voice IoT Backend (`voice-iot-backend`)

Backend **FastAPI + MQTT + Voice AI** cho đồ án NT532 — Hệ thống IoT tương tác bằng giọng nói đa ngôn ngữ (**Việt – Anh – Nhật**).

## Chức năng chính

- **Web Dashboard & Real-time (`/` & `WS /ws/updates`)**: Đăng ký/đăng nhập (SQLite PBKDF2), tải/ghi âm WAV, xem kết quả nhận diện realtime và lịch sử phiên.
- **Voice AI Server**: Nhận diện ngôn ngữ bằng **2D Log-Mel CNN** (`models/language_cnn_model.pt`), chép lời với **Faster-Whisper** (`tiny`/`base`/`small`), phân tích ý định đa ngôn ngữ (`vi`, `en`, `ja`) và dịch tùy chọn qua **Gemini API**.
- **REST API chính**:
  - Auth: `POST /api/auth/{register,login,logout}`, `GET /api/auth/me`
  - Voice: `POST /api/voice/{command,text,results}`, `GET /api/voice/logs`
  - IoT & Health: `GET /api/health`, `/api/telemetry/*`, `/api/devices/*`, `/api/rules`, `/api/benchmarks`
- **MQTT & Lưu trữ**: Giao tiếp Mosquitto (`smartroom/<device_id>/...`), lưu dữ liệu/tài khoản trên **SQLite** và đồng bộ audio tùy chọn lên **Firebase**.

## Chạy nhanh

### 1. Docker Compose (kèm Mosquitto)
```powershell
Copy-Item .env.example .env
docker compose up --build
```
- API & Web Dashboard: `http://localhost:8000` (Swagger: `/docs`)
- MQTT Broker: `localhost:1883`

### 2. Local Dev & Test
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```
Chạy kiểm thử:
```powershell
python -m pytest -q tests/test_api.py tests/test_auth_web.py tests/test_intent_parser.py tests/test_stt_concurrency.py
```

### 3. Triển khai & CI
- **Kubernetes (k0s + AWS ALB)**: Xem chi tiết tại [k8s/README-k0s.md](k8s/README-k0s.md).
- **CI (GitHub Actions)**: Tự động chạy kiểm tra cú pháp, unit test và build/push image `linux/amd64` lên Docker Hub tại [.github/workflows/ci.yml](.github/workflows/ci.yml).
