# Chạy tiếp task sau khi Dream bị ngắt

Triển khai 2026-11-03 cho `dream#2/dream`, mục 2 của kế hoạch core.
Điều chỉnh cùng ngày theo yêu cầu người dùng: resume hội thoại theo cách giữ nguyên lịch sử,
không yêu cầu kiểm tra/skip thủ công khi tool chưa có kết quả.

## Cách dùng

Các task mới được tạo sau bản này lưu checkpoint Worker vào PostgreSQL. Khi process
bị tắt, dùng lại đúng database, source/image/dependencies và thư mục làm việc đã mount:

```powershell
docker compose run --rm dream python -m dream.main --resume 4 --trace
```

Thay 4 bằng task ID. Không truyền lại `--goal`/`--desc`: mục tiêu, phạm vi và các
Fact/Finding đã lưu vẫn giữ nguyên. Có thể dùng `--workers` để chọn số slot chạy.
Không chạy lại Goals. Task terminal (`achieved`, `timeout`, `stalled`, `failed`) không
được tự mở lại. Task cũ chưa có runtime ready, hoặc bị ngắt giữa bước khởi tạo
Goals, chưa được hỗ trợ resume; vẫn đọc/export dữ liệu được, muốn chạy cần task mới.

Nếu process khác còn giữ task thì lệnh báo đang có owner và không bắt đầu kiểm thử.
Lệnh đọc `--logs`/export vẫn dùng được. Không có cơ chế force-steal hay pause API.

## Khi nào được chạy tiếp?

- Chưa có checkpoint: khởi động intent từ mandate và graph hiện tại, kể cả có log cũ.
  Giữ nguyên Fact/Finding và log đã lưu; không dựng hội thoại từ log best-effort.
- Có hội thoại chưa hoàn tất: giữ các message đầy đủ, thêm `Continue execution.`,
  bắt đầu lại vòng model từ đúng thread. Không đưa lại overview đầu vào hội thoại cũ.
- Lời gọi tool ở cuối chưa có kết quả: bỏ message gọi tool đó khỏi hội thoại hoạt động,
  rồi cho model quyết định bước tiếp theo. Không lấy pending task cũ để thực thi lại.
  Với nhiều tool song song, nếu mới có một phần kết quả thì bỏ cả batch cuối khỏi
  hội thoại hoạt động để tránh cặp call/result thiếu. Checkpoint cũ và log vẫn giữ nguyên.
- Checkpoint đã hoàn tất nhưng chưa kịp cập nhật intent: đánh dấu intent done, không
  gọi model lại. Intent done/blocked/exhausted bình thường không tự mở để làm lại.
- `running` bị bỏ lại hoặc `stopped` vì toàn run bị ngắt: được kiểm tra phục hồi.
  `kill_work` của Planner không tự trở thành yêu cầu resume.
- Checkpoint không đọc được, hết timeout đọc hoặc khác phiên bản thư viện: báo lỗi
  runtime/database để sửa đúng môi trường. Đây không phải yêu cầu xác nhận tool dở.

Có thể đọc lịch sử intent khi cần:

```powershell
docker compose run --rm dream python -m dream.main --logs 4 --intent 12 --format json
```

Chỉ cần `--resume <task_id>`; đã bỏ cờ `--ack-interrupted` và bước review/skip.
Intent từng bị bản trước đưa vào `review_ids` được mở lại khi resume; danh sách này
được dọn. Cột DB giữ lại để tương thích schema. Các deny constraint do người vận hành
đã chủ động skip trước đây vẫn giữ nguyên, không tự xoá quyết định cũ.

