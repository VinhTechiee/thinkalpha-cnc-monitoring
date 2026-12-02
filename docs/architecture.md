# Kiến trúc Edge-to-Cloud v2

Thiết kế dựa trên luồng mô tả trong yêu cầu. Cần đối chiếu với sơ đồ gốc khi có file. Ranh giới bàn giao bắt đầu tại file xuất của DAQ. Lắp đặt cảm biến, điều hòa tín hiệu và cấu hình thu nhận thuộc phía DAQ.

## Phạm vi Phase 1

- Giữ Data Contract v1 và hai đường ingest Python 3.13. S3 → SQS → raw Lambda → DynamoDB kiểm block, hash và timing trong block. Raw kiểm giới hạn số DynamoDB trước khi nhận lease. `COMPLETE` xác nhận block đã kiểm tra. Đối soát giữa block và artifact DSP thuộc giai đoạn tiếp theo.
- MQTT mTLS → IoT Rules → telemetry Lambda → DynamoDB lưu telemetry và trạng thái. IoT Rules lấy topic và timestamp từ broker. Heartbeat sai lệch tương lai bị từ chối dựa vào thời điểm nhận. Retry dùng bản ghi gốc. DynamoDB TTL áp dụng cho event mới, giữ `STATUS` và lịch sử cũ chưa có TTL.
- EventBridge gọi health Lambda theo lịch để kiểm tra `cnc-01` theo mặc định. Đánh giá dùng tuổi từ cả thời điểm phát và nhận, xử lý Last Will, và chờ đủ ngưỡng đối với máy chưa có heartbeat. Trạng thái DynamoDB hỗ trợ lease, ID cảnh báo ổn định khi retry và cooldown giữa đợt mất kết nối. SNS Standard có thể giao trùng nếu publish thành công trước khi ghi xong trạng thái.
- CloudWatch giám sát lỗi Lambda, tuổi queue raw và số bản tin ở hai queue lỗi. IoT Rule error action và Lambda async failure destination cùng đưa lỗi vào queue mã hóa riêng. SNS mã hóa bằng KMS phục vụ cảnh báo vận hành. Cảnh báo quá trình gia công cần thuật toán và ngưỡng thực nghiệm đã duyệt.
- Cấu hình edge, DAQ, thí nghiệm và feature có JSON Schema và ví dụ có phiên bản. Giữ `synthetic-v1`. Ba ứng viên GSV-8DS ở 500, 1.000 và 12.000 Hz đều tắt. Thông tin hiệu chuẩn, dải đo và dung sai phần cứng chờ xác nhận. Hàm TPF dùng rpm × số răng / 60. [Cấu hình edge](../edge/config/README.md)

Group 1 cung cấp hiệu chuẩn và độ chính xác lực. Group 2 cung cấp thuật toán DSP và dự đoán mòn đã kiểm chứng. Group 3 cung cấp cấu hình và chất lượng dữ liệu rung và nhiệt độ. Group 4 tích hợp hệ thống, xác minh đồng bộ và đo độ trễ, mất mẫu và độ ổn định. Hệ thống dùng cho nghiên cứu và giám sát. Điều khiển an toàn CNC vẫn do hệ thống an toàn của máy đảm nhiệm.

Xem [tham số Phase 1](PARAMETERS_V2.md), [quy trình triển khai](DEPLOYMENT_V2.md) và [kế hoạch đo](BENCHMARK_PLAN.md).

## Edge Siemens dự kiến

