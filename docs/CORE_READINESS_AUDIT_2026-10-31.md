# Rà soát core Dream so với ScopeWeaver

> Ma trận dưới là audit lịch sử 2026-10-31, không phải trạng thái hiện tại. Đối chiếu
> lại source sau các gói đã triển khai, đủ 32 nhóm và khác biệt còn lại, nằm tại
> [WEAVER_IMPLEMENTATION_REVIEW_2026-11-03.md](WEAVER_IMPLEMENTATION_REVIEW_2026-11-03.md).

Ngày đánh giá: **2026-10-31**, múi giờ Asia/Saigon.

> **Cập nhật 2026-11-03 — liên kết finding/bằng chứng:** Optional refs, ordered snapshots,
> atomic finding+bindings, append version và reader/export riêng theo finding đã có.
> Đối chiếu source Weaver và khác biệt lưu trữ tại
> [FINDING_EVIDENCE_CONTRACTS.md](FINDING_EVIDENCE_CONTRACTS.md). Chưa có edit/reorder/GC,
> report freshness hay thay coverage; không thay ma trận lịch sử bên dưới.

> **Cập nhật 2026-11-03 — Retester:** Có kết quả tool mới theo phiên làm proof,
> điều kiện fixed/đối chứng/auth, kết luận staged rồi chốt cùng trạng thái finding,
> lỗi/timeout/cancel thành cannot_confirm; tái hiện lại re-confirm finding. Xem
> [RETEST_CONTRACTS.md](RETEST_CONTRACTS.md). Chưa tự chứng minh nội dung proof,
> đổi coverage hoặc làm report freshness; ma trận audit bên dưới vẫn là mốc cũ.

> **Cập nhật 2026-11-03 — khôi phục task:** Task mới có checkpoint Worker PostgreSQL,
> owner lock/fence, thời hạn lưu DB và CLI resume. Policy mới theo Weaver: bỏ tail tool
> thiếu kết quả rồi cho model tiếp tục, không yêu cầu review/skip thủ công.
> Đã kiểm bằng kill process/container và giữ nguyên Fact đã commit. Xem
> [TASK_RECOVERY.md](TASK_RECOVERY.md). Chưa có API lifecycle/pause, legacy resume,
> exactly-once side effects hoặc checkpoint migration qua runtime khác.

> **Cập nhật 2026-11-03 — lịch sử agent:** Đã thêm bảng phiên/sự kiện operator riêng,
> ghi model/tool cho Goals/Planner/Worker/Reporter/Retester qua CLI/Engine, xem trực
> tiếp `--trace` và đọc lại `--logs` có cursor/filter intent. Xem
> [AGENT_HISTORY.md](AGENT_HISTORY.md). C21 được cải thiện; không thay checkpoint RAM,
> chưa có resume/API trace hoặc bảo đảm ghi log không mất khi DB/process lỗi.

> **Cập nhật 2026-11-03 — Docker và việc tiếp theo:** Compose đã giữ workdir/proxy CA
> ra host và truyền cờ Reporter/timeout/số Worker; đã kiểm tra bằng hai container tạm.
> Hội thoại vẫn trong RAM, chưa có khôi phục task hay API điều khiển mới. Thứ tự
> triển khai và điều kiện hoàn thành tại [CORE_NEXT_STEPS_2026-11-03.md](CORE_NEXT_STEPS_2026-11-03.md).
> Ma trận dưới vẫn là snapshot audit ngày 2026-10-31.

> **Cập nhật sau audit — Gói 3 (2026-10-31):** Đã giữ scheme/host/port của URL,
> thêm rule host_port/CIDR, chặn HTTP khi scope trống và kiểm tra từng redirect.
> HTTP/proxy/coverage dùng cùng matcher; scope mới lưu theo task. Đã sửa key URL
> giữ path/query case, migration giữ ID/anchor và không tự tách kết quả lịch sử.
> Xem [SCOPE_ASSET_CONTRACTS.md](SCOPE_ASSET_CONTRACTS.md). C02/C03/C26 được cải thiện,
> chưa có path-prefix scope, DNS pinning hay sandbox egress cho shell. Ma trận dưới
> vẫn là snapshot audit ban đầu, không phải trạng thái sau các gói sửa.