Đối chiếu dự án tham chiếu: `ResetRunningIntents`,
`agent/worker.go::Resume` và Norma `v0.4.3`
[`cleanResumed`](https://github.com/Autumn-27/norma/blob/v0.4.3/agentcore/agentcore.go#L361-L392).
Dream dùng checkpoint PostgreSQL/LangGraph; không đổi sang định dạng JSONL.
Giống ở cách tiếp tục hội thoại và xử lý tool thiếu kết quả, không tuyên bố toàn bộ
lifecycle/budget đã giống dự án tham chiếu.

## Thời gian còn lại

`task_runtime` lưu thời điểm bắt đầu và deadline tuyệt đối theo đồng hồ database.
Deadline bắt đầu khi vào Engine, sau khởi tạo Goals, như luồng CLI trước đó. Thời
gian process/container tắt vẫn tính vào budget. Resume không dùng lại toàn bộ giá trị
`DREAM_DEADLINE` mới; intent đã claim cũng giữ `run_started_at`/`run_deadline_at` cũ.
Budget ban đầu không giới hạn vẫn được giữ nguyên khi config về sau thay đổi.

Nếu task đã hết giờ trong lúc bị ngắt, resume chỉ chốt trạng thái timeout/achieved
từ dữ liệu đã lưu, không dựng agent/probe hoặc cấp một cửa sổ kiểm thử mới. Khi đang
chạy, cửa sổ settlement cũng được lưu; không lặp lại grace bằng cách restart process.
Checkpoint/cleanup/ghi trạng thái có thể cần thêm thời gian dọn cuối, không phải hard
real-time. Các timeout/cancellation trước đó vẫn áp dụng.

## Cách thực hiện trong code

- `task_runtime`: token owner, heartbeat, phase, thời gian bắt đầu/deadline/grace,
  workdir và lý do dừng. Owner giữ advisory lock trên một
  connection PostgreSQL riêng suốt run; task khác có lock khác. Heartbeat kiểm
  connection/token, cập nhật timestamp best effort nếu không vướng Store transaction.
  Connection lock là nguồn xác định ownership, không dùng TTL để cướp task.
- `recovery.TaskOwner` quản lý vòng đời. Store thuộc owner dùng `FencedPool`: mọi lần
  acquire có transaction/row share lock và kiểm token. Owner mới đổi token sau khi
  writer hợp lệ cũ đã commit/rollback; Store cũ không được trả về raw pool để viết muộn.
  Heartbeat/verify phát hiện mất connection/token sẽ dừng run. Helper cleanup có bound.
- Tool async đã harden giữ owner tại thời điểm tạo và kiểm lại trước chạy; HTTP và
  shell kiểm thêm ngay trước send/spawn. Control đồng thời chặn quyền thao tác của
  owner đã chết. Không undo được request đã gửi; DB ownership và network side effect
  không thể trở thành một transaction duy nhất.
- `checkpoints.PostgresCheckpointSaver` triển khai async protocol cần cho graph:
  snapshot đầy đủ và pending writes, thread/namespace/checkpoint/task scope, metadata
  và write indices theo LangGraph. Dùng serializer của LangGraph, không pickle fallback.
  Worker/settlement và Retester được gọi với durability sync. Checkpoint lỗi không
  fallback im lặng về RAM trong Store PostgreSQL thật.
- `worker_resume_input` làm sạch phần hội thoại cuối chưa đủ kết quả. Engine gửi input
  mới có `RemoveMessage(REMOVE_ALL_MESSAGES)` + lịch sử giữ lại + `Continue execution.`.
  LangGraph bắt đầu từ pre-model hook, không chạy lại các pending task từ snapshot cũ.
- Fingerprint `langgraph`, `langgraph-checkpoint`, `langchain-core` phải khớp khi đọc
  checkpoint. Không tự chuyển đổi snapshot qua phiên bản khác. Workdir phải đúng
  đường dẫn cũ; vẫn cần giữ file tương ứng trong mount, không chỉ giữ tên đường dẫn.
- Planner tạo round mới, đọc graph/todos/constraints hiện tại thay vì khôi phục một
  round cũ. Goals không chạy lại. Worker tiếp tục hội thoại/pinned mandate của intent.
  Reporter còn thiếu report được xếp lại khi resume task còn thời gian và auto-report
  bật. Chưa có outbox/report evidence-version; report đã có không được tự xác minh lại.
- Retester CLI lấy owner riêng, dùng thread mới cho từng lần retest; không trộn hội
  thoại lần trước. Manual `--report-findings` cũng lấy owner, từ chối chạy đồng thời
  với run khác cùng task. Chưa có resume riêng cho một phiên Retester/Reporter.
- Session log còn running khi process cũ mất được chuyển interrupted/incomplete;
  không tự chế tool result bị thiếu. Log operator vẫn riêng với graph trace.

## Hợp đồng cho code gọi Engine

CLI tự tạo owner bao quanh Goals, Engine và export. `Engine.run(resume=True)` với
Store PostgreSQL thật cũng lấy owner nếu chưa có; Retester tương tự. Nếu đã có owner
thì Engine phải dùng chính Store đó, không chạy nhầm task khác trong context.

Store đã bị gắn fence không được dùng sau khi owner đóng; muốn đọc dữ liệu sau run
hãy tạo Store mới từ raw pool hoặc đọc trong context owner. Tool đã gắn owner cũ
không được tái dùng cho run mới. Raw Store/pool là API thấp cho bootstrap/query/test;
code service/API quản lý task về sau phải dùng các luồng owned này, không tự bỏ fence.
Yêu cầu PostgreSQL session connection trực tiếp; không dùng advisory session lock
qua PgBouncer transaction pooling. Một owner giữ thêm một connection trong pool.

## Giới hạn

- Không bảo đảm exactly-once với target. Không tự replay pending task cũ, nhưng model
  có thể chọn gọi lại cùng thao tác bằng tool call mới. Chưa có đối chiếu trạng thái
  target, nhật ký từng thao tác để chống lặp, hoặc semantic dedup mọi Finding.
- Tool tự mở socket/bỏ proxy hoặc đồng bộ chặn event loop vẫn cần sandbox/cancellation
  phù hợp. Process bị SIGKILL bên ngoài Docker có thể để lại child command; kiểm tra
  và dừng tiến trình cũ trước khi resume. Container kill trong
  kiểm thử dừng toàn bộ process của container.
- Chưa có pause/resume API, lưu hàng đợi steer/kill hay scheduler đầy đủ, model failover,
  UI/operator management, checkpoint pruning/retention/quota hoặc archive/import.
- Snapshot có thể chứa dữ liệu/credential target như log/evidence; bảo vệ DB. Giữ
  cùng source/image khi resume. Mẫu test chỉ dùng model lập trình sẵn và SQL/local
  effect; chưa kiểm chứng chất lượng/cost của model thật hay benchmark pentest.
- Recovery mới không làm các hợp đồng proof/coverage/Retester/report tự đầy đủ hơn;
  mục tiếp theo vẫn là bằng chứng, kết luận và report.

## Kiểm chứng

`tests/test_recovery.py` và fixture process local kiểm: tiếp tục model sau tool đã lưu;
checkpoint hoàn tất; bỏ tail tool thiếu kết quả, kể cả batch song song có kết quả một
phần; cho phép model chọn thao tác mới; khôi phục review list của bản cũ; không có
checkpoint vẫn giữ graph/log; runtime khác vẫn báo lỗi; task/owner
isolation và stale Store/tool; mất connection; transaction chậm không gây mất owner
giả; deadline task/intent không reset; legacy/initializing bị từ chối; runtime-version
guard; CLI flags sai. Có kill process thật trước và trong tool, sau khi Fact đã commit:
CLI mới tiếp tục cả hai trường hợp. Model scripted không chọn lặp thao tác, Fact/goal
vẫn đúng một bản; điều này không chứng nhận model thật sẽ không lặp thao tác.

Smoke Docker dùng PostgreSQL test riêng: container cũ ghi checkpoint rồi bị `docker
kill`; container mới dùng CLI resume hoàn thành task, Fact vẫn đúng một bản. Không
gọi provider hoặc target. Kết quả bản review/skip trước khi đổi policy: Linux **108/108
đạt**; Windows **104 đạt, 4 proxy test skip**. Kết quả sau thay đổi này được ghi trong
entry mới nhất của `CHANGE_TRACKING.md`; không dùng số cũ để chứng nhận policy mới.
