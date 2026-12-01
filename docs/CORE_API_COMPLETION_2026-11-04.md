# Hoàn tất sáu bước backend trước FE

> **Cập nhật tiếp nối:** MainAgent và direct source-task context đã được bổ sung trong
> Dream; xem [MAINAGENT_SOURCE_TASKS.md](MAINAGENT_SOURCE_TASKS.md). Các ghi chú bên dưới
> về hai hạng mục còn thiếu phản ánh phạm vi sáu bước ở mốc trước, không phải trạng thái mới nhất.

Phạm vi: đúng sáu bước TaskManager → task control → đọc dữ liệu → live events →
Reporter/Retester jobs → kiểm thử HTTP xuyên suốt. Đã triển khai trong `dream#2/dream`.
Không có bước yêu cầu người dùng review/ack tool dang dở trước Resume; coverage giữ nguyên.

| Bước | Kết quả |
| --- | --- |
| 1. TaskManager | Queue PostgreSQL, giới hạn đồng thời, process/task, owner/fence, nhận diện process sống/chết sau restart. CLI cũng giữ slot; không vượt cap của backend. |
| 2. Task control | Create/start/pause/resume/stop; một runner cho CLI/API. Pause được cả lúc Goals đang khởi tạo; giữ dữ liệu đã commit và phục hồi metadata mà không replay Goals. |
| 3. API đọc | Graph tổng quát/theo task, node lists/details, traffic, evidence snapshots, full report/export/artifact, lịch sử theo task/Intent/session và retest history. Có paging cho các danh sách. |
| 4. Live events | Outbox PostgreSQL, SSE và history/cursor API; heartbeat, reconnect bằng Last-Event-ID, không bỏ lower event ID do commit lệch thứ tự. |
| 5. Jobs | Reporter một finding/cả task và Retester qua API; idempotency, trạng thái, progress, cancel, exact session links, orphan recovery. |
| 6. Kiểm thử | HTTP thật: tạo/chạy/pause/resume, evidence/report/retest, tải file, SSE disconnect/reconnect, kill/restart backend giữa Reporter và Retester, rồi Stop task khác. |

Đây là hoàn thành phạm vi backend sáu bước, không phải chứng nhận mọi tính năng mở rộng
đã được port 100%. Các mode MainAgent/Auto/Pentest, task nguồn và model failover trong
roadmap rộng hơn là hạng mục khác; UI cũng chưa được xây trong lượt này.

## Chạy backend

Giữ `.env` hiện có và đặt `DREAM_API_TOKEN` trước khi bật management/execution APIs.
Trong thư mục chứa compose:

```powershell
docker compose up -d --build api
```

Các cấu hình:

```dotenv
DREAM_MAX_TASKS=1
DREAM_MAX_OPERATIONS=2
DREAM_OPERATION_TIMEOUT=900
```

Backend lưu cap vào `execution_limits`; API scheduler và CLI cùng đọc cap đó. CLI độc lập
khi chưa có cấu hình backend dùng env của mình. Không hủy task đã chạy khi hạ cap.
CLI cần console để duyệt shell giữ cách chạy trực tiếp; nếu hết slot nó báo bận, API Start
là đường đưa task vào hàng chờ bền vững. Manual operation jobs có cap riêng, tối đa 16,
và budget ngoài hữu hạn. Chúng không dùng thêm slot Engine của cùng task.

Request mới dùng `Authorization: Bearer <DREAM_API_TOKEN>`. Không truyền token bằng URL.
Legacy `/api/tasks`/dashboard giữ contract cũ cho tương thích; FE mới dùng các API được
liệt kê bên dưới. API jobs và registry triggers là hai hàng đợi khác mục đích:
`/tasks/{id}/jobs` dành cho thao tác chủ động Reporter/Retester; `/jobs` cũ là trigger jobs.

## API đọc đầy đủ

Các API graph và detail có trong [GRAPH_READ_API.md](GRAPH_READ_API.md). Phần bổ sung:

