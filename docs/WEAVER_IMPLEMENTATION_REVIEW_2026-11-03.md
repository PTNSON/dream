# Dream so với Weaver — đối chiếu lại phần đã triển khai

> **Cập nhật registry sau mốc rà soát:** [AGENT_REGISTRY.md](AGENT_REGISTRY.md) ghi
> backend mới cho custom agents, prompt versions, profiles, bindings/MCP, conversations
> và trigger jobs. Các mục C16/C21/C22/C24/C25/C28 dưới đây là snapshot trước gói này;
> không còn có nghĩa Dream chỉ có cấu hình tĩnh. Chưa port mọi mode/router/UI của Weaver.

Ngày 2026-11-03, Asia/Saigon. Bản hiện tại của báo cáo, thay cho việc đọc ma trận cũ
như trạng thái hôm nay. Các báo cáo ngày 29/31-10 vẫn giữ nguyên làm lịch sử.

> **Cập nhật triển khai sau bản rà soát này, cùng ngày:** đã sửa dừng khi đủ goal và
> version/freshness của report theo [GOAL_REPORT_COMPLETION.md](GOAL_REPORT_COMPLETION.md).
> Người dùng quyết định giữ nguyên coverage. Các mục dưới đây mô tả mốc trước gói đó;
> khác biệt về report version/stop đã được xử lý, các phần registry/API/task nguồn vẫn còn.

## Kết luận

Dream đã có luồng core CLI cùng hướng với Weaver: tách goal, Planner tạo intent,
Worker chạy song song và ghi graph, kiểm deadline, giữ lịch sử, resume Worker,
Retester và Reporter, snapshot bằng chứng. Những phần vừa triển khai không phải
chỉ đổi tên agent: đã có code lưu trữ và kiểm tra hợp đồng tương ứng.

**Chưa phải bản port 100%.** Một số phần chỉ giống nguyên tắc, một số làm khác có
chủ đích, và các lớp điều khiển sản phẩm/API/runtime registry còn thiếu. Không thể
lấy số agent hoặc số test chia ra phần trăm tương đương.

Những khác biệt cần nắm trước khi làm tiếp:

1. Coverage khác cả tập asset, loại node được tính và thang pct; không so trực tiếp
   hai số phần trăm. Weaver cũng chưa xác minh semantic rằng mỗi Fact là test đã chạy đủ.
2. Cạnh Fact/Finding → Intent đúng chiều, nhưng quy tắc tạo parent/origin chưa giống
   hết Weaver. Dream còn chấp nhận goal/intent/begin làm parent.
3. Dream kiểm goal proof chặt hơn ở một số mặt: confirmed, cùng task, reason bắt buộc,
   transaction nguyên khối. Weaver có đọc proof từ task nguồn liên quan, Dream chưa có.
4. Resume giống cách tiếp tục hội thoại sau tool dở, nhưng không giống toàn bộ
   pause/resume/revive/queue/API của Weaver; nền lưu trữ cũng khác.
5. Evidence snapshot đã có, nhưng Weaver còn có Reporter tự bind khi bật cờ tính
   năng. Dream chỉ cho Worker bind, Reporter đọc. Report version/freshness vẫn thiếu.
6. Retester có cùng nguyên tắc staged verdict → hoàn tất thành công mới áp dụng fixed;
   Dream thêm kiểm event IDs và tự re-confirm khi tái hiện lại. Đây không phải hành vi y hệt.
7. Agent/model/tool config vẫn tĩnh. API Dream chỉ đọc dashboard, chưa điều khiển Engine.
8. Khi đủ goal, Weaver chốt task/hủy work còn chạy; Dream còn đợi không có active
   intent. Dream cũng có stagnation guard/stalled riêng, không phải cùng stop policy.

## Nguồn và cách đánh giá

- Dream: `C:/Users/MKhang/Desktop/dream#2/dream`, HEAD
  `5a2ce513cd40c9c5484e632d0651ad892f8cf5a3` **cộng working tree chưa commit**.
