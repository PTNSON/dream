# Dream: rà soát core trước khi triển khai UI — 2026-11-04

**Cập nhật sau bản vá: CR-01 và CR-02 đã được sửa; đủ nền để bắt đầu UI MVP.**
Phần 2 giữ bằng chứng lỗi ban đầu và ghi rõ cách khắc phục bên dưới. Các điều kiện
ID/DTO/approval ở phần 3 vẫn cần làm theo màn hình/phạm vi triển khai. Những tính năng
như model failover, Pentest agent chuyên biệt và token streaming có thể phát triển sau;
không cần đợi đủ mọi tính năng của Weaver mới bắt đầu UI Dream.

**Phạm vi đã chốt với người dùng:** Dream phục vụ nội bộ; giai đoạn này không xây
đăng nhập, tài khoản, JWT hay phân quyền và không coi CR-04 là việc chặn UI. Ưu tiên
ID/DTO/error nhất quán, tạo task chống trùng khi retry và các luồng nghiệp vụ đầy đủ.
Các API hiện vẫn có shared-token guard; khi dựng kết nối frontend/backend cần xử lý
cấu hình nội bộ để UI dùng được các route này mà không thêm bước đăng nhập cho người dùng.

Rà soát này áp dụng cho code hiện tại của **Dream**, gồm cả các thay đổi chưa commit.
Các tài liệu hoàn tất từng đợt trước đây mô tả phạm vi đã triển khai; báo cáo này bổ sung
các lỗi và điều kiện nghiệm thu vừa kiểm chứng. Đây là rà soát khả năng tích hợp UI và
độ đúng của core, chưa phải đánh giá an toàn toàn bộ repository hay chứng nhận production.

## 1. Những phần đã có và có thể triển khai UI

| Luồng UI | Core hiện có | Điều kiện khi tích hợp |
| --- | --- | --- |
| Tạo task, chọn nguồn, Start/hàng đợi | Tạo atomic; FIFO bền vững; giới hạn task; process riêng; nguồn trực tiếp tối đa 8 task. | Form hiện nhận goal, description, workers, start, source_task_ids; chưa có cấu hình scope/model/deadline riêng trong request tạo task. |
| Tiến độ, Pause/Resume/Stop | Owner/fence, checkpoint PostgreSQL, deadline giữ nguyên qua resume, drain/ack và khôi phục trạng thái process. | Hiển thị riêng execution_state và kết quả status; đợi ack thay vì coi HTTP 202 là đã dừng. |
| Chat MainAgent theo task | Hội thoại/turn được lưu; request_key chống gửi lặp; chạy nền sau khi client ngắt; xem trạng thái, lịch sử, hủy turn và session/tool logs. | CR-01/CR-02 đã sửa, có regression. Dừng chat và dừng task là hai thao tác riêng. |
| Dùng kết quả task nguồn | Fact/Finding, evidence snapshot, trace/output worker terminal; provenance; source parents và goal proof. | Read-only, chỉ nguồn trực tiếp; không tự kế thừa scope/coverage. Quan hệ là tham chiếu sống, không phải bản sao lưu trọn task nguồn. |
| Task/asset/exploration graph | Phân trang node/edge, filter, chi tiết, liên kết task/asset, lịch sử và ID string ở các graph reader. | Dùng cursor từng loại và giữ provenance; không coi graph toàn cục là coverage của một task. |
| Lịch sử và cập nhật live | Agent sessions/events, JSONL export, outbox PostgreSQL, SSE replay/cursor/reconnect. | SSE hiện truyền thay đổi đã lưu; chưa phải stream từng token câu trả lời model. |
| Finding, traffic, bằng chứng | Index/detail, evidence binding snapshot có version, trace và artifact reads. | Có paging; không dựng chứng cứ chỉ từ preview. Nội dung đã capture có giới hạn, không bảo đảm toàn bộ raw body gốc. |
| Report/Retest | Đọc/export; job thủ công, idempotency, cancel/recovery; report freshness; verdict/proof retest. | Hiển thị stale/inconclusive/interrupted; không tự chạy lại job chưa rõ tác động. |
| Registry/settings | Agent, prompt phiên bản, profile model, tool/skill/MCP bindings, custom conversation và triggers. | Đây là cấu hình thực thi hiện có; chưa có task-level snapshot toàn bộ cấu hình hay model failover chain. |