1. Adapter đọc thư mục export theo quy ước đổi tên nguyên tử hoặc tín hiệu hoàn tất của DAQ. Sao chép file gốc vào kho cục bộ, kiểm tra kích thước và hash, rồi ghi nhận vào SQLite. Quét lại khi khởi động để phục hồi file đã lưu nhưng chưa có bản ghi. Nếu định dạng export khác CSV chuẩn, giữ nguyên file gốc cục bộ và sinh CSV chuẩn chứa mẫu chưa qua lọc, kèm truy vết nguồn cục bộ.
2. Chụp metadata thí nghiệm khi bắt đầu stream. Kiểm tra schema, đồng hồ, số thứ tự, đơn vị và cấu hình hiệu chuẩn. File lỗi vào quarantine với lý do. Khi có discontinuity, gắn cờ và reset trạng thái bộ lọc. Nhóm khác nhịp lấy mẫu đi theo stream riêng.
3. DSP chạy trên bản đọc. Cấu hình có phiên bản định nghĩa lọc theo kênh, cửa sổ, overlap, RMS, peak, độ lệch chuẩn và band energy. Chỉ tính band energy khi nhịp và độ dài cửa sổ hợp lệ. Phiên bản tham số và pipeline đi cùng mỗi kết quả. Edge gửi feature nhanh cho giám sát, cloud tính feature đã xác minh từ block thô. Hai nguồn hiển thị riêng.
4. Spool dùng SQLite và file bền vững với trạng thái READY → RAW_UPLOADED → MANIFEST_UPLOADED. Dùng hàng đợi outbox MQTT riêng, xác nhận QoS 1 và retry exponential backoff có jitter. Giới hạn worker, dung lượng spool và băng thông tải lại. Khi đĩa gần đầy, cảnh báo tại LAN và giữ các block chưa xác nhận. Khi cạn dung lượng, đánh dấu gián đoạn, dừng nhập an toàn và để file tại nguồn nếu còn khả năng giữ. Dung lượng tối thiểu bằng tốc độ sinh byte đỉnh nhân thời gian offline thiết kế, cộng bản gốc, workspace và dự phòng.
5. Dashboard LAN đọc snapshot, biểu đồ feature và queue từ API cục bộ. Bundle tài nguyên tại máy, bind loopback hoặc LAN được phép, dùng xác thực cục bộ khi mở cho LAN. Chạy service cùng hệ điều hành Siemens, phục hồi sau mất điện và không cần Internet để xem.
6. Giao diện AI cục bộ nhận window/feature có timestamp, channel mask, quality flags và phiên bản cấu hình. Output dự kiến gồm model_version, thời điểm, quality và tool_wear hoặc process_state tùy tác vụ. Adapter mặc định tắt. Dữ liệu nhãn wear cần đo độc lập, dữ liệu state cần đồng bộ sự kiện máy. Chỉ tích hợp model khi đã đánh giá trên thí nghiệm và dao tách riêng.

## AWS Sydney và phần mở rộng dự kiến

- AWS IoT Core nhận MQTT mTLS. Mỗi máy cần X.509 riêng, khóa bảo vệ tại edge, hỗ trợ xoay và thu hồi. IoT Rules gọi Lambda ingest với topic và thời điểm nhận. Luồng SNS vận hành dùng CloudWatch và health Lambda. Cấu hình Thing, chứng chỉ và IoT Policy thuộc khâu provision thiết bị.
- Uploader dùng IoT Core Credentials Provider và role alias, tái sử dụng chứng chỉ thiết bị để lấy credentials ngắn hạn qua HTTPS. Dùng SigV4 PUT theo namespace của Thing, gửi checksum SHA-256 base64 để S3 kiểm dữ liệu và If-None-Match: * để ngăn ghi đè. Cấu hình bucket bắt buộc điều kiện ghi và chặn xóa đối với runtime. Khi 412, kiểm tra metadata checksum và độ dài của đối tượng đã tồn tại trước khi tiếp tục. Khi không khớp, giữ file và cảnh báo xung đột. Ghi raw trước, manifest sau. Dùng single PUT với giới hạn block kiểm thử được.
- Bucket dữ liệu private, chặn public access, mã hóa mặc định và bật versioning. Quy tắc không ghi đè và phân quyền tạo tính bất biến vận hành. Chốt retention và yêu cầu WORM/Object Lock trước triển khai. Prefix manifests/v1/ với hậu tố .json phát ObjectCreated vào SQS Standard, có DLQ. Lambda worker tải manifest và raw, kiểm tra namespace/key, byte length, SHA256, metadata và CSV trước DSP. SQS dùng partial batch failure và visibility timeout phù hợp với Lambda. Xử lý lỗi dữ liệu cố định thành REJECTED có mã lỗi, retry lỗi tạm thời.
- DynamoDB dùng bảng metadata với PK MACHINE#{machine_id}, SK STATUS hoặc EXP#{experiment_id}. Bảng block có PK theo bộ máy/thí nghiệm/stream và SK số block. Acquire lease bằng conditional write, có expiry và token chống worker cũ commit. Worker ghi artifact processed theo key xác định từ block, checksum và phiên bản pipeline với conditional PUT, rồi transaction ghi feature/index và đánh dấu COMPLETE khi token còn hợp lệ. Retry có thể tái dùng artifact đã xác minh nếu lần trước dừng sau PUT. Cùng block nhưng khác checksum là xung đột. Feature lưu dạng item có giới hạn kích thước, file lớn nằm ở processed/. Chỉ API trả artifact đã COMPLETE. Đối soát manifest chưa có trạng thái cuối và replay DLQ có kiểm soát.
- API Gateway HTTP API xác thực JWT từ IdP được phê duyệt, Lambda đọc theo quyền máy của người dùng. Endpoints GET /machines, /machines/{id}/status, /machines/{id}/experiments và /machines/{id}/features?from=…&to=… có phân trang. Dùng index theo máy/thí nghiệm/thời gian cho truy vấn feature. Dashboard tĩnh đặt trong bucket riêng, CloudFront OAC đọc qua S3 REST origin. Bucket private, dashboard gọi API qua HTTPS với CORS giới hạn origin. Raw mặc định không lộ qua dashboard.
- CloudWatch theo dõi queue age, DLQ, lỗi validation, checksum, Lambda throttles, block lag, heartbeat stale, đĩa thấp và API 5xx. Log có block ID, machine ID, mã lỗi và correlation ID. Đặt retention cho log, giới hạn dimensions và không log mẫu hoặc thông tin xác thực. Alarm gửi SNS, xác nhận subscription trước nghiệm thu.