- Weaver: `C:/Users/MKhang/Desktop/weaver/scopeweaver`, HEAD
  `d999b19c0221680ffb32d84592510d820babafd4`; tracked working tree sạch khi kiểm tra.
- Đọc source thực tế, không coi comment/README cũ là bằng chứng tính năng đã có.
  Norma được đối chiếu lại tại tag `v0.4.3`, đúng version trong go.mod Weaver.
- D là source Dream, W là source Weaver; liên kết ở từng dòng dẫn tới file liên quan.
- “Giống phần chính” chỉ là cùng hợp đồng luồng đó, không bảo đảm mọi edge case,
  toàn bộ system prompt hoặc chất lượng LLM tương đương. “Khác” không tự có nghĩa sai.
- Lượt này rà soát tĩnh, không sửa runtime, chạy agent, kết nối DB ứng dụng hoặc
  chạy lại suite. Mốc kiểm thử gần nhất trong tracking là 144/144 Linux, 15/15 test
  evidence mới trên Windows; đó là kiểm thử Dream, không phải golden test Dream–Weaver.

## 32 nhóm chức năng

### Graph, goal và Planner/Worker

| ID | Nhóm | Dream hiện có | So với Weaver / hệ quả | Nguồn |
| --- | --- | --- | --- | --- |
| C01 | Hai graph và persistence | Asset toàn cục; exploration theo task; PostgreSQL | Giống mô hình chính. Engine asyncio + LangGraph thay Go engine + Norma. Weaver có tasks/findings độc lập exploration node; Dream dùng exploration/finding node làm ID chính | [D-exploration], [D-assets], [W-engine], [W-bind] |
| C02 | Asset graph | 5 loại root_domain/ip/subdomain/service/endpoint, key/dedup/parent bằng code; path/query giữ case | Một phần. Weaver thêm app/company/parameter và ownership/DSL phong phú; root domain dùng publicsuffix, Dream còn suy theo phần đuôi đơn giản trong parent builder. Filter task không biến payload asset global thành snapshot theo task | [D-assets], [W-assets], [W-keys] |
| C03 | Coverage và untested | Mẫu số: asset đã được node của task neo và khớp scope; tested: Fact hoặc Finding anchor; pct 0–100 | Khác. Weaver graph overview dùng scope + asset anchors của task và direct source tasks, tested chỉ Fact; pct tỷ lệ 0–1/null; có by_type, untested và bật/tắt coverage. Dream chưa có list_untested_assets. Cả hai chưa đọc nội dung Fact để phân loại test đã chạy đủ | [D-exploration], [W-scope], [W-context], [W-tools] |
| C04 | Anchors và causal edges | Fact/Finding nhận asset_ids rõ ràng, không kế thừa intent; transaction; derived_from đi từ kết quả cũ tới intent mới; migration cạnh cũ | Giống phần chính về explicit result anchors và chiều cạnh. Khác parent contract: Weaver addOneIntent chỉ nhận Fact/Finding và gắn origin Fact khi không có parent; Dream nhận cả goal/intent/begin, dùng spawns cho nhóm đó và không tạo origin Fact tương đương | [D-exploration], [W-tools] |
| C05 | Goals và constraints | Goals chạy lúc tạo task; lưu scope/constraints/outcome; fallback khi thiếu goal/scope | Giống phần chính. Fallback và vocabulary scope khác; Dream regex không hiểu mọi phủ định/phạm vi ngôn ngữ tự nhiên. Weaver có quản lý goals/context qua service và MainAgent | [D-main], [D-scope], [W-goals], [W-main] |
| C06 | Goal proof | ID Fact/Finding confirmed cùng task, reason không rỗng; lưu proof/edge/state cùng transaction | Khác có chủ đích. Weaver proveGoal cho evidence từ task nguồn trực tiếp, đoạn đã đọc không kiểm confirmed, không dùng reason để lưu proof metadata, Link/SetNodeState gọi riêng; còn goal_met bypass mặc định không bind. Không suy Dream đã chứng minh nội dung mục tiêu bằng semantic validator | [D-exploration], [W-tools] |
| C07 | Planner wake/debounce | Graph events/finding/done, debounce, heartbeat, round/todos lưu DB | Giống phần chính. Cơ chế schedule/routing/supervision, trigger policies và retry của Weaver nhiều hơn; không cùng thuật toán mọi nhánh | [D-engine], [W-engine], [W-planner] |
| C08 | Frontier và claim | Priority + FOR UPDATE SKIP LOCKED; CAS kết thúc intent | Giống phần chính về chia việc không nhận trùng. Chưa có toàn bộ hàng đợi task/scheduler đa task của Weaver; priority/default và batch add_intent khác | [D-exploration], [W-engine], [W-tools], [W-queue] |
| C09 | Planner context | Overview có counts, frontier totals, parents/yields/from_intent, fact/findings gần đây; đọc detail/trace | Một phần. Đã sửa mismatch prompt/context của mốc audit cũ. Chưa có source-task inheritance, untested/by-type, asset DSL, context động toàn hệ thống tương ứng Weaver | [D-exploration], [D-graph-tools], [W-tools], [W-context] |
| C10 | Worker một intent | Mandate/constraints pin vào system; ghi graph; finding callback sau commit; full stored trace reader | Giống phần chính. Không giống hết toolset/prompt runtime/skills/MCP, model-error retry cả intent và supervision của Weaver. Dream recursion_limit mặc định 80; Weaver MaxTurns có thể 0 unlimited | [D-worker], [D-engine], [W-worker], [W-engine] |
| C11 | Trao đổi giữa Worker | Search traces, get_worker_trace theo ID/cursor, list_findings/assets/node_detail, traffic reuse | Một phần, đã tiến bộ so với audit cũ. Không có direct source-task read-only context/blackboard inheritance hoặc toàn bộ query tools Weaver; trace operator và trace chia sẻ được tách riêng | [D-graph-tools], [D-traces], [W-tools], [W-context] |
| C12 | Kill/steer | Planner có kill_work và hàng đợi steer trong RAM; áp trước model; cancel/drain | Một phần. Weaver có điều khiển task/intent từ API, trạng thái paused, chờ barrier và người vận hành can thiệp; Dream chưa có các API này, hàng đợi steer không durable | [D-engine], [W-engine], [W-api] |