Hợp đồng chi tiết: [task manager](TASK_MANAGER.md), [task control](TASK_CONTROL.md),
[MainAgent/source tasks](MAINAGENT_SOURCE_TASKS.md), [graph](GRAPH_READ_API.md),
[API dữ liệu/job/SSE](CORE_API_COMPLETION_2026-11-04.md), [registry](AGENT_REGISTRY.md).

## 2. Hai lỗi core đã sửa sau rà soát

### CR-01 — MainAgent scheduler có thể chết sau một lỗi polling DB — P1

- **Đã sửa:** outer service retry/backoff 0,5–5 giây; poll timeout 5 giây, drain/cancel
  runner trước retry, log exception của runner; health trả 503 khi starting/retrying/stopped.
  Có regression poll lỗi khi idle và khi model đang chạy, giữ interrupted thay vì replay;
  một message mới vẫn hoàn tất trên cùng scheduler, khóa/connection được nhả sau shutdown.
- **Vị trí:** [task_chat.service](../backend/dream/task_chat.py), [app lifespan/health](../backend/api/main.py).
- **Đã xác nhận trước bản vá:** inject đúng một `asyncpg.ConnectionDoesNotExistError` vào lần acquire
  đầu của vòng polling khiến `service()` kết thúc bằng exception, không retry. Lifespan
  khởi tạo task scheduler một lần, không giám sát/tạo lại khi nó kết thúc.
- **Ảnh hưởng:** sau lỗi tạm thời, API có thể vẫn nhận và lưu message nhưng không còn
  consumer xử lý; turn ở queued. `/api/health` chỉ trả `ok: true`, không phản ánh lỗi này.
  Dữ liệu chưa mất; restart API có thể khởi tạo lại consumer.
- **Yêu cầu khắc phục ban đầu:** retry có backoff cho lỗi hạ tầng, cleanup active runners theo đúng
  token/fence, ghi log lỗi task con, và health/readiness phản ánh scheduler bị dừng.
- **Nghiệm thu:** một lần poll lỗi rồi DB hồi phục; scheduler tiếp tục xử lý turn mới mà
  không restart API, không chạy trùng turn; cancel/shutdown vẫn kết thúc hữu hạn.
- **Có để sau UI được không?** Có thể làm layout chat song song; phải sửa trước nghiệm
  thu chat chạy nền/reconnect. UI polling hoặc nút retry không thay được consumer đã chết.

### CR-02 — `applied` chưa bảo đảm agent đã nhận nội dung hint/steer — P1

- **Đã sửa:** active hints được đọc lại từ DB trong mỗi overview/Planner round; Worker
  hook pull pending/applied commands của đúng task/intent. Steer có message ID ổn định
  trong synchronous checkpoint nên crash trước checkpoint được đọc lại, sau checkpoint
  không chèn lặp. Kill còn hiệu lực ở hook sau restart; pending command không bị reject
  sớm khi resume chưa cài worker. Ack commit trước RAM notify/cancel; rollback không có
  hiệu ứng giả. Không thay state API hoặc hứa model/tool effects exactly-once.
- **Regression:** kill process owner thật sau deliver/trước hook và sau hook checkpoint,
  resume qua TaskOwner/Engine/worker thật; kiểm tra model input, checkpoint, hint và state.
- **Vị trí:** [deliver](../backend/dream/task_directives.py),
  [Engine triggers/steering](../backend/dream/engine/engine.py),
  [graph_overview](../backend/dream/storage/exploration.py).
- **Đã xác nhận trên PostgreSQL trước bản vá:** tạo hint và steer cho worker local, gọi `deliver()`;
  DB chuyển cả hai sang applied nhưng nội dung chỉ được đưa vào `_triggers`/`_steer`
  trong RAM. Tạo Engine mới trên cùng Store: `deliver()` không lấy lại chúng; prompt
  round mới không chứa text hint, steering queue trống.
- **Ảnh hưởng:** restart/crash giữa lúc ack delivery và lúc agent dùng prompt làm mất
  chỉ đạo khỏi đầu vào agent dù DB còn lưu nó. Planner dùng phiên mới mỗi round;
  active hint cũng chưa tự được đưa lại vào các round sau. Không nên hiển thị applied
  thành “Planner/Worker đã xử lý xong”. Các mutation goal/intent đã commit vẫn còn trong
  graph; không kết luận mọi directive đều mất dữ liệu.
