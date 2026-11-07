# Lưu và xem lịch sử từng agent

Triển khai ngày 2026-11-03 cho `dream#2/dream`, mục 1 của kế hoạch core.

> **Cập nhật JSONL:** đã có xuất toàn bộ snapshot qua CLI/API, lọc task/intent/session,
> tool names/call/result IDs, không bị giới hạn 100 records. Xem
> [JSONL_HISTORY.md](JSONL_HISTORY.md). JSONB đã có trong PG; checkpoint không đổi.
> Các mô tả chưa có API ở mốc lịch sử bên dưới được bổ sung bởi registry/JSONL APIs.

## Cách dùng qua Docker CLI

Thêm `--trace` vào lệnh chạy goal/retest/report-findings hiện có để xem trực tiếp.
Hoặc đặt `DREAM_TRACE=1` trong `.env`; compose đã truyền biến này vào container.
Mặc định `DREAM_TRACE=0`: không in nội dung agent chi tiết, nhưng vẫn ghi lịch sử DB.

Đọc lại task #4 (thay ID bằng task thực tế của bạn):

```powershell
docker compose run --rm dream python -m dream.main --logs 4
docker compose run --rm dream python -m dream.main --logs 4 --intent 12
docker compose run --rm dream python -m dream.main --logs 4 --intent 12 --format json --limit 50
```

Đọc tiếp bằng `next_after_id` của trang trước:

```powershell
docker compose run --rm dream python -m dream.main --logs 4 --after-event 150 --limit 50 --format json
```

`has_more=true` nghĩa còn sự kiện trên snapshot truy vấn hiện tại. Khi chạy đang
diễn ra, có thể dùng cursor cuối để đọc thêm dù trang trước `has_more=false`.
`--after-event` là exclusive; `--limit` từ 1 đến 100. Giữ cùng bộ lọc khi đi tiếp.
`--intent` kiểm ID/kind/task, không cho đọc intent task khác. Không kết hợp `--logs`
với chế độ chạy goal/retest/export report. `--logs` không gọi model nhưng startup
vẫn bootstrap schema/migration giống các lệnh CLI khác.

Xuất dữ liệu đầy đủ vào workdir đã mount bền vững:

```powershell
docker compose run --rm dream python -m dream.main --logs 4 --format json --out /app/dream-work/task4-agent-log-page.json
```

Đây là một trang; dùng cursor để lấy trang tiếp theo nếu cần. File tương ứng ở
`./dream-work` trên host, đã được Git ignore. Text/trace console chỉ hiển thị preview
tối đa 2.000 ký tự mỗi sự kiện; JSON chứa dữ liệu đã lưu đầy đủ của trang.

## Dữ liệu được ghi

- Mỗi lần gọi agent qua CLI/Engine tạo một `agent_sessions`: role, task, intent/finding,
  phase, thời gian bắt đầu/kết thúc, trạng thái và cờ `log_complete`.
- Goals, mỗi round Planner/final, mỗi Worker/settlement, mỗi Reporter và Retester
  có phiên riêng. Một intent có thể có nhiều phiên; không dùng số slot `work#N`
  làm danh tính intent. Code tích hợp ở `main.py`, `engine/engine.py`, `reporter.py`.
- `agent_events` ghi input đầu phiên, input thực gửi model, response model hoàn chỉnh,
  tool start/end/error, lỗi model và kết thúc phiên. Có run ID/parent run ID; tool
  start/end/error ghép bằng run ID. AIMessage/ToolMessage giữ các tool-call IDs mà
  LangChain trả về, nội dung, metadata và usage khi provider cung cấp.
- Không ghi serialized provider configuration, invocation params hoặc API-key config.
  Có lưu model-returned reasoning khi nó thực sự nằm trong message; không lấy được
  suy luận nội bộ provider không trả. Không ghi token chunks theo từng ký tự hay raw
  wire payload. Object ngoài JSON được biểu diễn thành chuỗi; NUL bị scrub theo quy
  ước DB hiện có. Đây không phải bản sao byte-for-byte của giao thức provider.
- Console ra stderr, replay text/JSON ra stdout hoặc `--out`. Nội dung được JSON-escape
  trước khi hiển thị, tránh thực thi escape/control characters từ output target.
- Lịch sử có thể chứa credential/payload của target hoặc dữ liệu tool đọc được, giống
  traffic evidence; dành cho người vận hành, cần bảo vệ DB/file log khi chia sẻ.

## Đúng thứ tự, lỗi và giới hạn