> **Cập nhật sau audit — Gói 2 (2026-10-31):** Đã chặn tạo/nhận việc và probe mới
> khi hết giờ; giới hạn chờ Planner, Goals, Retester và lượt lưu cuối; sửa prompt
> kết thúc; huỷ worker cả giai đoạn chuẩn bị/lưu cuối và dọn tiến trình con của shell.
> Xem [DEADLINE_CANCELLATION.md](DEADLINE_CANCELLATION.md). C12/C13 và phần timeout
> của C05/C17 đã được cải thiện; vẫn chưa có khôi phục task sau crash, pause/resume,
> deadline lưu bền vững hoặc API điều khiển. Ma trận bên dưới giữ nguyên mốc audit.

> **Cập nhật sau audit — Gói 1 (2026-10-31):** Đã triển khai goal proof bắt buộc/atomic,
> direct lineage, finding parent, frontier total chính xác, lookup context cho Worker và
> truy xuất worker output/trace theo cursor/step ID. Xem hợp đồng và giới hạn tại
> [AGENT_CONTEXT_CONTRACTS.md](AGENT_CONTEXT_CONTRACTS.md). Bộ test triển khai: 40/40 pass
> trên PostgreSQL test riêng. Ma trận và dấu vân tay bên dưới là **snapshot trước gói 1**;
> C06/C09/C11 đã được cải thiện nhưng chưa được chứng nhận parity toàn nhóm. Scope,
> recovery, Reporter versioning và API lifecycle vẫn còn trong backlog; phần deadline
> được cập nhật trong gói 2 ở trên.

## Kết luận

Dream đã có kiến trúc để thực hiện một lượt kiểm thử qua CLI: hai graph trong PostgreSQL, Goals → Planner → hàng đợi intent → Worker → ghi kết quả → đánh thức Planner. Retester và Reporter cũng đã có implementation. Đây là nền tảng dùng được cho thực nghiệm; backend chưa hoàn chỉnh để làm hệ thống điều hành task qua Front End như Weaver.

Trong **32 nhóm hợp đồng được chọn cho lượt audit này**, có **6 nhóm có luồng cơ bản rõ trong source**, **20 nhóm mới đáp ứng một phần**, **6 nhóm chưa có implementation tương ứng**. Đây là checklist về chức năng, không phải tỷ lệ kiểm thử thành công hay chứng nhận tương đương từng nhánh. Không quy đổi các mục “một phần” thành 50% rồi công bố một phần trăm hoàn thiện tổng thể.

Về vai trò/chế độ agent, Dream hiện có **5/8 vai trò tiêu biểu đang đối chiếu**: Goals, Planner, Worker, Retester, Reporter. Ba phần chưa có là MainAgent cho người vận hành, Auto, và Pentest/custom conversational runtime. Auto/Pentest là các chế độ hội thoại có thể dùng chung runner; số tên agent không đo được độ hoàn chỉnh của orchestration.

**Ưu tiên trước Front End:** state machine và recovery; dữ liệu goal/evidence đúng; deadline/cancellation thật sự có giới hạn; cấu hình/artifact bền vững; service/API điều hành task. Không cần port mọi tính năng của Weaver mới bắt đầu một Front End tối thiểu, nhưng cần chốt và kiểm chứng các hợp đồng này trước.

## Baseline và giới hạn kiểm chứng

- Bản chính do người dùng xác nhận: `C:\Users\MKhang\Desktop\dream#2\dream`.
- Dream HEAD: `a39a4b265012b957e8b991ffd53b68b72dfa47ba`, **cộng working tree chưa commit**, gồm sửa coverage/derived_from, Reporter và tests. Chỉ checkout HEAD sẽ không có đủ các thay đổi đã audit.
- Weaver: `C:\Users\MKhang\Desktop\weaver\scopeweaver`, HEAD `d999b19c0221680ffb32d84592510d820babafd4`. Đọc implementation; không dùng thư mục learning chưa được Git theo dõi làm chứng cứ hành vi.
- Workspace `C:\Users\MKhang\Desktop\dream\dream` là bản khác, chưa chứa các sửa và Reporter nói trên. Kết luận trong tài liệu này không áp dụng nguyên trạng cho bản đó.
- Dấu vân tay source Dream: SHA-256 `a55676eb193bb700970dffc898debc7326f252ef3026774a7d5ab26ac89d3250`, trên 56 file: Python trong `backend/dream`, `backend/api`, `backend/tests`; cộng schema, requirements, Dockerfile và compose. Thuật toán: sắp đường dẫn tương đối POSIX; nối path UTF-8 + NUL + bytes file + NUL; hash SHA-256. Không bao gồm secrets, bytecode, báo cáo hoặc tài liệu audit.
- Phạm vi: backend, orchestration, vai trò/prompt/tool agent, dữ liệu/evidence, vận hành và API. Không audit Front End, không mở rộng bộ tool pentest, không scan/probe target, không gọi LLM provider.
- Đây là rà soát source và kiểm tra hợp đồng cục bộ, chưa phải audit mọi nhánh của hai hệ thống hoặc benchmark trên cùng model/target.

