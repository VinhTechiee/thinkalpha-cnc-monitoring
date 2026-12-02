# Hợp đồng ThinkAlpha v1

## CSV và manifest

UTF-8 không BOM, dấu phẩy, dấu chấm thập phân, header cố định theo fixture, giá trị đo hữu hạn. Timestamp UTC RFC 3339 với 9 chữ số thập phân, xử lý bằng số nguyên nanosecond để tránh mất độ chính xác. sample_seq bắt đầu từ 0, tăng 1 trong stream và không reset khi tiến trình khởi động lại. Timestamp tăng nghiêm ngặt trong stream. start_utc và end_utc là timestamp dòng đầu và dòng cuối, đều bao gồm. sample_count đếm dòng dữ liệu.

Một CSV thuộc một stream có chung cơ sở thời gian. Khi DAQ xuất các nhóm khác tốc độ, dùng stream riêng với header gồm sample_seq,timestamp_utc rồi tập con kênh theo thứ tự chuẩn. channel_units phải khớp chính xác với các kênh hiện diện. Không nội suy hoặc điền 0 trong dữ liệu thô. Tập kênh hợp lệ và dung sai timestamp so với nominal_sample_rate_hz lấy từ daq_config_id. Acoustic dùng V nếu xuất điện áp, dùng Pa khi đã hiệu chuẩn theo cấu hình DAQ được phê duyệt. Kiểm tra trùng, gap, sai đơn vị, sai kiểu và sai số đếm. Gap giữa block được đánh dấu chất lượng và đối chiếu khi block đến lệch thứ tự.

Manifest bắt buộc có các trường như fixture. schema_version là số nguyên 1. ID dùng chữ thường ASCII, số, dấu gạch ngang, dài 1–64 ký tự. Khóa block là bộ machine_id, experiment_id, stream_id, block_seq. Số thứ tự và số đếm là số nguyên an toàn JSON, không âm, với sample_count > 0. Tạo stream_id mới khi DAQ reset số thứ tự và không thể khôi phục offset. spindle_speed tính rpm, feed_rate tính mm/min, depth_of_cut và width_of_cut tính mm. raw_bytes và raw_sha256 là độ dài và 64 ký tự hex thường của đúng byte CSV gửi đi. Tính checksum trước PUT. Cloud tự dựng lại key từ tuple và kiểm tra khớp với key trong manifest, key của event và namespace của máy.

Raw tại raw/v1/{machine_id}/{experiment_id}/{stream_id}/{block_seq}.csv. Manifest tại manifests/v1/{machine_id}/{experiment_id}/{stream_id}/{block_seq}.json. block_seq trên key là số thập phân không có zero đầu. Chỉ ghi manifest sau khi raw được S3 xác nhận hoặc khi edge đã xác minh raw cũ khớp checksum và độ dài.

## MQTT

QoS 1, TLS xác thực hai chiều, client ID bằng machine_id. Mục tiêu tối đa 5 KiB/message. Cả ba loại có schema_version, event_id ổn định qua retry, machine_id và event_time_utc. Cloud so machine_id với topic, lưu received_at_utc riêng và dedupe theo machine_id + event_id. Status và alerts có queue riêng để telemetry tồn đọng không chặn heartbeat.

- thinkalpha/{machine_id}/telemetry
  - {"schema_version":1,"event_id":"t-0001","machine_id":"cnc-01","event_time_utc":"2026-11-09T01:00:01Z","experiment_id":"exp-001","stream_id":"sync-01","block_seq":0,"window_start_utc":"2026-11-09T01:00:00Z","window_end_utc":"2026-11-09T01:00:01Z","feature_config_id":"baseline-v1","features":{"Fx_rms":12.75},"quality_flags":[]}
  - Cửa sổ MQTT dùng cận cuối loại trừ. Tên và đơn vị feature nằm trong cấu hình phiên bản. Một feature không tính được bị bỏ khỏi features và có cờ tương ứng.
- thinkalpha/{machine_id}/status
  - {"schema_version":1,"event_id":"s-0001","machine_id":"cnc-01","event_time_utc":"2026-11-09T01:00:01Z","state":"online","backlog_blocks":0,"disk_free_bytes":1000000000,"agent_version":"0.1.0"}
  - Heartbeat 60 giây dự kiến. Dashboard đánh dấu stale sau ba chu kỳ thiếu heartbeat. LWT dùng state=offline và event_time_utc=null vì MQTT đặt payload trước khi mất kết nối. Cloud lấy thời điểm nhận cho LWT và lưu lịch sử. Heartbeat live cập nhật trạng thái hiện tại theo event_time_utc, dựa trên đồng hồ đã đồng bộ. Không phát lại heartbeat cũ như heartbeat live. Heartbeat sau reconnect xác lập trạng thái mới.
- thinkalpha/{machine_id}/alerts
  - {"schema_version":1,"event_id":"a-0001","machine_id":"cnc-01","event_time_utc":"2026-11-09T01:00:01Z","severity":"warning","code":"SPOOL_HIGH","context":{"backlog_blocks":500}}
  - severity thuộc info, warning, critical. Cloud định tuyến theo allowlist code và chống gửi lặp theo event_id. Đây là cảnh báo giám sát.
