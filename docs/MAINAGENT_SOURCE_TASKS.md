# MainAgent và kết quả từ task nguồn

Triển khai trong **`dream#2/dream`**. Một dự án tham chiếu được dùng để đối chiếu vai trò MainAgent,
lưu từng hội thoại, chỉ đạo worker/planner và direct-source context. Dream giữ kiến trúc
Python/LangGraph, PostgreSQL outbox và subprocess/task hiện có; không port Go hay đổi coverage.

## Hội thoại gắn với task

Các route cần `Authorization: Bearer <DREAM_API_TOKEN>` và trả `Cache-Control: no-store`.

| Method | Route | Kết quả |
| --- | --- | --- |
| POST | `/api/tasks/{id}/chat/conversations` | Tạo phiên mới: `{ "title": "MainAgent" }`, trả 201 với `id`, `exploration_id`, `title`, `created_at`. |
| GET | `/api/tasks/{id}/chat/conversations?after_id=0&limit=100` | Danh sách phiên, `has_more`, `next_after_id`. |
| POST | `/api/tasks/{id}/chat/messages` | `{ "conversation_id": 12, "message": "Tiến độ thế nào?", "request_key": "click-1" }`, trả 202 với turn đã lưu. |
| GET | `/api/tasks/{id}/chat/conversations/{cid}/messages?after_id=0&limit=100` | `{turns,has_more,next_after_id}` của đúng phiên/task. |
| GET | `/api/tasks/{id}/chat/status` | `{running,turn}`; `running` gồm queued/running, idle có `turn: null`. |
| POST | `/api/tasks/{id}/chat/stop` | Hủy lượt chat hiện tại, không Pause/Stop Engine. |
| GET | `/api/tasks/{id}/directives?after_id=0&limit=100` | Lệnh chỉ đạo và trạng thái `pending/applied/rejected`, `result`, thời điểm áp dụng. |

Turn có `id`, `conversation_id`, `message`, `state`, `reply`, `error`, `session_id`,
`created_at/started_at/ended_at`. State đi từ queued → running → completed/failed/interrupted;
hủy khi còn queued thành cancelled. `reply` giữ nội dung assistant dạng JSON, có thể là
chuỗi hoặc content blocks tùy model. Giới hạn message 64.000 ký tự, title 200, request_key 128.
Metadata IDs trả chuỗi; conversation_id/source_task_ids đầu vào nhận số nguyên PostgreSQL
bigint hoặc chuỗi số thập phân để FE không mất chính xác. Không chấp nhận bool/float cho ID.

Một task chỉ có một turn queued/running, kể cả khi người dùng mở nhiều phiên. Gửi chồng trả
409. Cùng request_key/nội dung/phiên trả turn cũ; dùng lại key cho nội dung khác trả 409.
Mỗi phiên có checkpoint riêng: mở lại phiên cũ dùng lịch sử cũ, tạo phiên mới không lẫn
lịch sử nhưng vẫn quan sát cùng task. Không tạo phiên custom workspace thay cho task thật.

API lưu input trước khi trả 202. MainAgent service chạy trong lifespan backend, không gắn
với vòng đời HTTP request. Nhiều backend cạnh tranh bằng khóa PostgreSQL theo task; MainAgent
không lấy TaskOwner của Engine nên vẫn chat khi task đang chạy ở process khác.
Số lượt MainAgent toàn backend giới hạn bởi `execution_limits.operations`/`DREAM_MAX_OPERATIONS`
(nhóm slot riêng với Reporter/Retester); số runner trong process cũng giới hạn theo pool.

Lỗi polling DB được retry với backoff 0,5–5 giây; poll có timeout 5 giây. Trước khi retry,
service hủy/drain các runner cũ và nhả khóa; lượt đang chạy không được tự phát lại.
Exception của runner được log và turn mồ côi được reconcile bằng token/khóa hiện có.
`GET /api/health` trả `services.mainagent`: starting/retrying/stopped trả HTTP 503,
running hoặc disabled trả 200. Disabled nghĩa là API chưa bật management bằng token.

Sau restart, queued turn tiếp tục được nhận; running turn mất khóa được đánh interrupted,
giữ input/lịch sử/checkpoint và không tự gửi lại lượt không rõ kết quả. Người vận hành gửi
message mới để tiếp tục; checkpoint có tool tail thiếu kết quả được xử lý theo quy tắc
`Continue execution` hiện có, không thêm bước ACK. Token fencing chặn callback cũ ghi tiếp.
Graceful shutdown/cancel giữ kết quả và directives đã commit. Không có bảo đảm exactly-once
cho side effect; model/provider thật và process cố tình không phản hồi cancel vẫn chịu các
giới hạn timeout/cooperative cancellation của runtime hiện có.

## FE xem tiến độ và nối lại