### Thời gian, recovery, lịch sử và báo cáo

| ID | Nhóm | Dream hiện có | So với Weaver / hệ quả | Nguồn |
| --- | --- | --- | --- | --- |
| C13 | Deadline/settlement | Task/intent deadlines lưu DB, bound Planner/Worker/settlement/reporter tail; chặn dispatch/probe mới, cleanup subprocess | Giống nguyên tắc. Giá trị/default và budget granularity khác: Dream giữ intent deadline cũ sau resume; Weaver worker tạo run MaxDuration mới, clamp bởi task deadline. Weaver có timeout revival qua lifecycle, Dream không mở terminal task bằng resume. Cleanup khác SDK, không chứng nhận mọi custom tool đều dừng được | [D-engine], [D-recovery], [D-process], [W-timeout], [W-worker] |
| C14 | Recovery/owner | CLI --resume, PostgreSQL snapshots/pending writes, owner advisory lock + token fence; bỏ unfinished tool tail rồi Continue execution | Một phần. Giống chính sách tiếp tục hội thoại Norma, không cơ học replay pending tools; model có thể chọn lại thao tác. Khác lưu trữ, scope resume, complete-checkpoint handling, legacy/runtime/workdir restrictions. Weaver reset running + resume transcript, có service startup/lifecycle rộng hơn. Chưa thấy cơ chế owner/fence cùng loại trong đường engine Weaver đã đọc; không kết luận Weaver vô bảo vệ đồng thời | [D-recovery], [D-checkpoints], [W-engine], [W-worker], [W-transcript] |
| C15 | MainAgent | Chưa có | Thiếu interface agent nhận chỉ đạo người dùng, thêm hints/goals/intent/steer theo task như Weaver | [D-agents], [W-main] |
| C16 | Auto/Pentest/custom conversations | Chưa có runtime tương ứng | Thiếu các conversation modes, editable custom agent và orchestration chung. Có builder 5 vai trò không thay thế các lớp này | [D-agents], [W-chat], [W-orchestration] |
| C17 | Retester | Context finding, proof events cùng phiên, stage/finalize, timeout/error/cancel → cannot_confirm, fixed → dismissed, reproduce → confirmed | Một phần và có khác biệt. Cùng nguyên tắc chỉ áp fixed sau session thành công. Weaver dùng reproduced/fixed/inconclusive + conversation/record lifecycle, chỉ fixed cập nhật disposition; Dream kiểm event IDs chặt hơn và re-confirm khác chủ đích. Thiếu API/lifecycle pending-run recovery như RecoverFindingRetests | [D-retest], [D-engine], [W-retest], [W-retest-store] |
| C18 | Reporter | Prompt có remediation, 6 tool read/save, bounded invocation, kiểm save thành công, CLI và callback auto-report opt-in | Một phần. Weaver generic conversation runtime, trigger parallel, DB bindings và có thể Reporter bind traffic khi bật cờ. Dream không cho Reporter bind, không transcript checkpoint/compaction của Reporter, auto-report mặc định tắt | [D-reporter], [D-reporter-agent], [W-orchestration], [W-chat], [W-workflow] |
| C19 | Traffic capture | HTTP tool/proxy, task-scoped stored text request/response, search/get | Một phần. Weaver raw traffic/body blobs, body offsets/pagination/retention và host tools phong phú hơn. Dream capture text có giới hạn, raw traffic search chưa có cursor; index binding có cursor không đồng nghĩa raw traffic đã có | [D-evidence], [D-proxy], [D-web], [W-evidence], [W-api] |
| C20 | Finding–evidence binding | Optional refs; atomic finding+snapshot; role/note/order/dedup; version; full snapshot reader/export; command trace refs | Giống nguyên tắc, chưa đủ workflow. Weaver có feature toggle (mặc định off), Reporter bind khi enabled, hint handoff, edit/remove/reorder, report_evidence_version và archive/GC. Dream luôn có schema/tools refs, Worker-only append, JSONB snapshot; chưa có report freshness/concurrent report guard | [D-finding], [D-evidence-tools], [D-report], [W-bind], [W-evidence], [W-workflow] |
| C21 | History/usage | PG agent_sessions/events cho 5 vai trò; model-returned content và tool input/output/error, --trace/--logs; checkpoint riêng | Một phần. Weaver PG activity + filesystem transcript JSONL + llmrec/usage ledger; không phải toàn bộ log chỉ ở PostgreSQL. Dream lưu finalized messages, không raw wire/token stream/cost ledger đầy đủ, API replay/SSE/retention chưa có. Cả hai không cung cấp suy luận nội bộ provider không trả | [D-history], [D-checkpoints], [W-capture], [W-chat], [W-ledger] |