## Giao diện cho các giai đoạn sau

| Dịch vụ | Giao diện dự kiến |
|---|---|
| IoT Device Shadow | `reported` cho phiên bản cấu hình, tình trạng spool và sức khỏe agent. `desired` dành cho cấu hình giám sát đã duyệt. Log S3 và lịch sử sự kiện vẫn là nguồn dữ liệu thí nghiệm. |
| IoT Credentials Provider | Chứng chỉ thiết bị đổi lấy thông tin xác thực ngắn hạn qua role alias. Phạm vi ghi giới hạn theo tên Thing và hai prefix v1. |
| API Gateway HTTP/REST và Cognito | API đọc trạng thái và feature theo máy. JWT từ Cognito hoặc IdP được duyệt, phân quyền máy tại API, phân trang và thời gian UTC. |
| WebSocket API và dashboard từ xa | Kênh tùy chọn cho cập nhật trạng thái khi polling chưa đáp ứng mục tiêu độ trễ. Web tĩnh private sau CloudFront OAC khi cần. |
| S3 và Athena | Phân tích offline trên dataset có schema, partition theo thí nghiệm, stream và thời gian. Tách dữ liệu đã xác minh khỏi CSV thô. Giới hạn byte scan và quyền đọc dữ liệu. |

Các dịch vụ trong bảng là thiết kế để tích hợp sau khi có nhu cầu và số liệu chi phí. Phase 1 chưa provision các dịch vụ này.

