# Chạy Voice IoT bằng Docker và K3s

Nếu cluster của bạn dùng **k0s**, xem thêm [README-k0s.md](README-k0s.md); phần import image và storage không giống mặc định K3s.

Manifest này dành cho **demo trên mạng nội bộ tin cậy**: một backend FastAPI, một MQTT broker và hai PVC. Pi chạy `voice-iot-edge` riêng trên Raspberry Pi OS; app Flutter không chạy trong K3s. Không đưa các NodePort ra Internet: API và MQTT trong cấu hình này chưa có xác thực hoặc TLS.

## 1. Build image backend

Từ thư mục `voice-iot-backend`, xác nhận có `models/language_cnn_model.pt` rồi chạy:

```sh
docker build -t voice-iot-backend:local .
```

File mô hình CNN được đưa vào image; nó nằm trong `models/` bị Git bỏ qua, nên cần tự cung cấp khi clone dự án. Dockerfile dùng Python 3.11, PyTorch CPU và cài các thư viện xử lý voice. Faster-Whisper `small` được tải **lần đầu có request audio**, nên node cần Internet lúc đầu; sau đó cache nằm trên PVC `/app/data/huggingface`. `/api/health` chỉ cho biết cấu hình STT và CNN đã nạp, không chứng minh Whisper đã tải xong hoặc xử lý được audio. Để chạy offline, cần chuẩn bị cache model trước và kiểm thử audio thực tế.

Có thể kiểm thử image với tệp mẫu (PowerShell từ `voice-iot-backend`):

```powershell
$scriptFile = (Resolve-Path 'scripts\container_smoke.py').Path
$audioFile = (Resolve-Path '..\voice-iot-edge\test_audio\en_05_query_temp.wav').Path
docker run --rm -e PYTHONPATH=/app -e MQTT_ENABLED=false -e STT_BACKEND=faster_whisper -e WHISPER_MODEL_SIZE=tiny --mount "type=bind,source=$scriptFile,target=/fixture/smoke.py,readonly" --mount "type=bind,source=$audioFile,target=/fixture/audio.wav,readonly" voice-iot-backend:local python /fixture/smoke.py
```

Kiểm thử này dùng `tiny`, tải model nếu cần và ghi dữ liệu tạm trong container; cấu hình K3s mặc định dùng `small`.

Nếu K3s dùng containerd mặc định, image trong Docker **không tự xuất hiện trong K3s**. Với một node K3s Linux, có thể chuyển image như sau:

```sh
docker save -o voice-iot-backend.tar voice-iot-backend:local
# Nếu build trên máy khác, chép file tar sang node K3s trước.
sudo k3s ctr images import voice-iot-backend.tar
sudo k3s ctr images list | grep voice-iot-backend
```

Ngoài ra đẩy image lên registry mà node truy cập được và sửa `image` trong `backend.yaml`. Với nhiều node, mọi node có thể chạy pod đều phải có image hoặc truy cập được registry. Image phải phù hợp kiến trúc CPU của node; build image ARM64 riêng khi chạy backend trên node ARM64.

## 2. Tạo tài nguyên K3s

Chạy trên máy có quyền truy cập cluster, tại thư mục `voice-iot-backend`:

```sh
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/config.yaml
kubectl apply -f k8s/storage.yaml
kubectl apply -f k8s/mqtt.yaml
kubectl apply -f k8s/backend.yaml
kubectl -n voice-iot get pods,svc,pvc
kubectl -n voice-iot rollout status deployment/mosquitto
kubectl -n voice-iot rollout status deployment/voice-backend
kubectl -n voice-iot logs deployment/voice-backend
```

PVC dùng StorageClass mặc định, thường là `local-path` của K3s. Nếu cluster không có StorageClass mặc định, cấu hình storage trước; PVC `Pending` nghĩa là pod chưa sẵn sàng. SQLite dùng một replica và chiến lược `Recreate`; không tăng replica khi vẫn dùng SQLite/WebSocket trong bộ nhớ. Với `local-path`, dữ liệu gắn với node và không phải hệ thống lưu trữ HA. Sao lưu PVC trước khi thao tác xóa tài nguyên lưu trữ.

## 3. Kết nối và kiểm tra

- Backend: `http://<IP_NODE_K3S>:30090` (REST và `/ws/updates`). Trong app, nhập địa chỉ này ở Settings → Backend URL. Nếu emulator và K3s chạy trên cùng host, `10.0.2.2:30090` chỉ dùng được khi cổng NodePort thực sự truy cập được từ host.
- MQTT từ Pi: `<IP_NODE_K3S>:31883`; bên trong cluster backend dùng `mosquitto:1883`.
- NodePort phụ thuộc firewall, địa chỉ node và cấu hình mạng; bảo đảm thiết bị cùng mạng truy cập được.

```sh
curl http://<IP_NODE_K3S>:30090/api/health
curl -X POST http://<IP_NODE_K3S>:30090/api/voice/command \
  -F 'file=@sample.wav' -F 'device_id=room-01' \
  -F 'execute=false' -F 'source=demo'
```

Dùng WAV PCM 16-bit, 16 kHz, mono. `execute=false` tránh gửi lệnh điều khiển khi chỉ demo nhận dạng. Kiểm tra `cnn_model_loaded: true`, `mqtt_connected: true` và kết quả transcript. Kiểm tra cả WebSocket bằng app; kết quả audio đầu tiên có thể chậm do tải model. Chọn ngôn ngữ đích và cấu hình Gemini API key trong app nếu muốn demo dịch; Firebase mặc định tắt và cần credentials, database URL, quyền truy cập và cấu hình riêng trước khi bật.

Trên Pi, đặt trong `.env` của `voice-iot-edge`:

```dotenv
BACKEND_URL=http://<IP_NODE_K3S>:30090
MQTT_BROKER_HOST=<IP_NODE_K3S>
MQTT_BROKER_PORT=31883
DEVICE_ID=room-01
INFERENCE_MODE=edge
STT_BACKEND=faster_whisper
WEB_UI_ENABLED=true
```

Pi cần cài model và phụ thuộc Edge riêng theo `voice-iot-edge/README.md`. Từ laptop, có thể mở `http://<IP_PI>:5000` và chọn file WAV, hoặc gửi trực tiếp:

```sh
curl -X POST http://<IP_PI>:5000/api/edge/voice/upload \
  -F 'file=@sample.wav' -F 'mode=edge'
```

API Edge mặc định thực thi intent hợp lệ. Để chỉ nhận dạng, thêm `-F 'execute=false'` vào lệnh upload và dùng phiên bản Edge đã có `/api/edge/voice/capabilities`; xác nhận response có `executed: false`. Pi không cần microphone. App hiện chưa gửi file trực tiếp sang Pi; dùng web UI/API Pi từ laptop. Khi backend không kết nối được, kết quả Edge không tự gửi lại.

## 4. Phạm vi triển khai

Đây là cấu hình demo, không phải triển khai production: cần bổ sung xác thực/ủy quyền, TLS, MQTT credentials, secret management, giới hạn upload, backup, theo dõi và chiến lược lưu trữ/scale trước khi dùng ngoài mạng tin cậy. Không đặt Firebase service account hay Gemini key trong image hoặc ConfigMap. Không bật Firebase khi chưa cấu hình Secret và quyền truy cập tương ứng.