| GET route | Nội dung |
| --- | --- |
| `/api/task-list` | Task có phân trang/filter status/q. |
| `/api/tasks/{id}/nodes` | Goal/Intent/Fact/Finding/Hint/Digest; filter kind/state/severity/q. |
| `/api/tasks/{id}/traffic` | Index request/response: filter q/node_id/method/status. |
| `/api/tasks/{id}/traffic/{traffic_id}` | Full pair đã lưu, không gửi request lại. |
| `/api/tasks/{id}/findings/{finding_id}/evidence` | Binding/snapshot index, evidence version và report freshness. |
| `/api/tasks/{id}/findings/{finding_id}/evidence/{binding_id}` | Nội dung snapshot bất biến và kiểm integrity hash. |
| `/api/tasks/{id}/report?format=json` | Báo cáo toàn task, goals/facts/findings/coverage/assets/retests/bằng chứng. |
| `/api/tasks/{id}/report?format=md&download=true` | Tải Markdown; JSON cũng có thể download. |
| `/api/tasks/{id}/artifacts/{relative_path}` | Tải file trong `DREAM_WORKDIR/exp<id>`, chặn đường dẫn ra ngoài. |
| `/api/tasks/{id}/sessions?agent=worker` | Phân trang phiên agent; operation_job_id khi thuộc manual job. |
| `/api/tasks/{id}/sessions/{session_id}/events` | Phân trang full model/tool payload của đúng phiên/task. |
| `/api/tasks/{id}/findings/{finding_id}/retests` | Verdict/history có verification/finalized/session_id. |

Danh sách dùng `after_id=0&limit=100`, limit tối đa 500; session events tối đa 100.
Evidence bindings dùng `after_position=-1&limit=50`, tối đa 100. Cờ has_more và next cursor
chỉ rõ dữ liệu tiếp theo. Node list là summary; mở node detail để lấy full payload/report.
Report export đọc đủ mọi finding/fact, đã bỏ giới hạn cứng 1000 trước đây.

"Full traffic" là toàn bộ **nội dung đã capture/lưu**, không phục dựng body trước đây đã
bị proxy cắt. Snapshot gắn Finding vẫn đọc được khi traffic nguồn bị thay/xóa. Export report
không gọi model; nó đọc báo cáo đã lưu và đánh dấu freshness. Muốn viết lại dùng job API.
Metadata IDs trong các read DTO mới là chuỗi; payload/bằng chứng/verdict JSON và format
report core được giữ nguyên dữ liệu gốc. Lịch sử chỉ chứa nội dung model thực sự trả về.

## Cập nhật UI qua SSE

| Route | Dùng để |
| --- | --- |
| `GET /api/tasks/{id}/events/cursor` | Lấy vị trí hiện tại trước khi đọc snapshot UI. |
| `GET /api/tasks/{id}/events/history?after_id=...` | Bù backlog có phân trang. |
| `GET /api/tasks/{id}/events?after_id=...` | SSE live của task. |
| `GET /api/events/cursor`, `/api/events/history`, `/api/events` | Dòng global cho màn hình tổng quát. |

Luồng FE: lấy cursor → đọc snapshot/graph → mở stream từ cursor đó. Sự kiện trong thời gian
đọc snapshot có thể trùng với dữ liệu vừa đọc; upsert/deduplicate theo ID hoặc tải lại đúng
entity được thông báo. Mỗi sự kiện có `id`, `kind`, `data`, `exploration_id`, `created_at`.
Payload gọn mô tả entity/thao tác, không chép lại toàn bộ tool output hoặc report. Với tool
event, dùng session/history route khi cần nội dung kết quả; không phải tải lại cả task.

Ví dụ frame:

```text
id: 123
event: change
data: {"id":"123","kind":"exploration_nodes.update","data":{"id":"42","kind":"intent","state":"done"},"exploration_id":"12"}
```

Khi nối lại, gửi `Last-Event-ID: 123`; header ưu tiên hơn after_id. Có heartbeat và tắt proxy
buffering. Client dùng fetch streaming/ReadableStream để gửi Bearer header; EventSource gốc
không hỗ trợ đặt header Authorization. CORS đã cho phép Last-Event-ID. Không giữ connection
DB trong lúc chờ client đọc hoặc chờ heartbeat, nên client chậm không chiếm pool.

Outbox ghi trong transaction của thay đổi nguồn. Transaction ID được lấy **trước** sequence
ID; reader chỉ xuất các transaction cũ hơn snapshot xmin. Vì vậy writer commit chậm không
bị cursor của writer nhanh bỏ qua. Có thể phải chờ transaction lâu chưa hoàn tất; ưu tiên
không mất sự kiện thay vì gửi dữ liệu chưa commit. Không dùng sequence ID như commit order
mà bỏ qua transaction barrier. Lịch sử hiện giữ trong PG, không tự purge trong gói này.

## Reporter và Retester jobs

| Route | Thao tác |
| --- | --- |
| `POST /api/tasks/{id}/findings/{finding_id}/report` | Viết lại report finding. |
| `POST /api/tasks/{id}/report-jobs` | Viết report cho tất cả finding confirmed trong task. |
| `POST /api/tasks/{id}/findings/{finding_id}/retests` | Retest finding bằng phiên mới và scope hiện tại. |
| `GET /api/tasks/{id}/jobs`, `/jobs/{job_id}` | Trạng thái/progress/result/session_ids. |
| `POST /api/tasks/{id}/jobs/{job_id}/cancel` | Hủy job queued hoặc yêu cầu hủy lượt running. |

