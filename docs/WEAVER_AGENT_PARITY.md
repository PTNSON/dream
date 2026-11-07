# Đối chiếu agent Dream với ScopeWeaver

> Bản dưới giữ mốc lịch sử 2026-10-29, nhiều khoảng thiếu đã được triển khai sau đó.
> Đọc trạng thái cập nhật đủ 32 nhóm tại
> [WEAVER_IMPLEMENTATION_REVIEW_2026-11-03.md](WEAVER_IMPLEMENTATION_REVIEW_2026-11-03.md).

Ngày: 2026-10-29. Đây là rà soát tĩnh source, không phải chứng nhận tương đương toàn bộ hệ thống.

## Kết luận và phạm vi

**Dream hiện chưa là bản port 100% của ScopeWeaver.** Các vai trò agent và luồng chính đã có,
nhưng nhiều hợp đồng runtime, evidence và vận hành còn khác hoặc chưa được triển khai.
Không thể suy ra phần trăm tương đương từ số test Dream đang pass.

- Dream: working tree `C:\Users\MKhang\Desktop\dream#2\dream`, HEAD
  `a39a4b265012b957e8b991ffd53b68b72dfa47ba`, kèm các thay đổi chưa commit của các lượt trước.
- Tham chiếu: `C:\Users\MKhang\Desktop\weaver\scopeweaver`, HEAD
  `d999b19c0221680ffb32d84592510d820babafd4`. Source runtime được đọc trực tiếp;
  tài liệu learning chưa được theo dõi trong repo Weaver không được dùng làm chuẩn hành vi.
- Đã xem: Reporter từ đăng ký finding → trigger → phiên agent → đọc evidence/traces → lưu report;
  đồng thời đối chiếu agent builders, model factory, transcript và compaction của Dream với
  các phần runtime tương ứng của Weaver.
- Chưa audit từng nhánh của toàn bộ planner/worker/goals/retester, mọi tool, UI, protocol provider,
  MCP, permission/interception, archive và lifecycle task. Các phần này chưa được đánh dấu đạt.

## Ma trận các hành vi đã đối chiếu

“Có luồng chính” không có nghĩa mọi nhánh đã đạt parity. “Khác chủ đích” cần giữ rõ lý do;
không tự sửa thành giống Weaver nếu làm mất tính đúng đắn hoặc trái phạm vi đã thống nhất.