- **Yêu cầu khắc phục ban đầu:** định nghĩa rõ accepted/delivered/consumed; lưu hoặc tái dựng nội dung
  chưa được consumer xác nhận theo task/intent và owner. Nếu hint có hiệu lực xuyên round,
  đưa active operator hints vào context bền vững, có cơ chế hết hiệu lực/thay thế. Steer/kill
  cần quy tắc replay và kiểm tra worker còn phù hợp; không hứa exactly-once tác động ngoài.
- **Nghiệm thu:** crash sau delivery, trước planner call và trước worker hook; resume vẫn
  nhận đúng nội dung hoặc trả trạng thái interrupted/rejected có lý do. Rollback delivery
  không tạo ack giả. Bổ sung regression qua process thật cho khoảng crash này.
- **Có để sau UI được không?** Sửa trước khi cam kết “chat để chỉ đạo task bền vững”.
  Màn hình xem lịch sử và hiển thị trạng thái yêu cầu có thể triển khai trước.

## 3. Việc làm cùng UI hoặc trước khi mở cho người dùng

| Mã | Thiếu/khác biệt đã kiểm tra | Thời điểm và cách xử lý |
| --- | --- | --- |
| CR-03 | ID metadata chưa thống nhất: task create/execution trả JSON number; graph/read/chat có nhiều ID string. Với task ID `9007199254740993`, response number bị làm tròn thành `9007199254740992` trong JS Number. | **Chốt sớm cùng API client.** Chuẩn hóa ID metadata bigint thành decimal string ở response/request cần thiết; giữ nguyên raw payload nội dung. Dữ liệu ID nhỏ hiện tại chưa bị lỗi này. Chỉ `String(id)` sau `res.json()` không phục hồi được số đã mất chính xác. |
| CR-04 | Khi đã cấu hình token, GET `/api/tasks` và `/api/dashboard` vẫn trả 200 không cần Authorization; GET execution trả 401. Frontend hiện gọi hai route cũ không có token. | **Ngoài phạm vi hiện tại theo lựa chọn của người dùng: hệ thống nội bộ, không làm auth/login/RBAC.** Không chặn UI vì mục này. Vẫn dùng task-list/read APIs có paging cho chức năng mới; xử lý shared-token guard hiện có ở lớp kết nối/cấu hình nội bộ, không dựng thêm flow đăng nhập. |
| CR-05 | Managed child có stdin DEVNULL; `approve` mode không được cài approver nên từ chối lệnh shell. Compose lab mặc định `allow`; CLI tương tác có console approver. Chưa có approval request/decision API. | **Nếu UI cần duyệt từng lệnh thì phải bổ sung backend cùng màn hình duyệt.** Cần queue/decision, hết hạn, cancel, ownership và audit. Nếu MVP dùng cấu hình lab hiện có thì chưa cần tính năng này; UI phải thể hiện đúng mode, không đặt nút Approve giả. Không tự đổi mode để làm test qua. |
| CR-06 | Nhiều success response OpenAPI chưa khai báo schema DTO cụ thể; lỗi not-found/validation/conflict chưa đồng nhất giữa các nhóm API. | **Làm cùng UI client.** Chốt DTO/ID/cursor/error cho các màn hình đầu; thêm response_model và contract checks. Client phải hiểu 400/401/409/422/503 hiện có; không sinh types chỉ từ OpenAPI rồi coi là đầy đủ. |
| CR-07 | Chat/job có request_key, nhưng tạo task chưa có idempotency key. Retry POST tạo task sau timeout có thể tạo task thứ hai. | **Làm cùng form tạo task.** Trước mắt không tự retry POST; disable submit khi đang gửi và hiển thị trạng thái không xác định. Nên bổ sung idempotency server trước khi bật retry tự động hoặc quy trình nhiều client. |
| CR-08 | CreateTask chưa nhận typed scope, per-task deadline hay model profile. Scope được khởi tạo từ luồng Goals; constraints là hướng dẫn bằng prompt, không thay thế scope policy. | **Chỉ bổ sung nếu UI có các control đó.** MVP dùng goal/description và cấu hình hiện tại được. Nếu muốn form scope allow/deny độc lập, cần lưu/validate/enforce scope ở core và kiểm tra lại coverage; không chỉ thêm field trên giao diện. |
| CR-09 | Dependencies Python chủ yếu là `>=`; suite hiện phát cảnh báo `create_react_agent` deprecated. Chưa có CI workflow/lockfile backend trong repo. Đã có schema bootstrap/migrations/version guards nhưng chưa có quy trình release/backup-restore đã diễn tập. | **Trước bản phát hành lặp lại được.** Pin/lock bộ dependency đã kiểm tra, thêm CI và migration/restore rehearsal trên bản sao. Có thể xây UI trước; test xanh trên venv hiện tại chưa bảo đảm một lần build tương lai vẫn giống nhau. |

