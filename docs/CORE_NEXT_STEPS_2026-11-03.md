# Dream: việc cần làm tiếp trước Front End

> **MainAgent và task nguồn, 2026-11-04:** đã bổ sung task chat độc lập Engine,
> conversation/turn/checkpoint bền vững, directive tới đúng process planner/worker,
> và direct-source Fact/Finding/evidence chỉ đọc. Coverage giữ nguyên. Contract và
> giới hạn hiện tại: [MAINAGENT_SOURCE_TASKS.md](MAINAGENT_SOURCE_TASKS.md).

> **Hoàn tất sáu bước API/core, 2026-11-04:** đã nối TaskManager/control, full data
> reads/export, durable SSE và Reporter/Retester jobs thành luồng HTTP có kiểm thử
> pause/resume, mất kết nối và backend restart. Không dừng ở graph-only nữa. Các mục
> lịch sử "chưa có API evidence/report/events/jobs" bên dưới đã được thay thế. Xem
> [CORE_API_COMPLETION_2026-11-04.md](CORE_API_COMPLETION_2026-11-04.md) cho contract hiện tại.

> **Graph APIs, 2026-11-04:** đã có Asset Graph tổng quát, asset/coverage theo task,
> exploration graph, node/asset details, neighbors/references/task links và history
> qua API có auth/phân trang. Chưa xây UI hay event stream. Coverage giữ nguyên;
> xem [GRAPH_READ_API.md](GRAPH_READ_API.md). Phần đọc full traffic/evidence/report
> và chạy Reporter/Retester qua API vẫn còn.

> **Task control, 2026-11-04:** đã có pause/resume/stop qua API, control bền vững
> tới process sống sót sau restart, chờ drain trước Resume và giữ checkpoint/deadline.
> Stop kết thúc với status `stopped`; coverage không đổi. Còn API đọc graph/evidence/report,
> sự kiện live và các mục parity khác. Xem [TASK_CONTROL.md](TASK_CONTROL.md).

> **TaskManager, 2026-11-04:** đã thêm tạo/Start task qua API, FIFO PostgreSQL,
> giới hạn managed task, subprocess riêng và nhận diện process bị ngắt/sống sót sau
> scheduler restart. CLI/API dùng chung runner. Chưa có pause/stop đầy đủ hay tiếp quản
> handle OS của process sống sót; xem [TASK_MANAGER.md](TASK_MANAGER.md).

> **JSONL history, 2026-11-03:** đã thêm export snapshot đầy đủ qua CLI/API cho
> task/intent/session/conversation, giữ PG làm nguồn chính; xem
> [JSONL_HISTORY.md](JSONL_HISTORY.md). Không thêm schema JSONB trùng hoặc đổi resume/coverage.

> **Registry đầy đủ 5 nhóm, 2026-11-03:** backend đã có tạo custom agent, sửa/version
> prompt, model profile, tool/skill/MCP bindings, hội thoại và trigger jobs. Xem
> [AGENT_REGISTRY.md](AGENT_REGISTRY.md). Chưa có UI hay task lifecycle API đầy đủ;
> các mô tả code-static trong mốc lịch sử dưới đây đã được thay bằng runtime registry.

Cập nhật 2026-11-03, Asia/Saigon. Bản chính `dream#2/dream`, HEAD khi rà soát
`5a2ce51`, cộng thay đổi Docker/tài liệu trong lượt này. Đây là kế hoạch triển khai
dựa trên source hiện tại; các mục ghi chưa làm không phải tính năng đã có.

> **Gói số 1 sau đối chiếu, 2026-11-03:** đã thêm dừng Worker khi đủ goal,
> report_evidence_version, từ chối save theo version bằng chứng cũ và đánh dấu report
> cần viết lại trong context/export. Người dùng yêu cầu giữ nguyên coverage; hoãn mọi
> thay đổi cách đếm và phân loại nội dung Fact. Xem [GOAL_REPORT_COMPLETION.md](GOAL_REPORT_COMPLETION.md).
> Các cập nhật phía dưới là lịch sử từng mốc; không đọc chúng như trạng thái mới nhất.

> **Cập nhật liên kết bằng chứng, 2026-11-03:** Đã đối chiếu dự án tham chiếu và thêm optional
> traffic_refs, trace_refs cho command, snapshot/binding có order/version cùng transaction
> với finding; Worker append, Reporter/Retester đọc copy đã lưu, export giữ bằng chứng.
> Xem [FINDING_EVIDENCE_CONTRACTS.md](FINDING_EVIDENCE_CONTRACTS.md) cho điểm giống/khác.
> Chưa sửa coverage hoặc report freshness/concurrent saves; đây là các phần còn lại mục 3.

