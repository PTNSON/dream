# Quản lý task và hàng đợi

Cập nhật 2026-11-04. Gói này chuẩn bị đường chạy từ API trước khi xây FE.
Coverage, cách tính ngân sách và quy tắc xử lý tool dang dở giữ nguyên.

> Đã bổ sung **pause/resume/stop**, kể cả điều khiển child sống sót sau API restart
> qua PostgreSQL; xem [TASK_CONTROL.md](TASK_CONTROL.md). Chi tiết dưới đây đã cập
> nhật các giới hạn tương ứng của gói admission ban đầu.

## Đã làm

- Tạo task nháp; Start đưa task vào hàng đợi PostgreSQL. Có thể tạo và Start cùng request.
- Hàng đợi FIFO theo `ticket`; Start lặp lại giữ nguyên vị trí, mode, số Worker và token.
- `DREAM_MAX_TASKS=1` mặc định. Đây là số task do TaskManager chạy đồng thời;
  `DREAM_WORKERS` là số Worker bên trong mỗi task. CLI trực tiếp cũng giữ slot và đọc cap
  đã được backend lưu trong execution_limits. Hội thoại custom/manual operations có
  đường chạy riêng; manual jobs dùng DREAM_MAX_OPERATIONS.
- Một API process giữ khóa scheduler trên connection riêng. API process khác chờ khóa,
  không tự tạo scheduler cạnh tranh. Transaction admission cũng khóa ngắn để xử lý
  khoảng giao nhau khi connection của scheduler cũ bị mất.
- Mỗi task có Python subprocess riêng, stdin đóng. CLI và subprocess dùng chung
  `main.execute_task`: TaskOwner → Goals nếu chạy lần đầu → Engine → report.
- Process dùng token admission và khóa riêng của job; TaskOwner vẫn là khóa/fence của task.
  CLI trực tiếp không thể vượt hàng đợi bằng `--resume` khi task đang queued/running.
- Proxy dùng cổng do OS cấp, CA trong `dream-proxy/exp<ID>`. Workdir gốc giữ nguyên để
  resume; Engine đã chia file theo `dream-work/exp<ID>`. Report giữ trong `out`.
- Managed task không hỏi console. Nếu shell đang ở `approve`, không có approver thì Guard
  từ chối lệnh; hệ thống không tự chuyển sang `allow`.

## Khi API hoặc task bị tắt

`execution_state` mô tả lần chạy, còn `status` là kết quả task (`open`, `achieved`,
`failed`, `timeout`, `stalled`). Không coi `completed` của lần chạy là đã tìm hết lỗ hổng.

| Trường hợp | Xử lý |
| --- | --- |
| Task còn queued khi API restart | Giữ FIFO và được xét chạy tiếp khi có slot. |
| Scheduler chết nhưng task process còn sống | Scheduler mới thấy khóa job còn giữ, tính vào slot và không tạo process thứ hai. |
| Task process chết trước khi ghi kết quả | Chuyển execution sang `interrupted`; giữ graph/checkpoint đã commit; không tự replay. |
| Người dùng Start lại task đã có runtime `ready` | Chạy mode `resume`, giữ deadline cũ, không chạy lại Goals. |
| Goals đã chạy dở, runtime version 1 chưa `ready` | Dưới owner/job lock, giữ metadata đã lưu và bảo đảm objective gốc/scope fallback rồi tiếp tục; không replay Goals. |
| Chỉ có runtime do hội thoại phụ tạo trên task rỗng | Cho bootstrap lần đầu. Task legacy có graph nhưng thiếu durable runtime vẫn bị từ chối. |
| Task đã terminal | Không mở lại bằng Start. |
| API shutdown bình thường | Hủy process do scheduler này đã tạo; Linux gửi SIGTERM rồi SIGKILL nếu quá hạn, Windows dùng kill-on-close Job. |

Process sống sót từ scheduler cũ được nhận diện qua PostgreSQL, không qua PID lưu lâu dài.
Scheduler mới gửi control qua DB để child tự dừng, không cần tiếp quản handle OS. Khóa job mất sẽ hủy lượt chạy
của child; mất kết nối toàn bộ DB có thể làm lượt ghi trạng thái cuối thất bại, khi đó scheduler
sẽ nhận diện lại khi DB hoạt động. Network side effect không có bảo đảm exactly-once.
Hủy có thời gian chờ để shell tool dọn process group của nó; hard kill không bảo đảm dọn mọi
process đã tự tách khỏi cây tiến trình. Không coi process isolation là sandbox bảo mật.