### Runtime, quản lý và phần còn thiếu

| ID | Nhóm | Dream hiện có | So với Weaver / hệ quả | Nguồn |
| --- | --- | --- | --- | --- |
| C22 | Prompt/tool/skill registry | Prompt constants; factory tool lists; code visibility; api-recon on-disk | Một phần. Weaver DB-editable prompt versions, agent/tool bindings/defaults/disable, MCP deferred unlock và runtime assembly. Dream không có set_prompt/agent_prompts runtime như một số comment/README cũ ghi | [D-agents], [D-skill], [W-registry], [W-orchestration] |
| C23 | Context dài/cold graph | trim_messages cho Planner/Worker/Retester; deterministic digest/covers; spill ra file | Một phần. Weaver SDK compaction và graph minor/major LLM compression/liveness/recompression. Dream trim không thay bằng summary, Reporter không pre-model hook; file reader cap và thiếu offset ảnh hưởng output dài | [D-shared], [D-cold], [D-fs], [D-reporter-agent], [W-compaction], [W-chat] |
| C24 | Model runtime | Một model cache chung, max_retries của provider, output cap/reasoning config | Một phần. Không có DREAM_MODEL_FALLBACKS, per-agent/task profiles, router/failover/quota transitions, shared concurrency cap như Weaver. Worker count không phải cap mọi LLM request. README cũ nói with_fallbacks là sai hiện trạng | [D-llm], [D-config], [W-model], [W-model-concurrency] |
| C25 | Triggers/report jobs | Callback post-commit, in-memory map/semaphore; resume auto-report xếp lại confirmed finding thiếu report khi bật | Một phần. Weaver DB trigger config/events/watermark và conversation scheduling. Không coi callback Dream là durable outbox, cũng không coi toàn bộ Weaver exactly-once vì có queue trong RAM | [D-engine], [W-orchestration], [W-scheduler] |
| C26 | Scope/constraints | Exact URL origin/port, host_port, CIDR literals, IDNA, per-hop redirect/Host checks; proxy request/CONNECT checks; task_scope rules riêng | Khác và một phần. Dream chặt hơn quy tắc URL-port so với task scope Weaver stripHostPort; Weaver có company/ICP/keyword scope, asset interception/review hooks. Không dùng khác biệt này để tuyên bố network isolation tốt hơn toàn bộ: shell/custom tools có thể bỏ proxy, text constraints không phải firewall | [D-scope], [D-web], [D-proxy], [D-guard], [W-scope], [W-intercept] |
| C27 | Application service/task API | CLI sở hữu Engine; chưa có TaskManager/create/start/pause/resume/stop/rerun API | Thiếu lớp để UI chạy task như Weaver. Docker là deployment, không phải nguyên nhân thiếu luồng UI → API → Engine | [D-main], [D-api], [W-engine], [W-api], [W-queue] |
| C28 | Read API/live events | Chỉ GET health/tasks/dashboard | Một phần nhỏ. Chưa graph/detail/evidence/bindings/report/history/retest API hoặc SSE/cursor. Dashboard bỏ state/report/PoC, gán severity thiếu về low và target từ goal, nên không đại diện dữ liệu đầy đủ đã lưu ở BE | [D-api], [W-api], [W-broadcast] |
| C29 | Docker/config/artifacts | DB volume, workdir/proxy/output mounts; compose forward auto-report/trace/workers/deadlines; dev source mounts | Một phần. Còn env trong Config không được compose forward, dependency chưa lock, proxy global chưa cho nhiều Engine chung process. Dev bind source có thể áp code khi process mới chạy, không phải mọi sửa source đều bắt buộc rebuild; dependency/image vẫn cần build | [D-compose], [D-config], [D-proxy] |
| C30 | Tests và observability | 144 test gần nhất, isolated PG, local/scripted model, proxy/process/cancel/crash regression | Đã có hợp đồng cục bộ đáng kiểm chứng, không tương đương eval toàn bộ Weaver. Chưa có paired benchmark cùng goal/model/budget/target, API lifecycle tests hoặc kiểm mọi default/path của Weaver | [D-tests], [W-engine] |
| C31 | Auth/approval/interception | CLI approve/deny/allow + denylist + hardened tools/owner guards; dashboard chưa auth | Một phần. Weaver auth/API, approval/interception/rule/review records và model-assisted judge có lifecycle riêng; Dream chưa có. Cần chốt auth hoặc giới hạn local trước write API; guard hiện không bảo đảm payload không làm Juice Shop crash | [D-guard], [D-api], [W-api], [W-intercept] |
| C32 | Task sources/inheritance | Một task đọc/ghi graph/evidence của chính nó; shared assets chưa là source-task API | Thiếu quan hệ direct-source/read-only inheritance. Weaver GetNodeWithSources, context_tasks, inherited assets/scope/coverage; không thể bật bằng cách bỏ filter task tùy ý | [D-assets], [D-exploration], [W-context], [W-tools] |