| ID | Hành vi | ScopeWeaver | Dream hiện tại | Đánh giá và hệ quả |
| --- | --- | --- | --- | --- |
| R01 | Vai trò Reporter, bố cục, căn cứ bằng chứng | `agent/promptcatalog.go:29` yêu cầu đọc finding, traffic, traces, viết remediation và save | `prompts/reporter.py` và 5 tool đáp ứng luồng này | Có luồng chính; chất lượng suy luận/nội dung từ LLM thật chưa được kiểm chứng |
| R02 | Kích hoạt báo cáo | `server/orchestration.go:736` seed Reporter và trigger enabled theo `report_finding` | `config.py:75`, `engine/engine.py:98`: callback opt-in, mặc định `DREAM_AUTO_REPORT=0` | Khác mặc định; chạy Dream với config mặc định sẽ không tự sinh báo cáo chi tiết |
| R03 | Nguồn sự kiện và recovery | `server/scheduler.go:287` đọc tool events và watermark được lưu; bỏ qua `report_finding` lỗi | Callback sau khi lưu finding, task/dedup nằm trong RAM | Chưa có cơ chế replay/recovery tương ứng. Finding đã commit nhưng process chết trước callback có thể chưa được report; CLI có thể tái tạo thủ công. Không suy ra Weaver có exactly-once: hàng đợi trigger trong `conversations.go` cũng ở RAM |
| R04 | Song song và chính sách merge | Seed `parallel`, `none`, `maxParallel=5`; queue/pump có cấu hình theo agent | Semaphore theo số worker, mỗi ID một task trong run, không có trigger-policy registry | Có giới hạn đồng thời và không trộn finding; chưa tương đương về cấu hình/queue policy |
| R05 | Traffic thuộc finding nào | `server/finding_workflow.go`, `db/finding_traffic.go`: binding, snapshot, role, note, thứ tự; ID finding record tách node ID | Proxy lưu traffic ở task scope; Reporter tìm theo URL/body và tự đối chiếu; không có bảng binding riêng | Thiếu liên kết evidence xác định được bằng dữ liệu. Khác ID namespace là lựa chọn mô hình; thiếu binding là thiếu chức năng, không thể bù hoàn toàn bằng prompt |
| R06 | Version evidence, report stale, ghi cạnh tranh | `LockFindingEvidenceTx`, `SetFindingReportVersionByNodeID` kiểm version, lưu `report_evidence_version` | Chỉ cập nhật JSONB `report`; không nhận version hoặc kiểm freshness | Thiếu. Evidence mới không tự làm report bị đánh dấu cũ; hai phiên tổng hợp cùng finding có thể ghi đè theo lần ghi cuối |
| R07 | Khôi phục đầy đủ worker trace | Weaver có list/search và `get_task_worker_trace` theo intent, lấy full nội dung bằng step IDs (`server/orchestration.go:385`) | Keyword search tối đa 50 kết quả gần nhất; có `detail` nhưng không có cursor hoặc đọc step ID cụ thể | Thiếu đường truy xuất đầy đủ khi task dài. Trả full detail của một số bước không chứng minh đã cung cấp mọi bước liên quan |
| R08 | Lineage và context của task | Reporter được bind `get_task_graph`, `get_task_node_detail`, `list_task_findings`; trigger mang task description/goal | `storage/report.py:34`: finding, asset neo trực tiếp, source intent, parent trực tiếp; runner chỉ gửi task ID + finding payload | Một phần. Không có tool duyệt toàn graph/ancestry hoặc đọc finding liên quan; không đưa goal/description/ngôn ngữ output của task vào phiên Reporter |
| R09 | Truy xuất traffic số lượng lớn | Workflow Weaver có `traffic_search`, `traffic_get`, `traffic_blob`; search hỗ trợ phân trang theo mô tả migration | `search_evidence` chỉ URL/response body + LIMIT; reporter clamp 50, không có pagination. Proxy Dream cắt text request/response ở 50.000 ký tự | Một phần. Có thể bỏ lỡ flow cũ; phần body đã cắt khi capture không lấy lại được bằng cách sửa prompt |
| R10 | Transcript và khả năng xem lại phiên | `agent/chat.go:168` gắn transcript/session, resume; `server/conversations.go` lưu activity conversation | Reporter không có checkpointer hoặc lưu transcript/activity của riêng phiên; worker/retester dùng `MemorySaver` trong process | Thiếu audit trail/resume tương ứng, đặc biệt sau restart. Finding/report lưu DB không thay thế transcript của quá trình tạo report |
| R11 | Context dài và settlement | Chat runner Weaver có compaction, output spill, settlement và tùy chọn Noa (`agent/chat.go:153`, `agent/noa.go`) | Reporter chỉ `create_react_agent` + tools + prompt, không có pre-model hook/compaction/settlement; chỉ có timeout và recursion limit | Thiếu ở Reporter. Nhiều tool detail lớn có thể làm đầy context; timeout không phải cơ chế nén hay settlement |
| A01 | Model routing/retry/failover | `server/llmpool.go`, `server/task_llm.go`: profile, binding/pin, failover chain, circuit breaker | `dream/llm.py:25`: một model cache toàn process, provider retries qua `max_retries` | Retry có; profile theo agent/task và failover/circuit breaker tương ứng chưa có |
| A02 | Prompt, tool và cấu hình agent động | Weaver có DB prompt override, tool binding và custom agent/trigger registry | Dream builders lấy prompt constants và danh sách tool Python; Reporter có factory cố định | Khác kiến trúc vận hành, chưa port chức năng chỉnh/bind động. Không coi việc có cùng prompt text là đã port registry |
| A03 | Compaction chung của Dream | Weaver có transcript compaction và cold graph minor/major, LLM compression, liveness recheck (`agent/compaction.go`) | Worker/planner có `trim_messages`; cold graph ghép summary rồi cắt 1.500 ký tự (`storage/coldgraph.py`) | Có cơ chế hạn chế context nhưng không tương đương thuật toán và khả năng giữ thông tin của Weaver |
| A04 | Quy trình planner/worker/goals/retest | Weaver có vai trò, engine, clock, intervention và wrap-up riêng | Dream có các builder, atomic claim, planner wake, steer/kill, deadline và settlement | Đã có các khối chính; chưa đối chiếu mọi transition/failure/restart để kết luận parity. Cần test hợp đồng chéo repo |
| D01 | Tool cho Reporter | Weaver Reporter chạy trên custom ChatAgent; generic runtime có base tools và augmentation | Dream chủ động chỉ cấp 5 tool đọc bằng chứng/lưu report | Khác chủ đích theo yêu cầu Reporter không thực hiện testing. Không nên thêm shell/web tools chỉ để bằng số tool của Weaver |
| D02 | Coverage và chiều cạnh | Cần đối chiếu theo hợp đồng dữ liệu đã chọn, không theo bản mô tả port cũ | Fact/Finding neo đúng asset chỉ rõ; Fact → Intent; không suy tất cả asset của intent đã có kết luận | Giữ quyết định đã kiểm chứng ở lượt trước. “Giống Weaver” không cho phép làm sai coverage multi-asset |