## Kiến trúc đang có

```mermaid
flowchart TD
    CLI[CLI: tạo exploration] --> Goals[Goals: constraints, scope, goals]
    Goals --> Engine[Engine asyncio: một task trong process]
    Engine --> Planner[Planner: phiên mới mỗi lần wake]
    Planner --> Queue[PostgreSQL: intent open]
    Queue --> Workers[N Worker: atomic claim]
    Workers --> Graph[PostgreSQL: assets, facts, findings]
    Graph -->|finding / worker done| Planner
    Workers --> Hands[HTTP / shell / file / api-recon]
    Hands --> Proxy[mitmproxy: traffic cấp task]
    Proxy --> Evidence[PostgreSQL: evidence]
    Graph -->|callback nếu bật auto-report| Reporter[Reporter: tổng hợp và lưu Markdown]
    CLI --> Retester[CLI Retester]
    Graph --> Export[Markdown / JSON export]
    API[FastAPI: 3 GET endpoint] --> Graph
```

Điểm quan trọng: API hiện đọc database; API chưa sở hữu một TaskManager để start/stop/resume Engine. PostgreSQL giữ graph nhưng hội thoại Worker/Retester nằm trong `MemorySaver` của process. Hai loại persistence này phục vụ các mục đích khác nhau.

## Ma trận 32 nhóm core

Ký hiệu: **Có** = luồng cơ bản đã hiện diện, vẫn cần các gate tích hợp; **Một phần** = thiếu hành vi đáng kể so với baseline; **Thiếu** = chưa thấy đường chạy tương ứng. Nguồn D/W được liệt kê cuối tài liệu.