## Agent và system prompt: có giống từng vai trò không?

| Vai trò Dream | Phần đã cùng hướng | Khác biệt còn lại |
| --- | --- | --- |
| Goals | Tách outcome/scope/constraints trước exploration | Scope vocabulary/fallback/goal management qua service khác; prompt ở code, không DB override |
| Planner | Nhận overview, đánh giá goal, dispatch intent, todos/kill/steer | Parent/origin contract khác; thiếu source-task/untested/asset DSL/profile registry. Có shell/web/fs nên vai trò “chỉ plan” còn phụ thuộc prompt/operating constraints, không phải capability sandbox |
| Worker | Một intent, mandate pin, ghi Fact/Finding/assets, kiểm trùng và đọc trace/traffic | Tool inventory khác, thiếu MCP/browser/deferred binding/batch APIs; chưa có retry model_error cả run kiểu Weaver |
| Reporter | Không probe, dựa bằng chứng, viết/saving report có remediation | Không bind, không version save, không compaction/resume conversation; 6 tool tĩnh, auto-report opt-in |
| Retester | Một finding, điều kiện comparable/control/auth, staged fixed | Proof IDs là cơ chế Dream thêm; re-confirm khác Weaver; không API/conversation lifecycle/restart finalization đầy đủ |

Không có căn cứ nói toàn bộ system prompt giống 100%. Các base-role rules đã đối
chiếu, nhưng Weaver còn ghép DB override, locale, tools visibility, task context,
workflow guidance, permission/interception và model profile lúc runtime. Copy một
prompt constant không tạo ra các dữ liệu/capability đó.

