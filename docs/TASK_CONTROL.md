# Pause, Resume và Stop task

Cập nhật 2026-11-04. Đây là phần tiếp theo của [TaskManager](TASK_MANAGER.md).
Không đổi coverage hay cách tiếp tục hội thoại sau tool bị ngắt.

## Cách dùng

Ba route yêu cầu `Authorization: Bearer <DREAM_API_TOKEN>`:

| Route | Body tùy chọn | Kết quả |
| --- | --- | --- |
| `POST /api/tasks/{id}/pause` | `{ "reason": "..." }` | Rút task khỏi hàng chờ hoặc hủy lượt đang chạy, giữ task để tiếp tục. |
| `POST /api/tasks/{id}/resume` | `{ "workers": 3 }` | Đưa task đã paused về cuối hàng đợi, dùng lại runtime/checkpoint/deadline. |
| `POST /api/tasks/{id}/stop` | `{ "reason": "..." }` | Kết thúc task với `status: stopped`, giữ graph, lịch sử, file và bằng chứng. |

Các route trả 202 cùng chi tiết task. Xem `GET /api/tasks/{id}/execution` để biết trạng thái
thực tế; response thành công không đồng nghĩa process đã dừng ngay tại thời điểm gửi lệnh.

```text
running → pausing → paused → Resume → queued → running
running/queued/draft/paused → Stop → stopping → stopped
queued/draft → Pause → paused
```

`pausing`/`stopping` chỉ xuất hiện khi còn cần dọn lượt chạy. Task chưa chạy có thể chuyển
thẳng sang paused/stopped. UI chỉ cần hiển thị tiến trình dừng, rồi mở nút Resume khi
`execution_state == "paused"`; không có bước người dùng xác nhận lại tool dang dở.
Start trên task paused trả 409 và hướng dẫn dùng Resume. Resume khi chưa paused hoặc
task đã terminal cũng trả 409. Pause/Stop lặp cùng yêu cầu giữ timestamp/lý do đầu tiên;
Stop có thể thay Pause đang chờ, nhưng không mở lại task đã hoàn tất/timeout.

Ví dụ PowerShell, `$headers` đã chứa Bearer token như hướng dẫn TaskManager:

```powershell
$taskId = 12
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/tasks/$taskId/pause" -Headers $headers
Invoke-RestMethod -Uri "http://localhost:8000/api/tasks/$taskId/execution" -Headers $headers
# Sau khi execution_state là paused:
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/tasks/$taskId/resume" -Headers $headers
# Kết thúc hẳn task:
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/tasks/$taskId/stop" -Headers $headers
```

## Dữ liệu và việc đang dở

- Fact/Finding, snapshot bằng chứng, hội thoại đã ghi và file không bị xóa.
- Lệnh đang chạy bị hủy; shell tool dùng cơ chế dọn process đã có. Công việc có thể đã
  gây tác động trước khi nhận lệnh hủy; Pause không rollback target.
- Intent bị ngắt khi pause trở lại frontier với `_resume_pending`; intent đã hoàn tất hoặc
  bị dừng thủ công trước đó không bị mở lại. Worker dùng checkpoint và quy tắc Weaver
  đã triển khai: bỏ batch cuối thiếu kết quả, thêm `Continue execution.`, không tự replay
  pending tool. Model vẫn có thể quyết định gọi lại thao tác.
- Pause giữ deadline của toàn task nếu đã được cấu hình. Intent bị ngắt bắt đầu một
  lượt Worker mới khi Resume, nên thời gian paused không trừ vào giới hạn mỗi lượt;
  hội thoại vẫn tiếp tục từ checkpoint. Nếu deadline toàn task đã hết, Resume kết thúc
  theo đường xử lý timeout hiện có.
- Goals đang khởi tạo cũng nhận Pause: hủy model, giữ goals/scope/constraints đã lưu,
  bổ sung objective gốc và scope fallback khi cần rồi đánh ready. Runtime version 1
  bị kill giữa bước này được hoàn tất metadata dưới owner lock khi Start/Resume,
  không chạy Goals hai lần. Task legacy không có durable version vẫn bị chặn.
- Stop có trạng thái terminal riêng `stopped`, không đổi thành achieved/timeout do lượt
  Engine cũ. Nó không chứng minh hoàn tất mục tiêu. Không thể Resume task stopped.
  Vẫn có thể export dữ liệu; thao tác Reporter/Retester thủ công sau khi đã dừng hẳn
  là một lượt được người dùng chủ động gọi, không phải khởi động lại Engine.