## 4. Có thể để sau MVP

| Tính năng | Giá trị và giới hạn hiện tại |
| --- | --- |
| Model failover, quota/cost, giới hạn LLM chung | Đã có profile theo agent và retries; chưa có failover chain, budget token/cost bền vững hay semaphore cho toàn bộ loại agent. Task/manual operations/chat có giới hạn riêng; không diễn giải DREAM_MAX_OPERATIONS thành trần chung mọi lời gọi LLM. Bổ sung trước khi chạy quy mô lớn hoặc bán theo quota. |
| Token streaming | SSE và lịch sử model/tool đã đủ làm tiến độ thực thi; streaming từng token là mở rộng UX, cần contract delta/final/reconnect riêng. |
| Auto/Pentest chuyên biệt như Weaver | Không cần để vận hành Goals → Planner → Workers. Registry/custom agents là nền mở rộng; Pentest agent phụ cần hợp đồng chạy/job, tool/scope, quyền ghi và coexistence rõ ràng nếu bổ sung sau. Không gắn nhãn một conversation thành một orchestration mode đã hoàn chỉnh. |
| Retention/archive/GC, vận hành quy mô lớn | Chưa có policy tổng thể cho event/log/traffic/artifact hoặc dashboard metrics/alerts. Làm sau UI MVP local; cần xử lý trước khi vận hành dài hạn với dữ liệu lớn. Không xóa evidence đang được binding/proof tham chiếu. |
| Compaction bằng model, context nâng cao | Hiện có history trimming và cold-graph digest. LLM summarization, tìm kiếm ngữ nghĩa, source snapshot/pinning hoặc nguồn đệ quy là tính năng thêm; không phải lỗi vì chưa giống Weaver. |
| Nhiều người dùng, project/tenant, RBAC | Shared-token local deployment chưa cần. Phải thiết kế core phân quyền/cách ly dữ liệu trước khi thêm UI nhiều tài khoản; chỉ login ở frontend không đủ. |

## 5. Quy tắc UI cần giữ để không làm sai nghĩa core

1. Dùng task-list/read APIs có paging cho màn hình mới, với cấu hình kết nối nội bộ đã chốt.
   Đừng lấy dashboard legacy
   làm contract cho toàn bộ màn hình quản lý.
2. Status kết quả task, execution_state, trạng thái job/chat và trạng thái directive là
   các lớp riêng. HTTP 202 chỉ xác nhận nhận yêu cầu. `applied` hiện là Engine nhận delivery.
3. Khi reconnect: lấy cursor trước snapshot, tải snapshot, replay sự kiện sau cursor;
   dùng ID để deduplicate rồi refetch dữ liệu liên quan. Lưu cursor cho SSE có Bearer auth;
   native EventSource không cung cấp header Authorization tùy ý, nên dùng fetch stream
   hoặc BFF/session phù hợp. Không đưa token server vào biến public của frontend.
4. Giữ ID dạng string trong state/URL/key; không Number()/parseInt() ID bigint. Phân biệt
   metadata ID và số/nội dung trong payload gốc. Cho tới khi CR-03 được sửa, không tuyên bố
   mọi route đều an toàn với bigint chỉ nhờ type assertion TypeScript.
5. Source results phải có nhãn task nguồn/read-only. Không cộng nguồn vào coverage, không
   tự mở rộng scope. Xóa nguồn có thể làm context tham chiếu không còn truy cập được.
6. Coverage đo asset local trong scope đã có Fact/Finding liên quan; **không phải phần trăm
   đã kiểm thử hết lỗ hổng**, cũng không phải phần trăm tiến độ task. `_coverage` không đổi.
7. MainAgent stop hủy turn chat, task Stop dừng task; job cancel có trạng thái riêng.
   Với interrupted, cho xem lịch sử và thao tác tiếp tục có chủ đích; không replay tác động
   tool ngoài một cách ngầm định.
8. Report stale, retest inconclusive và log_complete=false cần hiển thị thành trạng thái
   có nghĩa; không biến thành “thành công” chỉ vì endpoint trả 200.

## 6. Kiểm chứng trong lượt rà soát này