## Các điều cần đính chính từ mô tả trước

### Coverage không chỉ khác chuyện task-local/global

Weaver graph_overview thực sự gọi `TaskCoverageWithSources`, không chỉ hàm cũ
`TaskCoverage`. Mẫu số union scope-matched assets **và** anchored assets trong task
hiện tại/các source tasks trực tiếp. Tử số là Fact anchors. Dream chỉ lấy asset được
intent/fact/finding của task hiện tại neo, lọc scope, rồi tính Fact hoặc Finding.
Ví dụ asset chỉ có Finding thì Dream có thể tính tested, Weaver cần Fact tương ứng.

Weaver DB/agent overview pct là ratio 0–1, null khi mẫu số 0; Dream là percent 0–100,
0 khi mẫu số 0. Đây là khác contract JSON, không chỉ khác cách vẽ UI.

Weaver SQL không kiểm detail/confidence hay execution status của Fact trong tested
CTE. Vì vậy không thể nói “phân biệt chưa chạy/lỗi bằng classifier” là đang port đúng
Weaver. Nếu ưu tiên parity: trước tiên chốt denominator/Fact-only/untested/source
task semantics; classifier là thay đổi riêng cần nêu rõ, không tự thêm rồi gọi parity.

### Đúng chiều derived_from không đồng nghĩa đúng hết graph contract

Dream đã sửa đúng chiều Fact/Finding → Intent. Weaver addOneIntent chỉ nhận kết quả
Fact/Finding và tự nối origin Fact khi không có parent. Dream còn hỗ trợ parent
goal/intent/begin bằng spawns, và có begin root thay vì origin Fact cùng cơ chế.
Đây là khác biệt cần quyết định, không còn là lỗi chiều cạnh ban đầu.

### Evidence snapshot không đồng nghĩa đủ Reporter workflow

`findingTrafficGuidance` cũ không phải toàn bộ prompt runtime Weaver. Sau ToolResolve,
`findingWorkflowTools` ghép hướng dẫn theo setting. Khi automatic binding được bật,
Reporter có thể tìm/kiểm/bind rồi đọc version trước lưu report. Setting được đọc với
default false trong server assembly; không khẳng định tự bind luôn bật ở mọi cài đặt.

