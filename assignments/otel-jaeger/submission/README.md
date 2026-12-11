# Observability cho AI agent với OpenTelemetry + Jaeger

## Chạy bài lab

Từ thư mục gốc của repo, chạy các lệnh sau với Docker và Compose v2.

```sh
cd assignments/otel-jaeger/submission
docker compose up -d --build
docker compose ps
```

Agent phục vụ tại http://localhost:8000, Jaeger tại http://localhost:16686 và Prometheus tại http://localhost:9090. Kiểm tra `GET /health` của agent trước khi gửi tải. Weather tool và Collector chỉ mở cổng trong mạng Compose.

```sh
curl -fsS http://localhost:8000/health
curl -sS -i http://localhost:8000/chat -H 'Content-Type: application/json' \
  -d '{"query":"Thời tiết hôm nay thế nào?","fault":null}'
```

Trên PowerShell, có thể thay lệnh POST bằng `Invoke-RestMethod -Method Post -Uri http://localhost:8000/chat -ContentType application/json -Body '{"query":"Thoi tiet hom nay?","fault":null}'`.

## Kiến trúc

```text
Request
Client --HTTP POST /chat--> Agent --HTTP POST /weather--> Weather tool
                              |
                              +--> Mock LLM trong tiến trình
               W3C traceparent truyền qua hai chặng HTTP

Telemetry
Agent + Weather tool --OTLP/HTTP--> OTel Collector
                                      |--OTLP/gRPC--> Jaeger (trace)
                                      +--spanmetrics--> /metrics
Prometheus --scrape--> /metrics
Jaeger Monitor --PromQL--> Prometheus
```

OTel SDK đọc tên service, endpoint và sampler từ các biến `OTEL_*` do Compose thiết lập. Hai service dùng sampler parent-based và propagator W3C. Mỗi lần gọi HTTP tới weather tool có một CLIENT span của agent và một SERVER span tương ứng của tool. Span LLM chỉ lưu metadata và số token mô phỏng bằng số từ. Nội dung câu hỏi, câu trả lời và request body không được lưu trong telemetry.

| `fault` | HTTP của agent | Dấu hiệu trong trace |
|---|---:|---|
| `null` | 200 | Hai service chung trace, có span `chat demo-model` |
| `tool_error` | 503 | Ba lần gọi, cả ba lần tool trả 500. Hai span retry có `http.request.resend_count` bằng 1 và 2 |
| `tool_timeout` | 504 | CLIENT span kết thúc sau khoảng 600 ms với exception. SERVER span phía tool có thể hoàn tất muộn hơn |
| `llm_error` | 502 | Tool thành công, span LLM có ERROR và exception event |

Retry chỉ áp dụng cho HTTP 5xx, tối đa hai lần sau lần đầu, dùng exponential backoff với full jitter và trần thời gian chờ.

## Chạy bộ chấm và xem Jaeger

Từ thư mục `submission/`:

```sh
cd ..
python check_assignment.py
```

Bộ chấm tạo lưu lượng bình thường và lỗi, kiểm tra W3C propagation, metadata, PII và các API của Jaeger/Prometheus. Đợi Collector flush và Prometheus scrape trước khi mở **Monitor → ai-agent-service**. Nếu biểu đồ thưa, chạy bộ chấm thêm một lần sau vài chục giây và chọn khoảng thời gian gần nhất.

Lượt tự kiểm trên Docker Desktop đạt **67/67 điểm tự động** và **10/10 điểm gợi ý**. 23 điểm chấm tay do giảng viên xác nhận.

Trace lưu trong bộ nhớ Jaeger của phiên chạy. Xem trace trong **Search**, hoặc mở đường dẫn theo trace ID từ script chấm.

## Ảnh chụp

**Trace bình thường** có agent, weather tool và mock LLM.

![Trace HTTP xuyên hai service](screenshots/trace-normal.png)

**Trace lỗi** cho thấy ba lần gọi tool và trạng thái ERROR.

![Trace tool_error và các lần retry](screenshots/trace-error.png)

**Monitor** hiển thị request rate, error rate và latency của agent sau khi tạo lỗi.

![Jaeger Monitor với lưu lượng mô phỏng](screenshots/monitor.png)

Tắt lab từ thư mục `submission/` bằng `docker compose down`.
