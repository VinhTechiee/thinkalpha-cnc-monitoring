# ThinkAlpha

Giám sát quá trình phay CNC từ dữ liệu DAQ xuất ra. Phase 1 của Kiến trúc v2 bổ sung kiểm tra ingest, giám sát vận hành và cấu hình edge có phiên bản.

- [Kiến trúc và kế hoạch](docs/architecture.md)
- [Bàn giao Phase 1](docs/HANDOFF_V2.md)
- [Tham số AWS](docs/PARAMETERS_V2.md)
- [Triển khai có phê duyệt](docs/DEPLOYMENT_V2.md)
- [Kế hoạch benchmark](docs/BENCHMARK_PLAN.md)
- [Hợp đồng dữ liệu v1](contracts/v1/README.md)
- [CSV giả lập](tests/fixtures/block.csv)
- [Manifest giả lập](tests/fixtures/manifest.json)

| Thư mục | Phạm vi |
|---|---|
| edge | JSON Schema, ví dụ cấu hình và helper metadata thí nghiệm. Adapter và spool thuộc phase sau. |
| cloud | Lambda xử lý block, tiếp nhận telemetry và định kỳ kiểm tra heartbeat. |
| dashboard | Khung cho dashboard từ xa và giao diện offline. |
| infra | SAM cho ingest và giám sát vận hành. |
| contracts/v1 | Hợp đồng có phiên bản dùng chung |
| tests/fixtures | Dữ liệu giả lập để kiểm tra hợp đồng |

Dữ liệu thí nghiệm thật, khóa riêng thiết bị và credentials AWS cần được lưu ngoài Git.

## Môi trường Python và kiểm thử

Cài Python 3.13 và AWS SAM CLI. Từ thư mục gốc, chạy trong PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r cloud/requirements.txt
python -m pip install -r edge/config/requirements-test.txt
$env:PYTHONPATH = (Resolve-Path cloud).Path
python -m unittest discover -s tests -v
```

Unit test dùng fixture v1 và adapter giả lập. Kiểm thử JSON Schema dùng `jsonschema`. Bộ test Node.js cũ chạy bằng `node --test tests/cloud.test.js` để đối chiếu hành vi.

## Cách đọc mã Python

| Hàm hoặc lớp | Trách nhiệm |
|---|---|
| `validate_manifest()`, `validate_csv()` | Đối chiếu schema, namespace S3, cấu hình DAQ, SHA-256 của đúng byte gốc, số dòng và tính liên tục trong block. |
| `timestamp_ns()` | Đọc UTC thành số nguyên nano giây để so sánh chính xác các mẫu cách nhau dưới một micro giây. |
| `RawProcessor.handle()` | Duyệt bản tin SQS và trả về ID những bản tin cần retry. Manifest hợp lệ nhưng CSV sai được ghi `REJECTED`. `COMPLETE` xác nhận block đã qua kiểm tra. |
| `BlockTable.claim()`, `finish()`, `release()` | Dùng ghi có điều kiện và token để giữ lease theo block. Khi lease đã chuyển chủ, worker cũ không thể chốt kết quả. |
| `normalize()`, `TelemetryProcessor.handle()` | Đối chiếu máy với topic, chuẩn hóa telemetry/status, phát hiện event ID trùng và dùng bản ghi lịch sử ban đầu khi retry. |
| `EventTables.apply_status()` | So sánh khóa thời gian và sửa có điều kiện snapshot cũ xác định là bị lệch tương lai. LWT dùng thời điểm nhận đã lưu. |
| `lambda_handler()` | Điểm vào của mỗi Lambda. Khởi tạo và dùng lại adapter boto3 theo môi trường chạy. |

Raw worker đọc manifest tối đa 16 KiB và CSV tối đa 32 MiB. Cấu hình DAQ mặc định chỉ có `synthetic-v1`. Phase 1 triển khai SNS cảnh báo vận hành trong IaC. Trích xuất feature cloud và đối soát gap giữa các block thuộc phase sau.

## Kiểm tra và build SAM

```powershell
sam --version
sam validate --lint --template-file infra/template.yaml --region ap-southeast-2
sam build --template-file infra/template.yaml --build-dir .aws-sam/v2/build
```

Dùng `sam build --use-container --template-file infra/template.yaml` khi muốn build trong Docker. Template hiện chọn `python3.13`. Chỉ đổi sang `python3.14` sau khi xác nhận SAM CLI và môi trường build hỗ trợ, rồi chạy lại test và build.

Mỗi Lambda có execution role riêng. Queue raw Standard mã hóa SSE-SQS, mặc định visibility 360 giây, giữ 4 ngày và chuyển DLQ sau 5 lần nhận. Hai IoT Rule dùng wildcard theo hợp đồng v1. Chỉ dùng một stack ingest MQTT cho mỗi dự án AWS hoặc giới hạn rule theo danh sách máy đã duyệt trước khi chạy nhiều môi trường cùng dự án.

## Triển khai sau khi có phê duyệt

Theo [runbook Phase 1](docs/DEPLOYMENT_V2.md) để xác minh dự án và bucket, chuẩn bị change set mới, và kiểm tra thủ công trên console. Change set Week 45 đang chờ xem xét.
# thinkalpha-cnc-monitoring