Dream đã có immediate refs + snapshots/append/read, nhưng Reporter không có quyền
bind hoặc cờ bật/tắt tương ứng. Trace refs cho command, bigint IDs, JSONB snapshot
là phần thích ứng riêng. Cần bổ sung nhận xét này vào contract evidence mới nhất.

### Retester và recovery đã tiến bộ nhưng không y hệt

Dream staged verdict/atomic finalize nay cùng nguyên tắc Weaver. Fresh event checks
và re-confirm không phải port nguyên xi. Weaver có pending/running/stopped/completed
và RecoverFindingRetests khi restart; Dream SIGKILL có thể để pending record chưa
finalized, chưa tự kết thúc phiên đó. Nó chưa đóng finding sai, nhưng lifecycle vẫn thiếu.

Worker pending-tool policy đã đổi đúng hướng Weaver, không còn review/skip gate.
Tuy nhiên terminal task/legacy/init runtime bị Dream từ chối resume, complete snapshot
được chốt done không gọi model, ownership/fence và intent deadline riêng là các khác biệt.

### Thời điểm dừng khi goal đã đạt cũng khác

Trong [W-engine], nhánh `case met` lưu task done và gọi cancelExec(AbortGoalMet),
Worker không claim thêm work của task terminal. [D-engine] `_run_round` kiểm cả
không còn open goal **và** không còn active intent mới ghi achieved. Khi goal đã
met nhưng còn work running/open, task có thể tiếp tục tiêu budget và chạy work đó.
Đây là khác biệt hành vi thực tế, không chỉ khác tên trạng thái done/achieved.

Dream còn có stagnation_rounds mặc định 4, ghi stalled sau các round idle không
tăng facts/findings. Chưa thấy nhánh tương đương trong planner/worker loop Weaver
đã đối chiếu; không gọi đó là port nguyên xi. Nếu cần parity, phải quyết định stop
và cancel semantics cùng deadline/revive, không chỉ sao chép câu cuối prompt.

### Tài liệu cũ có mô tả không đúng runtime

README cũ nói `.with_retry/.with_fallbacks` và DB editable prompts là không đúng
`get_model()`/builders/schema hiện tại; hai mục README đã được sửa trong lượt rà này.
CLAUDE.md và một số docstring còn nói không có tests, prompt DB-editable hoặc fallback
chain; các mô tả factual này cũ, không dùng làm bằng chứng feature. Không sửa hành vi
hoặc toàn bộ file hướng dẫn trong lượt đối chiếu này. Header báo cáo parity/audit cũ
được trỏ tới bản mới; không xóa lịch sử và số test của mốc cũ.

## Thứ tự hợp lý sau đối chiếu

1. Chốt stop khi đủ goal và coverage muốn parity hay cải tiến; đối chiếu TaskCoverageWithSources,
   Fact-only, pct, by_type/untested và ảnh hưởng task inheritance trước khi đổi code.
2. Hoàn thiện evidence/Reporter workflow: feature toggle/ai có quyền bind, version
   report đã đọc, stale/conflict handling, Reporter context/compaction và trigger recovery.
3. Hoàn thiện task/intent lifecycle service + API đọc/ghi, events và auth. Giải quyết
   proxy state chung trước nhiều Engine trong một process; giữ owner/fence hiện có.
4. Nếu mục tiêu là đầy đủ Weaver: MainAgent/Auto/Pentest/custom conversations,
   dynamic prompt/tool/skill registry, MCP/browser, profile/router/usage/approval lifecycle
   và direct source tasks vẫn là công việc riêng, không biến mất sau khi có API.
5. Benchmark hai hệ thống với cùng goal/model/budget/target và reset tương đương;
   đọc proof, false positives, duplicate/untested, remediation, crash/cost/time. Không
   dùng challenge solved hoặc 144 tests để chứng nhận 100% kiến trúc/chất lượng.

## Source links