## Điều khiển sau API restart

Yêu cầu được commit vào `task_executions` cùng lý do, thời điểm gửi và thời điểm hoàn tất.
Managed child tự đọc điều khiển khoảng 0.1 giây/lần, hủy lượt hiện tại và tự thoát.
Không cần scheduler mới lưu hoặc đoán PID của process cũ. TaskOwner cũng kiểm tra tại
ranh giới async tool và heartbeat để điều khiển được task CLI trực tiếp còn giữ owner.

Scheduler chỉ ghi paused/stopped hoàn tất khi lấy được **cả job lock và task-owner lock**.
Vì vậy task còn dọn callback/process chưa được nhận một lượt Resume mới. Ngay sau commit
Pause, claim intent và hoàn tất goal đều xét barrier trong DB. Stop đặt terminal status
trong transaction điều khiển để lượt Engine cũ không ghi đè kết quả.

Nếu child không chịu hủy nhưng event loop vẫn hoạt động, child có watchdog tự kết thúc
sau 12 giây; scheduler còn handle của child cũng có backstop. Windows dùng Job kill-on-close,
POSIX gửi tín hiệu cho process group riêng. Nếu event loop của process sống sót bị khóa hoàn
toàn bởi code đồng bộ, nó có thể không đọc được lệnh DB; API giữ trạng thái đang dừng,
không báo dừng thành công giả. Cần operator can thiệp process/container đó. Không bảo đảm
dọn mọi process đã tự tách session hoặc hoàn tác network side effect.

Pause chặn phiên auxiliary mới và dừng các phiên cùng task đang hoạt động. Trigger jobs
đang chạy được ghi interrupted; interval không sinh thêm event cho task paused. Task khác
vẫn được bộ điều phối registry phục vụ. Resume tự tiếp tục Workers của Engine; không tự
replay phiên custom/Reporter trigger bị ngắt và không tạo bảo đảm exactly-once. Có thể chạy
lại Reporter/custom có chủ đích sau khi xem lịch sử. Control một task CLI trực tiếp dựa trên
heartbeat/cooperative cancellation; watchdog subprocess chỉ có ở managed task.

## Đối chiếu Weaver

Source local `d999b19c0221680ffb32d84592510d820babafd4`:

- `server/task_control.go::applyTaskControlWithCause` và `server/manager.go::ApplyTaskPause`:
  pause lưu trạng thái và rút hàng chờ; resume chỉ nhận task paused qua admission chung.
- `server/engine.go::Pause`, `Resume` và nhánh `taskExecutionPaused` của Worker:
  hủy lượt đang chạy, giữ transcript, trả intent về frontier. Dream làm tương ứng qua
  checkpoint và subprocess, không giữ Engine loops trong RAM khi paused.
- `agent/taskclock.go`: deadline tuyệt đối được truyền xuống từng lượt. Dream tiếp tục
  giữ deadline đã lưu, không reset khi Resume.
- Với task có deadline dương, Weaver vẫn chạy deadline coordinator khi đang Pause và
  có thể chốt timeout ngay. Dream dừng process khi Pause nên chốt timeout lúc Resume;
  đây là khác biệt còn lại. Khi deadline mặc định là 0, nhánh này không phát sinh.
- Public task-control action của Weaver được đọc ở đây là `pause|resume`. `Engine.StopTask`
  dùng khi dọn Engine, không đồng nghĩa Weaver có đúng endpoint `/stop` và status `stopped`
  như Dream. Stop terminal trong gói này là điều chỉnh theo API đã đề xuất và được người
  dùng yêu cầu; chưa port batch/intent control, MainAgent hoặc terminal rerun.

## Kiểm chứng

`test_task_control.py` dùng PostgreSQL/schema riêng, process thật và Engine/LangGraph với
model scripted. Bao gồm queue/control idempotency, xung đột Start/Resume, giữ deadline,
graph/checkpoint, control process không có manager handle, forced stop khi bỏ qua cancel,
CLI heartbeat, auxiliary scheduler, migration chạy lại và cạnh tranh completion/Stop.
Không gọi provider LLM hay Juice Shop; chưa thay benchmark pentest thực.