> **Cập nhật một phần mục 3, 2026-11-03:** Retester có proof từ kết quả tool trong
> phiên hiện tại, kiểm điều kiện fixed, chốt sau khi phiên hoàn tất, lưu cannot_confirm
> khi lỗi/timeout/cancel và re-confirm finding nếu lỗi tái xuất hiện. Xem
> [RETEST_CONTRACTS.md](RETEST_CONTRACTS.md). Còn liên kết proof của Finding ban đầu,
> phân biệt chưa test/lỗi trong coverage, report freshness/ghi cạnh tranh, rồi mục 4 API.

> **Cập nhật mục 2, 2026-11-03:** Đã có PostgreSQL checkpoint, owner/fence, deadline
> persisted và CLI `--resume` cho task mới. Theo yêu cầu người dùng, đã thay review/skip
> theo cách giữ hội thoại: bỏ tail tool thiếu kết quả, thêm `Continue execution.` để model tiếp tục.
> Pending task không tự replay; model vẫn có thể chọn lại thao tác. Đã thử kill process thật.
> Xem [TASK_RECOVERY.md](TASK_RECOVERY.md) cho phạm vi/giới hạn. Chưa có pause/resume
> API hoặc chuyển đổi task/checkpoint legacy. Mục tiếp theo là bằng chứng/Retester/report.

> **Cập nhật sau khi triển khai mục 1, 2026-11-03:** Đã thêm operator history vào
> PostgreSQL cho 5 vai trò, live CLI `--trace` và replay `--logs`/`--intent` có cursor.
> Đã thử đọc từ container mới sau khi container ghi bị xoá. Xem
> [AGENT_HISTORY.md](AGENT_HISTORY.md) cho cách dùng và giới hạn. Tại mốc hoàn thành
> mục 1, checkpoint vẫn trong RAM; trạng thái mới của mục 2 được cập nhật ở trên. Phần mô tả
> hiện trạng dưới đây giữ mốc lúc lập kế hoạch để đối chiếu yêu cầu ban đầu.

## Đang dùng được

- Chạy task mới qua CLI: Goals → Planner → hàng đợi intent → Workers → lưu kết quả.
- Goal proof bắt buộc chỉ ra Fact/Finding cùng task và lý do; có đọc context/trace
  đã ghi theo intent. Đây chưa phải hệ thống kiểm chứng nội dung bằng chứng hoàn chỉnh.
- Giới hạn thời gian, dừng worker/lệnh con và lưu trạng thái việc dang dở.
- Scope URL/port/CIDR và redirect; key URL giữ case của path/query.
- Reporter/Retester có đường chạy; Reporter tự chạy vẫn mặc định tắt.
- Gói Docker ngày 2026-11-03: compose truyền số Worker, cờ Reporter/timeout;
  bind thư mục làm việc và CA proxy ra host để giữ file qua container `--rm`.

Mốc kiểm thử code gần nhất trong tracking: 81/81 đạt trên Linux ngày 2026-10-31.
Lượt này không chạy lại bộ test Python hoặc benchmark pentest. Kiểm tra Docker mới
được ghi riêng bên dưới; không dùng số test cũ để chứng nhận chức năng chưa triển khai.

## 1. Lưu và xem lịch sử từng agent — làm tiếp ngay

Hiện `agents/_shared.py` vẫn dùng `MemorySaver`; `activity` chỉ ghi một số sự kiện
như shell/result/planner round. Chưa có đầy đủ hội thoại của mỗi phiên agent.

Cần làm:

- Ghi phiên Goals/Planner/Worker/Reporter/Retester và từng sự kiện model/tool vào
  PostgreSQL, gắn task, intent/finding, phiên và thứ tự bước rõ ràng.
- Giữ nội dung model thực sự trả về, tên/đầu vào/kết quả tool, thời gian và lỗi;
  không tuyên bố có suy luận nội bộ mà provider không trả về.
- CLI có chế độ xem trực tiếp và đọc lại theo task/intent, có phân trang; không in
  cấu hình chứa API key. Phân biệt phần hiển thị rút gọn với dữ liệu đã lưu.
- Giữ riêng lịch sử cho người vận hành với trace chia sẻ giữa các agent; không
  tự bỏ bộ lọc thinking của các tool tra cứu chéo hiện có.

**Xong khi:** kết thúc/xoá container rồi vẫn đọc lại được phiên, ghép đúng tool call
và tool result của từng intent; kiểm tra được nhiều Worker đồng thời, lỗi và timeout.
Lưu log chưa đồng nghĩa có checkpoint để chạy tiếp.

## 2. Khôi phục task sau khi Dream bị tắt

Cần lưu trạng thái hội thoại cần cho lần gọi model kế tiếp, cùng thời hạn task,
phiên đang sở hữu task và lý do kết thúc. Bổ sung đường CLI chạy tiếp task đang dở.