| ID | Nhóm hợp đồng | Trạng thái | Dream so với Weaver và phần còn lại | Nguồn |
| --- | --- | --- | --- | --- |
| C01 | Hai graph và persistence | Có | Asset graph + exploration graph, bridge anchors, PostgreSQL, transaction ở các thao tác kết quả. Kiến trúc lõi đã hiện diện. | D1, D2; W1 |
| C02 | Canonical asset và hierarchy | Một phần | Có upsert/parent chain cho 5 loại. Lowercase toàn URL gây gộp path phân biệt hoa thường; registrable domain chỉ lấy hai nhãn; thiếu mô hình thuộc tính/ownership phong phú của Weaver. | D3; W2 |
| C03 | Scope và coverage | Một phần | Giữ semantics theo task đã chọn: asset task chạm tới, Fact/Finding anchor. Weaver lấy tập asset khớp scope, có by-type/untested và source tasks. Hai số coverage không so sánh trực tiếp được. | D2, D3; W3 |
| C04 | Anchor kết quả và cạnh causal | Có | Explicit result asset IDs, validation cùng task, transaction, Fact → Intent và migration cạnh cũ đã có. Không tự suy toàn bộ asset của intent là đã test. | D1, D2 |
| C05 | Goals decomposition và constraints | Có | Có agent tách outcome, lưu constraint/scope trước goal và fallback goal/scope khi LLM không tạo đủ. Scope fallback vẫn có giới hạn được đánh giá ở C26. | D4; W4 |
| C06 | Chứng minh goal / kết thúc task | Một phần | Tool cho bỏ evidence ID; store chưa kiểm loại/task của node bằng chứng trước khi ghi proves, reason chưa được lưu, update goal và ghi edge không cùng transaction. Acceptance chủ yếu dựa prompt. | D2, D5; W5 |
| C07 | Planner wake, debounce, heartbeat | Có | Async event + concrete finding/done triggers + heartbeat + persistent round/todos. Tương ứng được luồng điều phối chính. | D6; W6 |
| C08 | Priority frontier và atomic claim | Có | Có `FOR UPDATE SKIP LOCKED`, priority và CAS kết thúc intent. Đây là bảo vệ claim đồng thời; recovery/lease được đánh giá riêng. | D2; W1 |
| C09 | Context/lineage của Planner | Một phần | Overview trả các payload rút gọn nhưng chưa có parents/yields/from_intent như prompt mô tả; node_detail chỉ trả node payload. Thiếu get_worker_output/full trace và list_untested_assets. | D2, D5, D7; W5 |
| C10 | Worker nhận một intent, ghi graph | Có | Intent và constraints được pin trong system prompt; graph tools bind intent; finding callback đánh thức Planner ngay. | D6, D7; W7 |
| C11 | Trao đổi thông tin giữa workers | Một phần | Có trace search và traffic reuse; worker chưa có list_findings/list_assets/node_detail/full trace reader. Trace search mặc định chỉ trả summary và ID. | D2, D5; W8 |
| C12 | Can thiệp kill/steer | Một phần | Có cancel và hàng đợi steer trong RAM; steer được lấy trước model step. Chưa có task pause/resume hoặc intent rerun/steer API, lịch sử điều khiển và fence ghi sau stop. | D6; W6 |
| C13 | Deadline, settlement, cancellation | Một phần | Có timeout intent, grace task và wrap-up; deadline chưa persist, planner/settlement chưa có outer timeout riêng. Cuối final prompt vẫn yêu cầu dispatch nếu idle/unmet; add_intent chưa bị runtime chặn lúc settling. Shell cancellation chưa dọn cây tiến trình. | D6, D9; W9 |
| C14 | Recovery sau restart | Thiếu | MemorySaver chỉ trong process; CLI không có resume exploration; chưa reclaim intent running bị bỏ lại. Weaver reload task, reset running intent và resume transcript. | D4, D8; W10 |
| C15 | MainAgent cho người vận hành | Thiếu | Chưa có agent nhận chỉ đạo, đọc tiến độ, thêm hint/goal, steer work trong task đang chạy. Không cản CLI một lượt; thiếu nếu muốn UI chat điều hành. | D4, D6; W11 |
| C16 | Auto/Pentest và custom conversational runtime | Thiếu | Chưa có conversation/session manager và custom agents tương ứng; các builder Dream cố định. Có thể để sau Core v1 nếu sản phẩm chỉ hỗ trợ autonomous task. | D7; W12 |
| C17 | Retester | Một phần | Có CLI kiểm một finding và verdict/history. Chưa có durable run lifecycle, tổng timeout, bằng chứng binding và API; prompt fixed yếu hơn tiêu chí control/prerequisites của Weaver. Store chưa chuyển dismissed về confirmed khi lần retest sau reproducible. | D6, D10; W13 |
| C18 | Reporter | Một phần | Có prompt remediation, 5 tool, exact finding ID, bounded session, save check và CLI tổng hợp. Mặc định auto tắt; chưa có transcript/compaction/recovery/version. API dashboard chưa trả report này. | D11; W14 |
| C19 | Traffic capture và truy xuất | Một phần | Có MITM, task-scope evidence, search/get. Capture body text tối đa 50.000 ký tự, không có blob/raw binary/pagination; global proxy state chưa phù hợp nhiều Engine chung process. | D12; W15 |
| C20 | Finding–evidence binding / version | Thiếu | Chưa có ordered refs, snapshot, role, evidence_version/report_version. Evidence liên quan finding hiện dựa node ID hoặc Reporter tự đối chiếu task traffic. | D11, D12; W16 |
| C21 | Transcript, activity và usage | Một phần | Có activity khi shell/result/planner round; chưa capture mọi LLM/tool step và terminal cause; không có durable transcript hay token/cost ledger theo phiên như Weaver. | D2, D8, D9; W17 |
| C22 | Prompt/tool/skill registry | Một phần | Prompt constants, tool lists Python và visibility constants; có skill loader/usage. Chưa có DB override, runtime binding/disable/defaults hoặc MCP/deferred tools. | D7, D13; W18 |
| C23 | Context compaction và cold graph | Một phần | Có trim_messages, output spill và digest nối summary. Chưa có context summarization/recovery tương ứng, graph minor/major/liveness, digest recompression; read_file không có offset để đọc phần sau giới hạn 200.000 byte. | D8, D14; W19 |
| C24 | LLM runtime | Một phần | Có max_retries/output cap, một model cache chung. Chưa có per-agent/task profile, fallback chain, circuit breaker, global concurrency cap và usage policy tương ứng. | D15; W20 |
| C25 | Workflow triggers / report scheduling | Một phần | Có finding callback + semaphore + map ID trong RAM. Chưa có outbox/job state/replay và trigger registry. Weaver có scheduler/watermark, nhưng hàng đợi của nó cũng có phần trong RAM; không kết luận Weaver exactly-once. | D6; W21 |
| C26 | Thực thi scope và constraints | Một phần | HTTP guard xét hostname, không giữ port/path/CIDR; redirect tự theo không recheck từng hop; scope trống cho qua. Shell guard không xét task scope; proxy lọc thứ được ghi chứ không chặn egress. Ràng buộc no-crash hiện chủ yếu ở prompt. | D3, D4, D9, D12; W22 |
| C27 | Service/API lifecycle task | Thiếu | Chưa có POST tạo task, queue manager, pause/resume/stop/rerun, job status hay admission cho nhiều task; CLI hiện sở hữu engine. | D4, D16; W6, W23 |
| C28 | API đọc dữ liệu và live events | Một phần | Chỉ health/tasks/dashboard. Chưa có full graph, finding report/PoC/state, evidence, trace, retest, cursor, SSE; dashboard gán target từ goal và không giữ đủ finding metadata. | D16; W23 |
| C29 | Deployment, cấu hình và artifacts | Một phần | Có Docker, DB volume, report output. Compose chưa forward nhiều flag, gồm auto-report; workdir/spill/PoC và proxy CA chưa được mount bền vững, mất khi container `--rm` bị xóa. Dependency chỉ có lower bounds, chưa có lock tái lập. | D17 |
| C30 | Kiểm thử hợp đồng và observability | Một phần | Có 27 tests tập trung sửa anchors/migration/Reporter; thiếu gates cho main engine lifecycle, API, crash/restart, scope redirect/CIDR, model lỗi và concurrency đa task. Health API hiện không tự kiểm khả năng phục vụ của pool/engine. | D18, D16; W24 |
| C31 | Auth, approval và interception | Một phần | Có CLI approver/denylist và tool exception wrapper. API chưa auth, approval chưa là durable entity/API; chưa có rule-based interception/review context như baseline. Cần chọn chính sách local-only hoặc auth trước khi thêm API điều khiển. | D9, D16; W22, W23 |
| C32 | Liên kết và kế thừa giữa task | Thiếu | Chưa có associated task sources/read-only inheritance hoặc task-template relationships tương ứng. Scope theo task hiện tại là lựa chọn hợp lý cho lab, nhưng không phải port chức năng này. | D1, D2; W25 |