### Sau bản vá CR-01/CR-02

- Full Windows suite: **273 test / 363.675s: 269 đạt, 4 skip** vì thiếu optional mitmproxy.
- Nhóm MainAgent/source/recovery bản cuối: **20/20 đạt, không skip**, 88.564s. Gồm
  polling DB lỗi khi model đang chạy, health/retry/cleanup, runner lỗi không replay,
  hint qua các round, rollback không notify/cancel giả, deferred resume claim và kill
  đã applied. Process owner thật được kill trước hook và sau hook checkpoint; resume
  xác nhận correction còn trong model input/checkpoint với đúng một message ID.
- Upgrade schema trước bản vá → schema mới chạy **hai lần**, giữ nguyên applied directive
  và payload. Chỉ thêm index cho worker command reads, không đổi state/column contract.
- Parse **115 Python files** gồm runtime/API/tests; OpenAPI **79 paths**; `_coverage`
  AST và bytecode có sẵn giữ nguyên. Không chạy lại Linux suite trong lượt sửa này.
- Baseline/logs: `backend/.venv/mainagent-fixes-20261104-172239/`, gồm `full-tests.log`,
  `final-focused-tests.log`, `static-and-upgrade-checks.json`. Lượt sửa dùng database riêng
  trên port 55442; không áp schema lên DB ứng dụng, không gọi provider/target thật.

### Bằng chứng lượt rà soát trước bản vá

- Đã chạy lại toàn bộ unittest trên PostgreSQL tách biệt: **266 test trong 306.293s,
  262 đạt, 4 skip** vì Windows venv không có optional mitmproxy. Không có test fail.
  Bốn proxy test chưa được chạy lại trên Linux trong lượt này; kết quả Linux ở đợt trước
  là bằng chứng lịch sử, không cộng vào lượt mới. Xem [CHANGE_TRACKING](../CHANGE_TRACKING.md).
- **4/4 audit probes tái hiện đúng các khoảng thiếu**: mất delivery hint/steer khi tạo lại
  Engine, scheduler thoát sau lỗi polling, bigint response và legacy reads bỏ qua token.
  “Probe OK” nghĩa là tái hiện được lỗi đã mô tả, không có nghĩa đã sửa lỗi.
- Parse AST **88 file Python runtime/API**, sinh OpenAPI **79 paths**. Có **87 success
  responses chưa có JSON schema shape cụ thể**; static check không thay contract test.
- AST `_coverage` bằng baseline trước khi thêm MainAgent/source tasks.
- Evidence local: `backend/.venv/ui-readiness-audit-20261104-170806/` chứa
  `full-suite.log`, `readiness-probes.log`, `static-inventory.json` và log PostgreSQL;
  script probe tại `backend/.venv/ui_readiness_probes.py`. Manifest ghi SHA-256 các file
  runtime/API được đọc, để định danh trạng thái code đang dirty.
- Chỉ sử dụng test schemas/database riêng, scripted models, local fixtures và fault
  injection. Không gọi provider/target thật, không sửa runtime, UI, `.env` hay DB ứng dụng.
  Chưa kiểm chứng chất lượng mô hình thật, long soak/load và hành vi UI trong trình duyệt.

## 7. Thứ tự triển khai đề xuất

1. **Đã vá CR-01/CR-02 cùng regression recovery.** Tiếp theo chốt ID DTO CR-03,
   lỗi API và request_key cho tạo task cùng client mới. CR-04 không thuộc phạm vi hiện tại.
   Không cần viết lại Engine hoặc đổi coverage.
2. **UI MVP:** task list/create/detail + lifecycle → lịch sử/SSE → graph/Findings/evidence
   → MainAgent/chỉ đạo → report/retest jobs → registry/settings. DTO/error/idempotency
   và scope/approval controls nào được chọn thì làm backend cùng màn hình tương ứng.
3. **Nghiệm thu:** chạy API/backend restart trong khi chat/task/job đang chạy; reconnect
   từ cursor cũ; kiểm tra trạng thái và tác động đã commit, rồi smoke test trên lab được
   chỉ định với provider thực. Sau đó hoàn thiện release/backup/monitoring theo phạm vi
   local hay triển khai nhiều người dùng đã chọn.

**Có thể bắt đầu UI với hai bản vá delivery/scheduler hiện có.** Các mục mở rộng ở
phần 4 có thể lên backlog riêng; các điều kiện ở phần 3 vẫn cần chốt cùng UI.
