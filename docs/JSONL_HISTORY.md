# Xuất lịch sử agent ra JSONL

Ngày 2026-11-03, `dream#2/dream`. JSONB đã có trong PostgreSQL (`agent_events.data`).
Gói này thêm xuất JSONL để xem/tra cứu/chuyển lịch sử theo task, intent hoặc session.
PostgreSQL vẫn là nguồn chính, checkpoint/resume giữ nguyên; không đổi coverage.

## Đối chiếu Weaver trước triển khai

Đọc Weaver checkout `d999b19c`: `server/task_llm.go` tạo transcript store ở thư mục
`transcripts`; `agent/worker.go` và `agent/chat.go` gắn Transcript/SessionID và gọi
Resume; `agent/capture.go` ghi activity riêng, ghép tool_use/tool_result bằng ToolUseID.
Weaver dùng Norma v0.4.3. Đó là conversation persistence của runtime, không chỉ export.

Dream thích ứng bằng export operator events có cấu trúc từ PG, giữ cả session,
model request/response, tool start/end/error và ID nguồn. Không khẳng định schema
JSONL của Dream tương thích Norma, không dùng file này làm checkpoint hay đưa tự
động vào context của agent khác. Không chuyển mọi câu trả lời tự do thành JSON schema.

## CLI

Chạy từ thư mục dự án, thay task #12 bằng ID thực tế:

```powershell
docker compose run --rm dream python -m dream.main --logs 12 --format jsonl --out /app/out/task-12-agent-history.jsonl
```

File xuất nằm ở `out/task-12-agent-history.jsonl` trên host, giữ qua container --rm.
JSONL trong out được Git ignore vì có thể chứa dữ liệu/credential của target.
Lọc một intent hoặc một session:

```powershell
docker compose run --rm dream python -m dream.main --logs 12 --intent 34 --format jsonl --out /app/out/intent-34.jsonl
docker compose run --rm dream python -m dream.main --logs 12 --session 56 --format jsonl --out /app/out/session-56.jsonl
```

Không có --out thì ghi JSONL ra stdout; log vận hành ra stderr. --session chỉ dùng
với --logs/--format jsonl. Có thể kết hợp --intent và --session nếu đúng cùng task.
--after-event là exclusive cursor; --limit 1..100 trong JSONL là DB batch size,
**không giới hạn tổng records**. Lịch sử >100 session/event vẫn xuất đầy đủ.
Các format md/json cũ giữ cách đọc một trang; --format jsonl không dùng cho report.

Xuất không gọi model/tool/target. CLI vẫn bootstrap schema/migration khi mở pool
như các mode --logs cũ; phần đọc transcript dùng transaction read-only riêng.

## Biết agent gọi tool nào

Ví dụ rút gọn minh họa, không phải ID thực tế:

```jsonl
{"record_type":"event","task_id":12,"session_id":56,"agent":"worker","kind":"tool_start","tool_name":"http_request","run_id":"tool-run-1","data":{"input":{"method":"GET","url":"http://lab:3000"}}}
{"record_type":"event","task_id":12,"session_id":56,"agent":"worker","kind":"tool_end","tool_name":"http_request","run_id":"tool-run-1","data":{"output":{"status":200}}}
```

- `agent`, `agent_key`, `session_id`, `node_id`, `phase`: ai chạy, cho intent/finding nào.
- `kind`, `tool_name`: tool bắt đầu, trả kết quả hoặc lỗi. Tool name được tìm từ
  tool_start cùng session/run nếu callback end/error không lưu name; thiếu start
  thì giữ null, không đoán. Trường `name` nguồn vẫn được giữ nguyên.
- `run_id` ghép callbacks theo cặp `(session_id, run_id)`. Model tool-call ID là
  một ID riêng; giữ trong AIMessage/ToolMessage gốc dưới `data`, không đánh đồng hai ID.
- `data.input`, `data.output`, lỗi và model messages giữ toàn bộ dữ liệu đã lưu,
  không dùng preview 2.000 ký tự. Tool_end không tự có nghĩa probe nghiệp vụ thành công.

Lọc nhanh bằng PowerShell:

```powershell
Get-Content -Encoding UTF8 .\out\task-12-agent-history.jsonl |
  ForEach-Object { $_ | ConvertFrom-Json } |
  Where-Object { $_.record_type -eq 'event' -and $_.kind -eq 'tool_start' } |
  Select-Object agent, agent_key, session_id, tool_name, run_id
```

## Format và tính đầy đủ

Schema `dream.agent-history`, version 1. File gồm:

1. `export`: task/filter, thời gian UTC, after_event_id và through_event_id của snapshot.
2. `session`: metadata tất cả session được chọn, kể cả session chưa có event.
3. `event`: toàn bộ events được chọn, thứ tự event ID tăng dần.
4. `export_end`: export_complete=true, số session/event, số event theo kind, cursor
   cuối và số session running/log_complete=false.

Mỗi record đúng một dòng vật lý, UTF-8, newline/control/U+2028/U+2029 trong payload
được escape và phục hồi khi parse. Custom agent_key tra từ conversation thuộc cùng
task; nếu mapping lịch sử không còn thì null, không suy từ cấu hình agent khác.

Transaction repeatable-read/read-only giữ session state và events cùng snapshot,
không khóa row để cản agent ghi tiếp. Event sau thời điểm snapshot không nằm trong
file; dùng cursor lần sau để lấy thêm. Running không chứng minh process còn sống,
export_complete không chứng minh source log đầy đủ hoặc task đạt goal.

Đọc theo cursor với prefetch 1..100; không gom toàn bộ history vào RAM. Transaction
giữ connection/snapshot trong lúc xuất; đây chưa phải benchmark storage/performance.
Ghi --out dùng temp cùng thư mục, flush/fsync rồi replace atomic. Lỗi/cancel giữ file
cũ; hard kill có thể để lại temp .tmp. Khi xuất stdout bị ngắt có thể thiếu footer,
consumer phải kiểm export_end trước khi coi đó là một bản xuất hoàn chỉnh.

## API tải file

Yêu cầu DREAM_API_TOKEN/Authorization Bearer giống các API registry:

- GET `/api/tasks/{task_id}/agent-history.jsonl?intent_id=34&session_id=56&after_event=0`
- GET `/api/conversations/{uuid}/agent-history.jsonl?after_event=0`

Task endpoint có các filter tùy chọn; conversation endpoint chỉ xuất phase của hội
thoại đó. API tạo file tạm hoàn chỉnh trước HTTP headers, nhả DB snapshot trước khi
gửi cho client chậm, trả attachment `application/x-ndjson`, Cache-Control no-store.
File tạm được xóa khi gửi xong hoặc send bị hủy; OS error khi dọn được ghi warning.

Chưa thêm live JSONL writer/spool khi DB hỏng, raw wire/token chunks, retention/GC,
import/replay JSONL hoặc tự backfill những log chưa từng được capture.