## Sai lệch prompt cần sửa cùng hợp đồng dữ liệu

1. Planner được hứa `parents`, `yields`, `from_intent`, trong khi overview và node_detail chưa cung cấp chúng. Copy prompt không tạo ra dữ liệu mà agent cần.
2. Planner yêu cầu `parent_ids` có thể là finding, nhưng `add_intent` chỉ tạo cạnh khi parent là fact/goal/intent/begin. Finding parent hiện bị bỏ qua.
3. Planner nói chứng minh goal bằng finding/fact; tool schema cho thiếu evidence, store chưa kiểm loại node. Cần kiểm bằng code trước khi chuyển state, rồi ghi cả lý do và cạnh bằng chứng một transaction.
4. Final planner round vừa có “Do NOT dispatch new intents”, vừa kết thúc bằng “MUST produce at least one advancing intent” khi idle/unmet. Cần final-mode prompt nhất quán và runtime từ chối dispatch/probe mới trong settlement.
5. Retester hiện cho rằng bước PoC không còn chạy thì “appears remediated”. Cần tiêu chí như baseline: prerequisites tương đương, control hoạt động, không nhầm timeout/mất auth/target chết thành fixed.
6. Reporter đã yêu cầu remediation; thiếu report chi tiết ở lần chạy không đồng nghĩa chỉ thiếu system prompt. Phải kiểm cả cờ bật, trigger, session thành công, report được save, export và API trả đúng field.

## Các vấn đề ưu tiên trước Front End

### P0.1 — State machine, recovery, stop và deadline

Tạo application service/TaskManager làm chủ Engine. Persist task/run/intent lifecycle, deadline_at, terminal_reason và checkpoint/session. Khi restart, nhận diện work mất owner và cho resume có kiểm soát; không tự khẳng định network side effect exactly-once. Stop/cancel phải chặn claim mới, dọn subprocess/child process, drain writes và trả trạng thái rõ ràng. Mọi LLM/settlement await phải nằm trong budget/grace còn lại. Claim atomically hiện có là thành phần cần giữ.