- Nhận diện intent `running` mất worker; giữ nguyên Fact/Finding đã commit.
- Chặn hai process cùng chạy một task và chặn worker cũ ghi sau khi mất quyền sở hữu.
- Xử lý tool bị ngắt: giữ hội thoại đầy đủ, bỏ batch cuối thiếu kết quả,
  cho model tiếp tục; không có bước review/skip trong luồng resume. Model có thể chọn
  lại thao tác; resume không bảo đảm network side effect exactly-once.
- Không tự cấp lại toàn bộ thời gian, đổi task timeout thành achieved hoặc chạy
  lại Goals để tạo thêm mục tiêu cho một task đang phục hồi.

**Xong khi:** cố ý dừng process ở các điểm gọi model/gọi tool/ghi kết quả, mở lại
đúng task, giữ graph/log đã commit, không tự replay pending task. Không hứa chống mọi
Finding/thao tác trùng mà model có thể quyết định tạo lại sau resume.

## 3. Làm chắc bằng chứng, Retester và báo cáo

- Finding liên kết rõ request/response hoặc command output chứng minh nó; không
  suy rằng mọi traffic của task đều thuộc một finding.
- Phân biệt việc đã kiểm tra, chưa chạy và bị lỗi. Chốt hợp đồng coverage trước khi
  thay cách đếm; giữ direct anchors, không tự kế thừa mọi asset từ intent.
- Retester chỉ kết luận fixed khi target/đăng nhập/điều kiện kiểm tra vẫn hoạt động;
  timeout, mất quyền và target chết phải là chưa xác nhận. Sửa trạng thái finding
  khi một lần retest sau phát hiện lỗi tái xuất hiện.
- Report có bước tái hiện, tác động, bằng chứng, cách sửa và giới hạn kiểm tra.
  Evidence thay đổi cần nhận diện report cũ, tránh ghi đè cạnh tranh không kiểm soát.

**Xong khi:** có test các trường hợp chưa probe, response mơ hồ, target chết, mất auth,
retest tái xuất hiện; report không tự biến chúng thành an toàn/fixed/thành công.

## 4. API quản lý task để Front End gọi

Hiện API chỉ có health/tasks/dashboard. Cần service làm chủ việc tạo/chạy/dừng task;
tiếp đó pause/resume, retest, xuất report và theo dõi sự kiện. Cần đường đọc graph,
intent detail, lịch sử agent, bằng chứng và report, có cursor và quyền truy cập phù hợp.

Proxy hiện dùng state chung trong process: phải giới hạn một Engine mỗi process
hoặc tách proxy theo task trước khi cho chạy nhiều task song song qua API.

**Xong khi:** điều khiển một task từ API từ đầu đến cuối, reconnect đọc được sự kiện
đã lỡ, lỗi của task này không làm dừng hoặc trộn dữ liệu task khác.

## 5. Chạy thử thực tế rồi mới kết luận core đủ dùng

Dùng cùng goal, model, budget và phiên bản Juice Shop khi so sánh; lưu snapshot
config không chứa secrets. Dùng task mới và trạng thái target ban đầu tương đương.
Đánh giá finding có bằng chứng, báo nhầm/trùng, phần chưa test, chất lượng remediation,
thời gian, model usage khi có ghi nhận, và độ ổn định; không chỉ đếm challenge solved.

**Xong khi:** có run thực tế tái hiện được và đối chiếu report với bằng chứng. Unit/
integration tests không chứng nhận model tìm được nhiều lỗ hổng hoặc report chính xác.

## Phần mở rộng sau các mục trên

Tool/skill pentest chuyên dụng; registry bật/tắt tool theo agent; MCP và browser;
profile/retry/failover cho model; MainAgent và các chế độ Auto/Pentest mở rộng.
Nếu mục tiêu là bổ sung toàn bộ các chế độ đó thì các mục này còn cần đối chiếu riêng. Không
cần triển khai hết chúng để có core CLI/API đủ dùng cho một Front End ban đầu.

## Kiểm tra Docker đã thực hiện ngày 2026-11-03

- `docker compose config --quiet` đạt, không in cấu hình/secrets.
- Hai lần `compose run --no-deps --rm` với image local có sẵn, chỉ chạy Python
  stdlib: lần một xác nhận env `DREAM_AUTO_REPORT=1`, timeout 37, Workers 2 được
  truyền vào và ghi marker ở workdir/proxy dir; lần hai đọc đúng marker rồi xoá
  đúng hai file test tự tạo. Không ghi đè file người dùng.
- Không khởi chạy agent/model, không kết nối DB ứng dụng, không gửi request target;
  không sửa `.env`, không xoá volume. Hai thư mục runtime đã được `.gitignore` loại.
- Phần sửa chỉ bảo vệ file cho các lần chạy sau; không khôi phục file đã mất trong
  container cũ. Bật auto Reporter vẫn cần cấu hình `DREAM_AUTO_REPORT=1` có chủ đích.