1. Lấy cursor bằng `/api/tasks/{id}/events/cursor` **trước** khi đọc snapshot.
2. Đọc danh sách phiên, turns và `/chat/status`.
3. Mở SSE `/api/tasks/{id}/events?after_id={cursor}` bằng fetch để gửi Bearer header.
   Reconnect dùng `Last-Event-ID`; header ưu tiên hơn query, như outbox hiện có.
4. Sự kiện `task_chat_turns.insert/update`, `task_directives.*`, `agent_sessions.*`,
   `agent_events.*` cho biết entity cần tải lại. Upsert/deduplicate theo event ID.
5. `session_id` của turn có ngay khi session bắt đầu. Đọc full model/tool steps tại
   `/api/tasks/{id}/sessions/{session_id}/events`; lọc `/sessions?agent=mainagent` nếu cần.
   Phase `mainagent:turn:{turn_id}` giúp đối chiếu chính xác. Không suy idle từ việc SSE im lặng.

Stop chat là bất đồng bộ: đợi status idle trước lần gửi tiếp theo. Pause/Stop/Resume task
giữ riêng với chat; MainAgent vẫn có thể giải thích tình trạng task. Không tuyên bố directive
đã thực thi chỉ vì tool trả `pending`.

## MainAgent tác động gì

Prompt/model/binding MainAgent xuất hiện trong registry như các built-in hiện có,
key `mainagent`. Nâng cấp seed thêm role mới mà không ghi đè prompt/bindings đã chỉnh.
MainAgent mặc định chỉ có công cụ đọc graph/context và gửi chỉ đạo, không có shell/network,
skill hay MCP để tự probe. Planner/Worker vẫn chịu scope/guard hiện tại.

| Tool | Hành vi |
| --- | --- |
| `add_hint` | Lưu hint và directive; Engine đánh thức planner. Active operator hints nằm trong context của mọi round, kể cả sau restart; không tự hồi sinh task. |
| `add_intent` | Tạo intent ưu tiên cao cho một kiểm tra cụ thể; công việc mới luôn thuộc task hiện tại. |
| `set_goals` | Thêm outcome mới đã được người dùng yêu cầu/xác nhận. |
| `set_constraints` | Thêm allow/deny, đưa vào prompt planner/worker và correction cho worker đang chạy; không mở rộng network scope. |
| `steer_work` | Lưu correction cho worker trong đúng task; hook đọc trước lần gọi model tiếp theo. Không hủy một tool/action đã bắt đầu. |
| `kill_work` | Hủy worker không phù hợp, giữ các kết quả đã commit. |

Engine poll directive PostgreSQL trong process sở hữu task, nên API không cần giữ handle
Engine trong RAM. `applied` chỉ xác nhận lệnh đã có để consumer nhận, không chứng minh
model đã xử lý hay hành động đã hoàn tất. Mutation/ack commit trước notify/cancel trong RAM;
rollback không tạo notification/cancel giả.

Worker hook đọc cả pending/applied steer từ DB. Correction có message ID ổn định
`operator-directive-{id}`: crash trước checkpoint thì hook đọc lại; sau synchronous
checkpoint thì state khôi phục đã có message ID, không chèn lặp. Đây là bảo đảm đưa
instruction vào checkpoint, không phải exactly-once lời gọi model/tool. Applied kill
được kiểm tra lại ở hook sau restart trước khi gọi model. Constraint block vẫn được
tải lại từ DB khi Engine khởi động.

Worker terminal trước khi nhận pending command làm directive thành rejected. Khi resume
chưa cài worker vào RAM nhưng intent còn running hoặc open/_resume_pending, Engine giữ
lệnh chờ claim thay vì từ chối sớm. Chỉ consumer của đúng task/intent đọc lệnh; source worker
không thể được điều khiển qua task mới. Hint chỉ có hiệu lực khi node còn active; hint
consumed không được đưa lại vào context.

Thêm intent/goal yêu cầu runtime đã ready. Khi task completed/stopped hoặc paused,
thao tác người dùng mới có thể hồi sinh và đưa qua admission/FIFO hiện có. Không reset deadline,
workdir hoặc checkpoint; task hết deadline cần tạo task mới. Đợi Pause/Stop drain xong trước
khi thêm work. Nếu chỉ thêm một intent khi goals cũ đều met, Engine chạy intent đó rồi hoàn
thành lại; không tự biến nó thành mục tiêu dài hạn. Race với Engine vừa kết thúc được manager
nhận diện từ explicit pending resume directive, không bỏ mất work đã yêu cầu.

## Dùng kết quả task trước

Tạo task bằng `POST /api/tasks` với `source_task_ids: ["1","2"]` (tối đa 8 ID nguyên dương,
không trùng, task phải tồn tại và không phải conversation-only). Lưu quan hệ trong cùng
transaction tạo task; nguồn sai không để lại task dở. CLI tương ứng:

```text
python -B -m dream.main --goal "..." --desc "..." --source-task 1 --source-task 2
```

Đây là live view chỉ đọc của **nguồn trực tiếp**; không mở rộng nguồn của nguồn,
không copy node và không tự kế thừa scope/asset/traffic của toàn task nguồn. Xóa task nguồn
làm quan hệ/context biến mất. Các API đọc local graph/evidence/report cũ giữ contract local.

| GET route | Nội dung |
| --- | --- |
| `/api/tasks/{id}/context/sources` | Nguồn trực tiếp: source_task_id, goal, description, status. |
| `/api/tasks/{id}/context/results?kind=fact&after_id=0&limit=20&q=...` | Local + direct-source Fact/Finding, tăng dần theo ID, limit 1–100. `kind=finding` để đọc findings. |
| `/api/tasks/{id}/context/nodes/{node_id}` | Full payload, evidence/PoC/report, lineage, asset IDs và provenance. |
| `/api/tasks/{id}/context/findings/{finding_id}/evidence` | Binding index/version/report freshness; `binding_id` để lấy snapshot đầy đủ, `after_position/limit` để phân trang. |
| `/api/tasks/{id}/context/intents/{intent_id}/trace` | Index trace worker terminal; truyền `step_ids=1&step_ids=2` để lấy full detail của tối đa 5 step đã thấy. Không kết hợp step_ids với q/after_id. |
| `/api/tasks/{id}/context/intents/{intent_id}/output` | Final result, hoặc text mới nhất nếu chưa có result, với provenance nguồn. |

Nodes nguồn mang `source_task_id`, `inherited: true`, `read_only: true`. ID gốc được giữ;
payload/bằng chứng không bị dịch hay đổi ID ngầm. Snapshot bất biến vẫn đọc được khi capture
gốc đã bị xóa. Intent nguồn chỉ đọc khi terminal (done/blocked/exhausted/stopped); không lộ
worker đang chạy, thinking/accounting hay phiên MainAgent/Planner của task nguồn.

Planner/Worker nhận `related_tasks` trong awareness/overview và thêm tools
`list_source_results`, `get_source_evidence`. `node_detail`, `get_worker_trace` và
Planner `get_worker_output` đọc được nguồn trực tiếp. Local `list_facts/list_findings`
giữ contract cũ; dùng `list_source_results` để duyệt đầy đủ context có phân trang.

Intent mới có thể dựa vào Fact/Finding confirmed của nguồn. Dream lưu nguồn vào
`payload.source_parents` (node_id/source_task_id), không chèn cạnh lệch exploration vào
graph local. Goal mới có thể được chứng minh bằng Fact/Finding confirmed nguồn; proof giữ
`source_task_id`. Các đường mutation report/retest/evidence vẫn chỉ nhận node local.
Đây là khác biệt lưu trữ có chủ đích, giữ các invariant graph Dream hiện có.

**Coverage không đổi:** `_coverage` chỉ đếm anchor của task hiện tại và scope policy hiện tại.
Đọc hoặc chứng minh goal từ nguồn không tạo anchor, không đưa scope/asset nguồn vào mẫu số,
không tự biến asset của intent thành tested. Không có migration/backfill coverage.

## Kiểm chứng ngày 2026-11-04

Bản vá delivery/scheduler sau rà soát: full Windows **273 test: 269 đạt + 4 skip** do
thiếu optional mitmproxy. Nhóm bản cuối **20/20 đạt**, gồm lỗi polling khi model đang chạy,
health/retry, runner error/orphan, rollback không hủy worker giả và kill process owner
trước/sau hook checkpoint rồi resume thực tế. Upgrade schema chạy hai lần giữ nguyên
applied directive/payload; không đổi coverage. Xem bản ghi mới trong CHANGE_TRACKING.

Các kết quả dưới đây thuộc đợt triển khai ban đầu trước hai bản vá:

Windows full suite chạy 266 test: 262 đạt, 4 proxy test skip do venv thiếu mitmproxy.
Linux full suite qua 263/263 không skip; ba test bổ sung cuối được kiểm trong nhóm bản cuối.
Nhóm MainAgent/source-task bản cuối qua 13/13 trên cả Windows và Linux, gồm actual
LangGraph/checkpoints/tools/PostgreSQL, HTTP, background service và Engine ở subprocess
khác nhận correction. `_coverage` AST và 96 bytecode có sẵn không đổi; OpenAPI có 79 paths.
Model dùng scripted fixtures, không gọi provider hay pentest target thật. Chi tiết/logs
được ghi trong [CHANGE_TRACKING.md](../CHANGE_TRACKING.md).