Gate: crash giữa tool call, restart, cancel trong HTTP/shell/LLM và hết deadline khi model treo đều phải kết thúc trong giới hạn, không bỏ task ở running vô thời hạn và không phát sinh dispatch mới sau settling.

### P0.2 — Goal proof, coverage và graph context

Siết goal proof theo ID/kind/task/state, transaction và reason; chốt acceptance criteria theo task. Giữ explicit result anchors và Fact → Intent đã sửa. Cung cấp actual lineage/full trace cho Planner, list_untested_assets có filter/cursor, worker lookup finding/node/assets phù hợp.

Coverage hiện đo asset có kết quả được neo, không chứng minh đã chạy mọi test. Fact “chưa thực hiện vì hết budget” vẫn được đếm nếu neo asset. Cần tách trạng thái executed/partial/not_executed hoặc một chỉ số test-completion riêng, giữ compatibility cho dữ liệu cũ. Không tự backfill toàn bộ asset của intent thành tested.

Gate: một intent đa asset chỉ test một asset; fact chưa test; missing/invalid evidence; finding parent; hơn giới hạn overview; nhiều nhiệm vụ chung asset đều có fixture và kết quả kỳ vọng.

### P0.3 — Cấu hình thực sự tới runtime và dữ liệu tồn tại sau container

Compose đang liệt kê environment cụ thể và không mount root `.env` vào backend. `.env.example` có `DREAM_AUTO_REPORT`, nhưng compose không forward cờ này hoặc `DREAM_REPORT_TIMEOUT`. Do đó chỉ sửa root `.env` chưa bảo đảm Reporter tự chạy trong Docker; cần truyền env tương ứng, chẳng hạn compose mapping hoặc `run -e`, rồi kiểm tra **giá trị không nhạy cảm bên trong container**. Rà tương tự với CMD_ENABLED, WEBSEARCH, HEARTBEAT, WORKERS và các flag hỗ trợ khác.

Mount workdir/PoC/spill/checkpoint artifacts có chủ đích; thêm đường đọc file có offset/range. Khóa dependency cho môi trường thí nghiệm tái lập. Bổ sung health/readiness thực tế.

Gate: bật/tắt Reporter từ cùng cấu hình người dùng; tạo finding → report có remediation được save → export và API đọc được; xóa container dùng `--rm` vẫn còn artifact cần cho reproduction.

### P0.4 — Hợp đồng service/API cho Front End

Chốt DTO/schema, trạng thái lỗi và phân trang; tách route HTTP khỏi orchestration service và store. Tối thiểu cần:

- Tạo/liệt kê/xem task; start/pause/resume/stop và trạng thái job.
- Đọc graph/goals/intents/assets/findings đầy đủ, gồm report/PoC/state và asset ảnh hưởng thật.
- Đọc trace/traffic/evidence với cursor; SSE có event ID và đọc bù khi reconnect.
- Yêu cầu retest/report như job có trạng thái, retry và lỗi rõ ràng.
- Scope/constraints và approvals qua service boundary; quyết định auth hay chỉ bind local.

Không đặt background task dài trực tiếp vào vòng đời request rồi coi đó là queue bền vững. Proxy hiện dùng global state; phải chọn isolation mỗi task/process hoặc context attribution an toàn trước khi chạy nhiều task trong một service.

Gate: API test tạo task → start → quan sát → pause → restart backend → resume → stop; invalid transition/duplicate request có kết quả nhất quán. Hai task đồng thời không trộn runtime/evidence.

### P1 — Evidence, Reporter, Retester và runtime nâng cao

Thêm finding–traffic binding theo thứ tự, snapshot/hash, evidence_version/report_version và optimistic concurrency. Report mới cũ được nhận biết theo dữ liệu, không theo prompt; trigger/job có trạng thái lưu và retry sau restart. Retester cần context/history và verdict có ngưỡng bằng chứng. Capture đầy đủ activity/tool result/usage để điều tra task dừng sớm và so model. Mở rộng LLM routing/failover, compaction và global concurrency tùy nhu cầu.

### P2 — Sau Core v1 hoặc khi sản phẩm cần