Body POST tạo job: `{ "notes": "...", "request_key": "optional-unique-click-id" }`.
notes tối đa 4000 ký tự, request_key tối đa 128. Cùng request_key trả cùng job; dùng lại key
cho nội dung khác trả 409. Khi đã có job active cùng loại/finding thì không tạo bản sao.
Muốn gọi lại một job failed/interrupted, tạo yêu cầu mới; không có màn hình ACK bắt buộc.

Trạng thái: queued → running → completed/failed/interrupted/cancelled. Completed của job
là thao tác hoàn tất, không có nghĩa task đã kiểm thử hết hay verdict là fixed. Retester
trả reproducible/fixed/cannot_confirm theo core proof hiện có; lỗi/cancel/restart không được
biến thành fixed. Một phiên lỗi có thể để lại verdict cannot_confirm và job failed.

Job đợi khi Engine cùng task còn giữ owner. Có thể chủ động tạo job mới khi task đã paused
hoặc terminal; đây là thao tác người vận hành mới. Job đã queued trước Pause đợi Resume.
Stop hủy các manual job đã queued/running; job mới chủ động tạo sau Stop là lượt riêng.
Các job khác task vẫn có thể chạy trong cap. Batch report thử các finding độc lập, lưu
saved_findings/failed_findings/total; lỗi một finding không xóa các report đã thành công.

Mỗi session gắn operation_job_id ngay khi INSERT, không đoán bằng khoảng ID/timestamp;
UI và recovery không lẫn với phiên chạy sau. Process mất được phát hiện qua khóa job và
task owner. Job running cũ thành interrupted, session dở được đánh dấu, retest staged được
finalize cannot_confirm. Không tự replay một probe chưa rõ side effects. Các save đã commit
vẫn được giữ. Token/state CAS chặn final write muộn ghi đè kết quả reaper.

## Pause/khôi phục lúc Goals đang khởi tạo

Không còn trả 409 chỉ vì Goals initializing. Pause hủy lượt model, giữ goals/constraints/scope
đã commit, bảo đảm objective gốc còn thành một goal và lấy scope fallback từ nội dung người
dùng nếu chưa có scope. Đánh ready rồi Resume chạy Planner/Workers, không replay Goals.
Nếu process bị kill trước khi cleanup xong, API Start/Resume hoặc CLI --resume có thể hoàn
tất bước metadata này dưới owner/job lock cho runtime version 1. Không mở checkpoint legacy
không có version, không tự đổi workdir, không chạy model trong metadata recovery.

Đây là fallback như đường khởi tạo có timeout; không giả vờ có đủ output mà model chưa trả.
Deadline/intent budget đã bắt đầu vẫn giữ nguyên; downtime/paused time không cấp lại thời gian.

## Kiểm chứng và đối chiếu

Đã đối chiếu mã nguồn tham chiếu `d999b19c0221680ffb32d84592510d820babafd4`:
`server/server.go` activity SSE/cursor/replay và report export, `server/finding_retests.go`
enqueue/reuse active retest/notes/status, cùng task admission/control đã đối chiếu trước.
Dream dùng PG outbox cho cross-process live updates thay broadcaster trong server, và
manual jobs chung cho Reporter/Retester thay conversation runtime của dự án tham chiếu. Cách tính
coverage, checkpoint continuation và proof contracts của Dream được giữ nguyên.

`test_application_api.py` chạy uvicorn thật với lifespan/services/HTTP routes và model
scripted, target loopback fixture. E2E đi qua task create/run/pause/resume, evidence binding,
artifact download, Reporter đơn/lô, Retester có fresh HTTP observations, SSE disconnect và
Last-Event-ID, kill/restart API giữa Reporter rồi Retester, đọc lịch sử/recover và Stop.
Để giữ model/target fixture nội bộ, test HTTP thay launcher bằng admitted runner trong API
loop; các test TaskManager/recovery riêng vẫn kiểm process task thật và restart/kill.
Không dùng model provider hoặc Juice Shop thật, không tuyên bố benchmark pentest đạt 100%.

Kết quả: toàn bộ **253/253 test Linux** đạt (229.555 giây, không skip); nhóm API mới
**11/11 test Windows** đạt (30.246 giây) và **11/11 Linux** đạt (37.659 giây) sau các
sửa cuối về admission/session association. OpenAPI sinh được **67 paths**. AST parse
103 file Python; bytecode có sẵn và toàn bộ `storage/exploration.py` giữ nguyên so với
bản chụp đầu lượt. Scheduler còn giới hạn số job trong mỗi process theo dung lượng
connection pool để chừa kết nối cho SQL, callback và HTTP readers.