## Tình trạng kiểm chứng

27 test ở lượt triển khai trước kiểm tra các hành vi Dream đã triển khai, gồm PostgreSQL thật,
StructuredTools và LangGraph với model kịch bản, CLI và background lifecycle. Chúng **không phải**
bộ test chứng nhận tương đương với Weaver; chưa chạy cùng fixture/kịch bản qua hai hệ thống.
Lượt rà soát này chỉ đọc source và ghi tài liệu, không chạy lại test hay gọi LLM/target.

Một số docstring/README của Dream còn nói prompt DB-editable hoặc LLM fallback trong khi đường
chạy hiện tại dùng code constants/model đơn. Khi đánh giá parity phải căn cứ implementation,
không dùng mô tả này như chứng cứ tính năng đã tồn tại.

## Cách tiến tới một phạm vi đầy đủ và kiểm chứng được

1. Chốt baseline Weaver theo commit và danh mục subsystem: Reporter riêng hay toàn bộ agent runtime.
   Với mỗi chức năng, ghi trigger/input, output, trạng thái lưu, lỗi, concurrency và restart.
2. Lập mapping từng hợp đồng sang code Dream. Mỗi mục phải có trạng thái: đã triển khai và có test,
   thiếu, khác chủ đích có lý do, hoặc chưa kiểm chứng. Không có trạng thái ngầm “coi như có”.
3. Ưu tiên dữ liệu Reporter: binding/snapshot/role của evidence, version/freshness khi save;
   đọc trace/traffic đầy đủ bằng cursor/ID; context/lineage và giới hạn payload rõ ràng.
4. Tiếp theo là runtime: lưu transcript/run status, trigger recovery, compaction/settlement,
   model routing/failover, cấu hình/prompt/tool binding và language context.
5. Xây contract tests từ các nhánh và test của Weaver: nhiều finding trùng title, evidence đổi
   trong lúc report đang viết, hai report writer cạnh tranh, process restart, trace/flow vượt limit,
   không có HTTP capture, provider lỗi/context overflow và cancellation trong lúc save.
6. Chỉ công bố “đầy đủ trong phạm vi X ở revision Y” sau khi không còn mục thiếu/chưa kiểm chứng
   trong phạm vi đã chốt. Ngay cả khi đó, không bảo đảm LLM luôn phát hiện mọi lỗi hay không bao giờ
   bỏ sót nội dung: đó là chất lượng suy luận cần đánh giá riêng bằng scenario/eval thực tế.

Đây là danh sách chênh lệch đã xác nhận và kế hoạch nghiệm thu; các phần thiếu bên trên **chưa được sửa**.