MainAgent/chat điều hành, Auto/Pentest/custom agents, DB prompt/tool overrides, MCP/browser/deferred tools, company/assets enrichment, associated tasks và integrations. Có thể ưu tiên MainAgent sớm nếu Front End chắc chắn dùng chat làm giao diện chính. Bộ tool pentest chuyên biệt nằm ngoài phạm vi lượt này theo định hướng người dùng.

## Kiểm chứng thực hiện trong lượt này

- Chạy `backend/.venv/Scripts/python.exe -B -m unittest discover -s tests -v` từ backend: **27 test được phát hiện; 9 pass; 18 skip vì chưa cấu hình DREAM_TEST_PG_DSN; 0 fail**. Không sử dụng database ứng dụng. Kết quả 27/27 PostgreSQL của log cũ là lịch sử, không phải kết quả chạy lại hôm nay.
- Probe cục bộ gọi actual tool factories: Planner có 9 graph tools cơ sở; Engine còn gắn kill/steer. Worker có 7 graph tools; không có list_findings/node_detail/list_assets. Skill visibility: worker api-recon; planner rỗng.
- Schema `prove_goal` yêu cầu goal_id/reason, **không yêu cầu evidence_id**.
- Gọi actual `_in_scope` bằng store giả, không gửi request: scope host 172.17.0.1 vẫn cho URL port 9999; scope 10.0.0.0/24 từ chối member 10.0.0.5.
- Gọi actual canonical_asset_key: URL `/Admin` và `/admin` cùng method cho cùng key.
- Gọi actual `_render_round` với settling=True: prompt chứa cả cấm dispatch và yêu cầu dispatch khi idle/unmet.
- Các nhận xét về SQL, deployment, cancellation, proxy isolation và API được xác nhận bằng đọc source; chưa chạy crash/restart, database migration, Docker integration hoặc provider thực tế trong lượt này.

## Nguồn chính

Các số dòng thuộc working tree tại thời điểm audit; có thể dịch sau khi sửa code.

