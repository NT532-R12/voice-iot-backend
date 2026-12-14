# Triển khai demo Voice trên k0s

Các manifest Kubernetes trong thư mục này không phụ thuộc riêng K3s, nhưng k0s cần có StorageClass phù hợp để cấp hai PVC và image phải có trên các worker. Chưa có cluster/kubeconfig ở máy phát triển nên quy trình dưới đây **chưa được thử trên cluster của bạn**. NodePort/ALB, tài nguyên và quyền phụ thuộc cấu hình thực tế.

## 1. Kiểm tra cluster và image

Trên máy có kubeconfig của cluster (hoặc dùng `sudo k0s kubectl` trên controller theo cấu hình của bạn):

```sh
kubectl get nodes -o wide
kubectl get storageclass
```

Phải có node chạy được workload và StorageClass mặc định hoặc chỉnh `storageClassName` ở `storage.yaml` để trỏ tới storage đã chuẩn bị. Hai PVC dùng `ReadWriteOnce`, SQLite một replica, không tự tạo HA. `local-path` của K3s không được giả định tồn tại trong k0s. Xem [hướng dẫn storage k0s](https://docs.k0sproject.io/v1.29.8+k0s.0/storage/).

Build lại backend sau khi cập nhật mã:

```sh
docker build -t voice-iot-backend:local .
docker save -o voice-iot-backend.tar voice-iot-backend:local
```

Đặt image trong registry mà các worker truy cập được, hoặc import vào runtime của **từng worker có thể chạy pod**. Theo [tài liệu image bundles của k0s](https://docs.k0sproject.io/v1.34.7+k0s.0/airgap-install/), có thể chuyển bundle tới thư mục `images` dưới data-dir của worker (mặc định thường là `/var/lib/k0s/images`) để k0s import. Xác nhận image đã được import trên đúng worker và phù hợp kiến trúc CPU; nếu hệ thống dùng data-dir khác, dùng đường dẫn cấu hình thực tế. `imagePullPolicy: IfNotPresent` có thể dùng image cũ khi tái sử dụng cùng tag: nên dùng **tag mới** khi cập nhật và sửa `image` trong `backend.yaml` trước rollout.

## 2. Triển khai và kiểm tra

Từ `voice-iot-backend`:

```sh
kubectl apply -f k8s/namespace.yaml
kubectl apply -f k8s/config.yaml
kubectl apply -f k8s/storage.yaml
kubectl apply -f k8s/mqtt.yaml
kubectl apply -f k8s/backend.yaml
kubectl -n voice-iot get pods,svc,pvc -o wide
kubectl -n voice-iot rollout status deployment/mosquitto
kubectl -n voice-iot rollout status deployment/voice-backend
kubectl -n voice-iot logs deployment/voice-backend
```

Nếu PVC `Pending`, xử lý storage trước; nếu `ImagePullBackOff`, kiểm tra registry, tag và worker. Kiểm tra `http://<IP_NODE>:30090/api/health` từ laptop. Kiểm tra `cnn_model_loaded=true` và `mqtt_connected=true`, rồi gửi WAV `execute=false` theo [hướng dẫn K3s dùng chung](README.md). `/api/health` chưa đảm bảo Whisper đã nạp; request audio đầu tiên mới tải/nạp model `small` nếu chưa có cache.

## 3. NodePort, ALB và k6

NodePort backend là `30090`; MQTT TCP là `31883`. Manifest không tạo AWS ALB hay DNS tự động: nếu dùng ALB, cấu hình routing/target group phù hợp với cluster của bạn, HTTP health check `/api/health`, HTTPS và timeout cho request suy luận dài; kiểm thử WebSocket riêng. MQTT là TCP riêng và không mặc định đi qua HTTP ALB.

App dùng URL NodePort hoặc HTTPS ALB; Pi dùng backend URL tương ứng và MQTT host/port TCP riêng. Sau khi upload WAV thủ công thành công và app nhận được kết quả, chạy [k6](../../voice-iot-edge/benchmarks/k6/README.md) từ laptop với `MODE=server`, `TARGET_URL=https://<ALB_DNS>` hoặc `http://<NODE_IP>:30090`. Đo Pi bằng `MODE=edge` tới `http://<PI_IP>:5000` sau khi Pi đã cập nhật code.

Đây là cấu hình demo mạng tin cậy, chưa có xác thực/TLS nội bộ cho API/MQTT, chưa có chính sách backup và không phù hợp phơi trực tiếp ra Internet. Firebase và Gemini vẫn tắt/tùy chọn.