Nguồn: [IoT role alias](https://docs.aws.amazon.com/iot/latest/developerguide/authorizing-direct-aws.html), [S3 conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html), [S3 Event Notifications](https://docs.aws.amazon.com/AmazonS3/latest/userguide/EventNotifications.html), [CloudFront OAC](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-s3.html).

## IAM và tên dự kiến

Dùng thinkalpha-{env}-{component}, env dev hoặc prod. Bucket thêm project AWS ID và ap-southeast-2 để phân biệt, ví dụ thinkalpha-dev-data-{project-id}-ap-southeast-2 và thinkalpha-dev-web-{project-id}-ap-southeast-2. Things dùng machine_id riêng từng môi trường để topic và client ID khớp. SQS block-events/block-dlq, SNS alarms, Lambda process-block/ingest-mqtt/dashboard-api, DynamoDB metadata/blocks/features và IoT role alias edge-upload dùng tiền tố môi trường.

| Principal | Phạm vi |
|---|---|
| IoT certificate policy | Connect đúng client ID, Publish ba topic máy, AssumeRoleWithCertificate đúng alias |
| Edge upload IAM role | Trust credentials.iot.amazonaws.com giới hạn SourceArn đúng alias và SourceAccount dự án. PutObject và GetObject phục vụ HEAD trên hai prefix raw/manifest của máy theo credentials-iot:ThingName. Không cấp ListBucket hoặc DeleteObject |
| Block worker role | SQS receive/delete/attributes trên queue, GetObject đúng prefix ingest, PutObject và kiểm tra artifact tại processed, quyền DynamoDB giới hạn bảng và thao tác cần dùng, log group riêng |
| MQTT ingest role | DynamoDB read/write trong hai bảng ingest, gửi lỗi bất đồng bộ vào queue lỗi, log group riêng. Lambda resource policy giới hạn invoke đúng IoT Rule ARN và dự án |
| Health role | DynamoDB đọc trạng thái và ghi khóa `OPERATIONAL_HEALTH`, gửi SNS vào topic vận hành, KMS qua SNS và ghi lỗi vào queue lỗi |
| Dashboard API role | DynamoDB GetItem/Query trên bảng và index phục vụ API, log group riêng. Quyền người dùng theo machine_id kiểm trong API |
| Deploy role | Được cấp riêng sau phê duyệt. PassRole giới hạn các role dịch vụ ThinkAlpha và service tương ứng |

Queue policy giới hạn S3 SourceArn và SourceAccount. Bucket web chỉ cho CloudFront service principal đọc với SourceArn distribution. Tách runtime khỏi quyền quản trị retention.

## Ước tính từ Week 45

Kịch bản cũ dưới đây dùng block 60 giây và telemetry 10 giây. Ví dụ edge v2 dùng block 10 giây và telemetry 1 giây. Kiểm ngân sách phát triển 10 USD/tháng theo [kịch bản Phase 1](PARAMETERS_V2.md#development-budget).

Ví dụ 1 máy, nhóm đồng bộ 1 kHz, 100 byte/dòng, 8 giờ/ngày trong 22 ngày/tháng. Raw khoảng 63 GB/tháng, 10.560 block với block 60 giây, khoảng 31.680 PUT nếu có một artifact/block. Duy trì raw 30 ngày khoảng 63 GB ở trạng thái ổn định. Telemetry mỗi 10 giây trong ca và heartbeat mỗi phút 24/7 cho khoảng 107.000 message/tháng, chưa gồm alerts. Giả định worker 1 GiB chạy 2 giây/block cho khoảng 21.120 GiB-giây. Dashboard giả định 50.000 API requests, 1 GB egress và khoảng 1 GB log/tháng.

Dự trù **5–15 USD/tháng** cho kịch bản thử nghiệm trên, trước thuế và credit. S3 lưu trữ và request khoảng 2–4 USD, IoT/SQS/Lambda/DynamoDB/API Gateway khoảng 1–3 USD, CloudWatch/SNS/CloudFront và phần biến động khoảng 2–8 USD. Đây là dự trù theo bậc độ lớn, cần nhập lưu lượng thật vào AWS Pricing Calculator cho Sydney trước khi duyệt. Nếu raw tăng lên 10 kHz với các giả định khác giữ nguyên, khoảng 634 GB raw/tháng. Với 90 ngày retention ở mức đó, riêng raw gần 1,9 TB. Tính lại theo nhịp từng nhóm kênh, kích thước file thực, retention, thời gian Lambda đo được và số người xem.

Nguồn: [AWS Pricing Calculator](https://calculator.aws/), [S3](https://aws.amazon.com/s3/pricing/), [IoT Core](https://aws.amazon.com/iot-core/pricing/), [Lambda](https://aws.amazon.com/lambda/pricing/), [CloudWatch](https://aws.amazon.com/cloudwatch/pricing/).

## Phân công và phụ thuộc

| Có thể làm cục bộ | Cần Siemens/DAQ thật |
|---|---|
| Parser và validator với fixture, generator đa nhịp, metadata, DSP và AI adapter tắt | Chốt model Siemens, OS/phiên bản, kiến trúc CPU, RAM, đĩa trống, quyền chạy service và nơi lưu khóa |
| Spool, mô phỏng MQTT/S3, test mất mạng, duplicate, out-of-order, corrupt, process kill giữa hai PUT và đầy đĩa | Nhận mẫu export hoàn chỉnh, cơ chế báo file đã đóng, quyền đọc thư mục, quy tắc rollover, encoding và định dạng |
| Dashboard offline và mock API, kiểm phân quyền máy, hợp đồng và chuẩn bị IaC | Đo nhịp từng kênh, đồng bộ timestamp DAQ/Siemens, nguồn sequence, jitter/gap, calibration, đơn vị acoustic và nhiệt độ |
| Benchmark block với fixture, đo queue drain và đặt giới hạn tài nguyên | Chốt cách lấy metadata thí nghiệm, ID dao và máy, cửa sổ bảo trì, DNS/NTP, proxy, firewall outbound TLS, thời lượng mất mạng và lưu giữ raw |

Trước triển khai: chạy STS với profile thinkalpha, đối chiếu dự án và selected Region trong AWS Settings > View all projects > Overview > Additional Info > Region. Kiểm gói bằng aws freetier get-account-plan-state và xem spend status tại AWS Settings > Billing. Kiểm khả dụng dịch vụ/quyền dự án, chốt IdP, retention, mục tiêu phục hồi, người nhận SNS và phê duyệt triển khai. ap-southeast-2 là Region dự kiến cho tài nguyên Regional. us-east-1 chỉ là Region Toolkit đã nêu. CloudFront là dịch vụ toàn cầu. Chưa chạy thao tác tạo hoặc xóa tài nguyên.