[D-engine]: ../backend/dream/engine/engine.py
[D-exploration]: ../backend/dream/storage/exploration.py
[D-assets]: ../backend/dream/storage/assets.py
[D-scope]: ../backend/dream/scope.py
[D-main]: ../backend/dream/main.py
[D-recovery]: ../backend/dream/recovery.py
[D-checkpoints]: ../backend/dream/checkpoints.py
[D-agents]: ../backend/dream/agents/__init__.py
[D-worker]: ../backend/dream/agents/worker.py
[D-graph-tools]: ../backend/dream/tools/graph.py
[D-traces]: ../backend/dream/storage/traces.py
[D-history]: ../backend/dream/agent_logging.py
[D-retest]: ../backend/dream/storage/retest.py
[D-reporter]: ../backend/dream/reporter.py
[D-reporter-agent]: ../backend/dream/agents/reporter.py
[D-report]: ../backend/dream/storage/report.py
[D-finding]: ../backend/dream/storage/finding_evidence.py
[D-evidence-tools]: ../backend/dream/tools/finding_evidence.py
[D-evidence]: ../backend/dream/storage/evidence.py
[D-api]: ../backend/api/main.py
[D-llm]: ../backend/dream/llm.py
[D-config]: ../backend/dream/config.py
[D-skill]: ../backend/dream/skillkit.py
[D-shared]: ../backend/dream/agents/_shared.py
[D-cold]: ../backend/dream/storage/coldgraph.py
[D-fs]: ../backend/dream/tools/fs.py
[D-guard]: ../backend/dream/guard.py
[D-process]: ../backend/dream/processes.py
[D-web]: ../backend/dream/tools/web.py
[D-proxy]: ../backend/dream/proxy.py
[D-compose]: ../docker-compose.yml
[D-tests]: ../backend/tests/README.md
[W-engine]: ../../../weaver/scopeweaver/server/engine.go
[W-assets]: ../../../weaver/scopeweaver/db/assets.go
[W-keys]: ../../../weaver/scopeweaver/db/nkey.go
[W-tools]: ../../../weaver/scopeweaver/agent/tools.go
[W-scope]: ../../../weaver/scopeweaver/db/task_scope.go
[W-context]: ../../../weaver/scopeweaver/db/task_assets_context.go
[W-worker]: ../../../weaver/scopeweaver/agent/worker.go
[W-planner]: ../../../weaver/scopeweaver/agent/planner.go
[W-goals]: ../../../weaver/scopeweaver/agent/goals.go
[W-main]: ../../../weaver/scopeweaver/agent/mainagent.go
[W-chat]: ../../../weaver/scopeweaver/agent/chat.go
[W-retest]: ../../../weaver/scopeweaver/agent/retester.go
[W-retest-store]: ../../../weaver/scopeweaver/db/finding_retests.go
[W-evidence]: ../../../weaver/scopeweaver/evidence/store.go
[W-bind]: ../../../weaver/scopeweaver/db/finding_traffic.go
[W-workflow]: ../../../weaver/scopeweaver/agent/finding_workflow.go
[W-orchestration]: ../../../weaver/scopeweaver/server/orchestration.go
[W-registry]: ../../../weaver/scopeweaver/agent/assembly.go
[W-model]: ../../../weaver/scopeweaver/server/task_llm.go
[W-model-concurrency]: ../../../weaver/scopeweaver/server/llm_concurrency.go
[W-compaction]: ../../../weaver/scopeweaver/agent/compaction.go
[W-api]: ../../../weaver/scopeweaver/server/server.go
[W-broadcast]: ../../../weaver/scopeweaver/server/broadcast.go
[W-scheduler]: ../../../weaver/scopeweaver/server/scheduler.go
[W-ledger]: ../../../weaver/scopeweaver/llmrec/llmrec.go
[W-capture]: ../../../weaver/scopeweaver/agent/capture.go
[W-intercept]: ../../../weaver/scopeweaver/intercept/intercept.go
[W-queue]: ../../../weaver/scopeweaver/db/tasks.go
[W-timeout]: ../../../weaver/scopeweaver/server/engine_timeout.go
[W-transcript]: https://github.com/Autumn-27/norma/blob/v0.4.3/agentcore/agentcore.go#L361-L392