| Nguồn | File |
| --- | --- |
| D1 | [Schema Dream](<C:/Users/MKhang/Desktop/dream#2/dream/backend/schema.sql:8>) |
| D2 | [Exploration store](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/storage/exploration.py:40>) |
| D3 | [Asset store](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/storage/assets.py:23>) |
| D4 | [CLI và decomposition](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/main.py:75>) |
| D5 | [Graph tools](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/tools/graph.py:28>) |
| D6 | [Engine](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/engine/engine.py:130>) |
| D7 | [Planner prompt](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/prompts/planner.py:31>), [Worker builder](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/agents/worker.py:22>) |
| D8 | [Checkpointer và trim](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/agents/_shared.py:12>) |
| D9 | [Shell](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/tools/shell.py:26>), [HTTP](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/tools/web.py:26>), [Guard](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/guard.py:47>) |
| D10 | [Retest storage](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/storage/retest.py:23>), [Retester prompt](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/prompts/retester.py:3>) |
| D11 | [Reporter runner](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/reporter.py:15>), [Report store](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/storage/report.py:22>), [Reporter tools](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/tools/reporter.py:9>) |
| D12 | [Proxy](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/proxy.py:24>), [Evidence](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/storage/evidence.py:26>) |
| D13 | [Skill visibility](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/skillkit.py:73>) |
| D14 | [Cold graph](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/storage/coldgraph.py:82>), [File reader](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/tools/fs.py:36>) |
| D15 | [LLM factory](<C:/Users/MKhang/Desktop/dream#2/dream/backend/dream/llm.py:25>) |
| D16 | [Dashboard API](<C:/Users/MKhang/Desktop/dream#2/dream/backend/api/main.py:57>) |
| D17 | [Compose](<C:/Users/MKhang/Desktop/dream#2/dream/docker-compose.yml:34>), [Dockerfile](<C:/Users/MKhang/Desktop/dream#2/dream/backend/Dockerfile:32>), [Requirements](<C:/Users/MKhang/Desktop/dream#2/dream/backend/requirements.txt:1>) |
| D18 | [Test instructions](<C:/Users/MKhang/Desktop/dream#2/dream/backend/tests/README.md:1>) |
| W1 | [Weaver exploration store](<C:/Users/MKhang/Desktop/weaver/scopeweaver/db/exploration.go:197>) |
| W2 | [Weaver assets](<C:/Users/MKhang/Desktop/weaver/scopeweaver/db/assets.go:1>) |
| W3 | [Weaver coverage](<C:/Users/MKhang/Desktop/weaver/scopeweaver/db/task_scope.go:302>) |
| W4 | [Weaver Goals](<C:/Users/MKhang/Desktop/weaver/scopeweaver/agent/goals.go:69>) |
| W5 | [Weaver graph context/proof/tools](<C:/Users/MKhang/Desktop/weaver/scopeweaver/agent/tools.go:385>) |
| W6 | [Weaver Engine](<C:/Users/MKhang/Desktop/weaver/scopeweaver/server/engine.go:98>) |
| W7 | [Weaver Worker](<C:/Users/MKhang/Desktop/weaver/scopeweaver/agent/worker.go:349>) |
| W8 | [Weaver Worker tools](<C:/Users/MKhang/Desktop/weaver/scopeweaver/agent/tools_insert.go:645>) |
| W9 | [Weaver deadline](<C:/Users/MKhang/Desktop/weaver/scopeweaver/server/engine_timeout.go:14>) |
| W10 | [Startup recovery](<C:/Users/MKhang/Desktop/weaver/scopeweaver/server/server.go:270>), [Reclaim running intents](<C:/Users/MKhang/Desktop/weaver/scopeweaver/db/exploration.go:308>) |
| W11 | [Weaver MainAgent](<C:/Users/MKhang/Desktop/weaver/scopeweaver/agent/mainagent.go:88>) |
| W12 | [Conversational runtime](<C:/Users/MKhang/Desktop/weaver/scopeweaver/agent/chat.go:22>), [Agent prompt seeds](<C:/Users/MKhang/Desktop/weaver/scopeweaver/agent/promptcatalog.go:1>) |
| W13 | [Retester prompt](<C:/Users/MKhang/Desktop/weaver/scopeweaver/agent/retester.go:3>), [Retest workflow](<C:/Users/MKhang/Desktop/weaver/scopeweaver/server/finding_retests.go:62>) |
| W14 | [Reporter seed](<C:/Users/MKhang/Desktop/weaver/scopeweaver/server/orchestration.go:735>) |
| W15 | [Traffic store/tools](<C:/Users/MKhang/Desktop/weaver/scopeweaver/traffic/traffic.go:135>) |
| W16 | [Evidence binding/version](<C:/Users/MKhang/Desktop/weaver/scopeweaver/db/finding_traffic.go:176>) |
| W17 | [Runtime capture](<C:/Users/MKhang/Desktop/weaver/scopeweaver/agent/capture.go:19>) |
| W18 | [Tool assembly](<C:/Users/MKhang/Desktop/weaver/scopeweaver/agent/assembly.go:29>), [Tool catalog](<C:/Users/MKhang/Desktop/weaver/scopeweaver/agent/toolcatalog.go:10>) |
| W19 | [Graph compaction](<C:/Users/MKhang/Desktop/weaver/scopeweaver/agent/compaction.go:4>) |
| W20 | [Task model routing](<C:/Users/MKhang/Desktop/weaver/scopeweaver/server/task_llm.go:110>), [Concurrency](<C:/Users/MKhang/Desktop/weaver/scopeweaver/server/llm_concurrency.go:28>) |
| W21 | [Scheduler](<C:/Users/MKhang/Desktop/weaver/scopeweaver/server/scheduler.go:15>) |
| W22 | [Interception](<C:/Users/MKhang/Desktop/weaver/scopeweaver/intercept/intercept.go:1>) |
| W23 | [HTTP routes](<C:/Users/MKhang/Desktop/weaver/scopeweaver/server/server.go:661>) |
| W24 | [Engine cancellation tests](<C:/Users/MKhang/Desktop/weaver/scopeweaver/server/engine_cancelcause_test.go:1>), [Task lifecycle tests](<C:/Users/MKhang/Desktop/weaver/scopeweaver/server/manager_lifecycle_test.go:1>) |
| W25 | [Associated-task sources](<C:/Users/MKhang/Desktop/weaver/scopeweaver/db/exploration_sources.go:1>) |

Tài liệu này mở rộng phạm vi audit ngày 2026-10-29; các chi tiết Reporter ở [ma trận trước](<C:/Users/MKhang/Desktop/dream#2/dream/docs/WEAVER_AGENT_PARITY.md>) vẫn hữu ích. Các khoảng trống trong báo cáo **chưa được triển khai ở lượt audit này**.