## API đã có

Các route sau dùng `Authorization: Bearer <DREAM_API_TOKEN>`. Token rỗng vô hiệu hóa
route thực thi và scheduler. `GET /api/tasks` cũ vẫn là danh sách dashboard.

| Route | Ý nghĩa |
| --- | --- |
| `POST /api/tasks` | `{goal, description?, workers?, start?:false}`; tạo task và begin node cùng transaction. |
| `POST /api/tasks/{id}/start` | Body tùy chọn `{workers?}`; tự chọn bootstrap/resume và trả 202 với trạng thái thực tế. |
| `GET /api/tasks/{id}/execution` | Trạng thái task/lần chạy, mode, workers, vị trí hàng chờ, thời gian, deadline và lỗi tóm tắt. |
| `DELETE /api/tasks/{id}/queue` | Chỉ rút task đang queued. Không xóa graph, không dừng task đang chạy. |
| `POST /api/tasks/{id}/pause`, `/resume`, `/stop` | Điều khiển task; xem trạng thái pausing/stopping đến khi dọn xong. |

Ví dụ PowerShell, sau khi đặt token trong `.env`, build image và mở API:

```powershell
cd 'C:\Users\MKhang\Desktop\dream#2\dream'
docker compose up -d --build api

# Giá trị này phải trùng DREAM_API_TOKEN trong .env.
$env:DREAM_API_TOKEN = '<token-cua-ban>'
$headers = @{ Authorization = "Bearer $env:DREAM_API_TOKEN" }
$body = @{ goal = 'Test my authorized local lab'; description = 'Scope and operating constraints'; workers = 3 } | ConvertTo-Json
$task = Invoke-RestMethod -Method Post -Uri 'http://localhost:8000/api/tasks' -Headers $headers -ContentType 'application/json' -Body $body
Invoke-RestMethod -Method Post -Uri "http://localhost:8000/api/tasks/$($task.id)/start" -Headers $headers
Invoke-RestMethod -Uri "http://localhost:8000/api/tasks/$($task.id)/execution" -Headers $headers
```

Task ở nháp chưa có scope cho đến khi Goals thực hiện khởi tạo. Cần ghi target và scope rõ
trong goal/description như CLI. Ví dụ trên minh họa API, không phải mục tiêu pentest đầy đủ.
Các cấu hình proxy, deadline, số Worker, Reporter và model của service API được compose
truyền vào subprocess như service CLI. Provider credential vẫn nằm trong environment.
Các lỗi validation trả 400/422, task đang bị process khác giữ trả 409; chưa chuẩn hóa mọi
lỗi tài nguyên thiếu sang 404.

## Đối chiếu Weaver

Đọc source local ScopeWeaver `d999b19c0221680ffb32d84592510d820babafd4`:

- `db/tasks.go` (`Enqueue`, `Dequeue`) và `db/task_queue_test.go`: persistent FIFO,
  giữ bootstrap và thứ tự khi enqueue lặp. Dream làm tương ứng.
- `server/goals.go` (`admitTaskWhen`, `reconcileConcurrency`) và `server/manager.go`:
  chặn admission khi đủ slot. Dream dùng PG lock và subprocess cho phù hợp Python/proxy
  global hiện tại; Weaver điều phối Engine trong server, không dùng cấu trúc subprocess này.
- `server/task_control.go`: Weaver có pause/resume, task/intent control và batch control.
  Gói này chưa port đầy đủ những route đó, chưa thêm MainAgent/Auto/Pentest hay terminal rerun.

## Kiểm thử và việc tiếp theo

`backend/tests/test_task_manager.py` kiểm tra API/auth, FIFO/idempotency, rollback,
admission cạnh tranh, owner/job lock, lỗi/cancel, mất connection, process thực bị kill,
resume không chạy lại Goals và shutdown. `test_proxy_scope.py` dùng proxy port 0 với HTTP
server loopback để kiểm tra listener thực cùng scope/redirect/CONNECT.
Không gọi model provider hoặc Juice Shop để kiểm chứng gói này.

Đã bổ sung task control, API đọc đầy đủ, SSE và manual jobs; xem
[hoàn tất sáu bước](CORE_API_COMPLETION_2026-11-04.md). Batch/intent control theo Weaver
là hạng mục ngoài sáu bước này, chưa port trong gói hiện tại.