- Writer khoá theo task trước khi cấp event ID và ghi trong transaction. Sự kiện từ
  các session cùng task commit theo thứ tự ID, tránh cursor bỏ qua một ID còn chưa
  commit. Unique session/kind/run ID ngăn lặp callback; task và owner được kiểm tra.
- `completed` chỉ nghĩa lần gọi agent trả về bình thường, không chứng nhận goal đạt,
  Finding đúng hoặc Reporter vượt qua mọi bước kiểm tra sau invocation.
- Tool bị harden/guard chuyển lỗi thành chuỗi/dict có thể kết thúc bằng `tool_end`;
  cần đọc output, không coi sự kiện này tự chứng minh probe thành công.
- `interrupted` gồm cancel/time/step budget; `error` cho lỗi khác. Nếu process chết
  trước khi đóng phiên thì còn `running`, **không chứng minh agent còn sống**.
- Ghi log được chờ tối đa 2 giây mỗi thao tác; dọn phiên trong tối đa 2,5 giây.
  Có thể thêm thời gian cleanup sau cutoff. Nếu ghi lỗi, in warning, đánh dấu history
  incomplete khi còn cập nhật DB được và tiếp tục công việc chính. Sau lỗi đầu,
  không cố ghi từng callback tiếp theo vào DB; vẫn có thể echo trực tiếp.
- DB hỏng hoặc process kill có thể làm thiếu log; không có spool/outbox bảo đảm
  không mất sự kiện. Nếu không cập nhật được trạng thái cuối, phiên có thể còn running.
- Metadata phiên trả tối đa 100 phiên gần nhất, có `session_summaries_truncated`.
  Event pagination vẫn đầy đủ; mỗi event cũng kèm role/owner/phase/trạng thái phiên.
- Operator log ở bảng riêng, không nhập vào `activity` và không được thêm vào tool
  tra cứu chéo giữa các agent. Bộ lọc thinking hiện có vẫn giữ nguyên.
- Chỉ các invocation đã tích hợp wrapper mới ghi; gọi trực tiếp builder `.ainvoke`
  từ code ngoài cần dùng `invoke_agent` để có cùng hành vi.

## Nâng cấp và phần chưa làm

`schema.sql` tạo hai bảng/index mới idempotent. Không đổi hay backfill activity,
Fact/Finding, proof, scope, coverage hoặc bằng chứng task cũ. Mở app lần kế tiếp
sẽ bootstrap bảng trên DB đang cấu hình; lượt triển khai này chỉ dùng DB test riêng.
Container `--rm` không xoá log đã commit trong PostgreSQL; vẫn cần giữ volume DB.

**Operator history không phải checkpoint.** Gói tiếp theo đã bổ sung checkpoint
PostgreSQL và CLI `--resume` cho task mới: xem [TASK_RECOVERY.md](TASK_RECOVERY.md).
Không dựng checkpoint bằng cách replay log. Log cũ trước khi thêm tính năng không
thể được dựng lại đầy đủ; không coi trang rỗng là task chưa kiểm thử.
API/operator UI và policy retention cho log chưa được triển khai. Không có benchmark
LLM/target thật trong gói này.

## Kiểm chứng

`tests/test_agent_logging.py` dùng LangGraph/callbacks/tools thật, model lập trình
sẵn và PostgreSQL riêng. Kiểm input/response/provider-reasoning được trả về, không
dump config secret; tool pairing, lỗi model/tool, cancel, role/owner/task isolation,
cursor và nhiều intent song song, dedup, NUL, CLI đọc lại từ process khác, input CLI
sai, opt-in echo, preview giữ nguyên payload, lỗi ghi log không đổi kết quả agent.

Có smoke test hai container `--rm` với PostgreSQL test ngoài container app: container
đầu ghi session/model events với live trace; container mới dùng CLI `--logs` đọc đủ
4 sự kiện và nội dung sau khi container đầu đã xoá, với model config cố ý không hợp lệ
để xác nhận replay không gọi provider. Không gửi request Juice Shop hoặc target khác.

Kết quả cuối ngày 2026-11-03: **95/95 đạt** trên Linux Python 3.12 + PostgreSQL
16-alpine + mitmproxy (32,489 giây); Windows Python 3.11 + PostgreSQL 17.6 test riêng:
**91 đạt, 4 proxy test skip** (64,470 giây). Gồm 14 test mới (8 PostgreSQL, 6 không
cần DB) và toàn bộ regression trước đó. `--help`, compose config và AST parse 64 file
Python đạt; 96 bytecode file có sẵn giữ nguyên. Hai DB test đã được dọn/dừng.
