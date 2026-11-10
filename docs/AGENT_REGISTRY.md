# Registry: cấu hình và chạy agent

Ngày 2026-11-03, bản chính `dream#2/dream`. Backend có đủ 5 nhóm: tạo agent,
sửa prompt, chọn model profile, gán tool/skill/MCP và cấu hình điều kiện gọi.
Chưa xây màn hình UI; API đã dùng cấu hình để chạy agent thật.

> Có thể tải JSONL đầy đủ cho task hoặc conversation qua API có token; xem
> [JSONL_HISTORY.md](JSONL_HISTORY.md). Đây là export history PG, không thay checkpoint.

## Đối chiếu Weaver trước triển khai

Checkout `d999b19c`:

| Phần | Weaver đã đọc | Dream |
| --- | --- | --- |
| Agent/prompt | `db/config.go`, `server/server.go`: CreateAgent, prompt versions, agent APIs | Custom key/name/description, enabled, bảo vệ builtin, prompt history/reset và expected_revision |
| Runtime | `agent/assembly.go`, `server/assembly.go`: AugmentTools/ToolResolve | Chọn prompt/profile/tools/skills/MCP lúc invocation bắt đầu; giữ Worker mandate/constraints |
| Model | `server/task_llm.go`: agent binding ưu tiên | Agent profile → conversation profile → global env; chưa task profile chain/failover/quota |
| MCP | `server/mcpdiscover.go` | MCP SDK 1.26.0, stdio/http/sse, discovery cache, call/timeout/cleanup |
| Custom chat | `agent/chat.go`, `server/conversations.go` | Hội thoại nhiều lượt, checkpoint/history PostgreSQL, workspace riêng hoặc gắn task |
| Trigger | `db/triggers.go`, `server/triggers.go`, `server/conversations.go`, `server/orchestration.go` | Finding/task/tool/interval events, filters/message, DB jobs và giới hạn parallel |

SDK được kiểm theo [README tag v1.26.0](https://github.com/modelcontextprotocol/python-sdk/blob/v1.26.0/README.md),
không suy chữ ký API v1 từ tài liệu main/v2.

## Khởi chạy

Đặt `DREAM_API_TOKEN` dài/ngẫu nhiên trong `.env`. Endpoint quản lý/chạy agent yêu
cầu header `Authorization: Bearer <token>`; token trống trả 503 và không bật processor
phía API. Các GET dashboard cũ giữ luồng hiện có. Compose publish API trên 127.0.0.1.
Dependency MCP mới cần build lại, từ thư mục dự án:

```powershell
docker compose build dream api
docker compose up -d db api
```

Swagger: `http://localhost:8000/docs`, OpenAPI: `/openapi.json`. Không cần bật Juice
Shop để quản lý cấu hình. CORS cho localhost/127.0.0.1 cổng 8386; HTTP client trực
tiếp không phụ thuộc CORS. Không sửa token thật hoặc bật service ứng dụng khi triển khai.

Ví dụ PowerShell (tự thay token):

```powershell
$headers = @{ Authorization = 'Bearer <DREAM_API_TOKEN>' }
$body = @{ key = 'api-reviewer'; name = 'API Reviewer'; description = 'Review recorded API evidence' } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/agents -Headers $headers -ContentType application/json -Body $body
```

## API cho UI

Planner completion rule upgrade: startup appends a prompt revision when the current
built-in Planner prompt contains the old sentence claiming that active intents drain
before completion. Only that sentence is replaced; custom text and previous revisions
are preserved. Repeated/concurrent starts do not add duplicate revisions. Prompts
without that sentence are left intact. The engine still completes proven objectives
without waiting for ordinary queued/running intents; this upgrade changes guidance,
not task state, checkpoints, budgets, or the acceptance checks in `prove_goal`.

| Endpoint | Chức năng |
| --- | --- |
| GET/POST `/api/agents`; GET/DELETE `/api/agents/{key}` | Liệt kê/tạo/chi tiết/xóa custom agent |
| PUT `/api/agents/{key}/config` | Thay toàn bộ name/description/enabled/profile_key/max_turns/run_seconds/max_parallel |
| GET `.../{key}/prompts`; PUT `.../{key}/prompt`; POST `.../{key}/prompt/reset` | Lịch sử; sửa với body + expected_revision; reset thành version mới |
| GET `/api/tools`; PATCH `/api/tools/{name}` | Catalogue/schema/roles và global enabled |
| GET `/api/skills`; PUT `/api/agents/{key}/bindings` | Skill cài sẵn; thay toàn bộ tools/skills/mcp |
| GET/PUT `/api/profiles`; DELETE `/api/profiles/{key}` | Model profiles |
| GET/PUT `/api/mcp`; DELETE `/api/mcp/{key}`; POST `.../{key}/discover` | MCP server và discovery cache |
| GET/POST `/api/agents/{key}/triggers`; PUT/DELETE `.../triggers/{id}` | Điều kiện gọi |
| GET/POST `/api/conversations`; GET/DELETE `/api/conversations/{id}` | Hội thoại custom |
| POST `/api/conversations/{id}/messages`; GET `.../events?after=0&limit=100` | Gửi tin; xem events theo cursor |
| GET `/api/jobs?after=0&limit=100` | Trạng thái trigger jobs, agent/task/conversation |

Bindings ví dụ:

```json
{"tools":["list_findings","get_finding_detail"],"skills":[],"mcp":[]}
```

Skill được chọn tự cấp meta-tool `skill`, không tự cấp shell để chạy script.
Catalogue nêu role được dùng từng tool. Reporter/Goals không nhận probe-capable
skills/MCP. Custom có generic tools, graph reads/report tools nếu được gán; không
tự có quyền Planner/dispatch. Tool mới do code/domain plugin cung cấp giữ default
role ở lần đăng ký đầu; binding đã bị người dùng bỏ không tự khôi phục khi seed/run.
Builtin prompt mặc định giữ đầy đủ; sửa prompt không xóa Worker mandate được ghép riêng.
Snapshot cấu hình áp dụng cho invocation bắt đầu tiếp theo, không đổi tool giữa một lượt.

## Model, credential và MCP

Profile ví dụ (thay theo provider thực tế):

```json
{"key":"review-model","name":"Review model","model":"openai:your-model","base_url":"https://your-provider.example/v1","api_key_env":"DREAM_LLM_API_KEY","max_tokens":8192,"retries":2}
```

Credential field là tên env, không phải giá trị API key; API không trả giá trị env.
Cache theo revision; profile disable/thiếu credential báo lỗi, không âm thầm đổi model.
Env tự thêm phải được truyền vào container. Compose đã truyền DREAM_LLM_API_KEY,
OPENAI_API_KEY và ANTHROPIC_API_KEY cho API. Profile agent ưu tiên trước profile conversation.

MCP stdio dùng command + args, không qua shell. HTTP/SSE dùng url; env_refs và
header_refs ánh xạ tên biến/header sang tên env backend. SDK chỉ kế thừa môi trường
tối thiểu, không toàn bộ provider secrets. Không đặt secret trong command args/URL.

```json
{"key":"local-tools","name":"Local MCP","transport":"http","url":"http://mcp-server:8000/mcp","header_refs":{"Authorization":"MCP_AUTH_HEADER"},"timeout_seconds":30}
```

Backend phải truy cập được server và có runtime/command cần thiết. Docker đã đóng
gói Node, Chromium, Playwright MCP/CLI; xem [browser runtime](BROWSER_RUNTIME.md).
Server MCP do admin tin cậy có network/filesystem riêng;
ScopePolicy của HTTP tool không phải firewall cho MCP hoặc shell. Tên tool prefix
theo server; tên dài có hash suffix để nằm trong 64 ký tự. Mỗi invocation mở/đóng
session riêng; lỗi MCP làm run báo lỗi, không âm thầm bỏ tool. Hiện trả JSON results,
chưa deferred unlock hoặc chuyển ảnh MCP thành multimodal browser workflow.
Ở save-only wrap-up, không mở lại MCP session để server lỗi không cản ghi Fact.
Planner prompt hỗ trợ `{goal}` và xử lý JSON braces theo renderer CLI hiện có.

## Hội thoại và trigger

POST conversation nhận agent_key/title và optional task_id/profile_key. Không có
task_id thì tạo workspace ẩn khỏi task list/dashboard, không có HTTP scope. Muốn
probe phải gắn task có phạm vi cho phép. Builtin roles vẫn chạy qua workflow task/
Reporter/Retester; chat endpoint dành cho custom agents.

History/checkpoint giữ qua nhiều lượt. Tail tool thiếu kết quả bị bỏ theo chính sách
resume Weaver đã dùng trong Dream; lượt mới tiếp tục, không cần ack/gate mới, không
bảo đảm exactly-once với external effects. Một task có một owner; task đang bị CLI/
process khác giữ trả 409. Custom logs có phase conversation:<uuid>; replay chỉ đọc
phase đó. API shutdown hủy/drain run trước đóng pool. Processor nhận diện conversation
mồ côi bằng task ownership rồi đánh dấu interrupted, không ngắt owner còn sống.

Ví dụ Reporter trigger:

```json
{"event":"finding.created","message":"Document the assigned finding using recorded evidence.","enabled":true,"filters":{"severity":["high","critical"]}}
```

Reporter chỉ nhận finding.created. Custom hỗ trợ task.created, task.completed,
task.timeout, tool.called và interval (>=10 giây). Filters gồm task_id, severity,
tool_names; message ghép với JSON context, không nội suy code/template.

Source events cùng transaction với finding/status/tool logs; rollback không sinh
event giả. Jobs de-dup theo trigger/event, enqueue tối đa 500 mỗi đợt. Engine xử lý
task đang sở hữu; API processor xử lý task rảnh. Reporter trigger bật thì callback
DREAM_AUTO_REPORT nhường registry để tránh chạy trùng. Trigger Reporter seed mặc
định tắt; seed không khôi phục trigger đã xóa. Trigger mới/sửa không backfill events
trước created_at mới; jobs đã xếp dùng cấu hình lúc được chạy.

max_parallel=1 chạy tuần tự, >1 cho trigger jobs cùng agent song song; đây chưa phải
global LLM concurrency cap. Mỗi fire có custom conversation riêng, chưa merge by_task/
all như Weaver. Tool events là tool_end của builtin ngoài Reporter, bỏ event do
custom/Reporter sinh để tránh tự gọi lặp. Tool_end không tự chứng minh nghiệp vụ thành công.

Queued jobs tồn tại qua restart. Job bị ngắt sau claim được ghi interrupted, không
tự gửi lại thao tác chưa biết kết quả; vẫn có thể gửi lượt mới qua conversation,
không có gate yêu cầu ack. Chưa có retry policy/dead-letter UI/exactly-once effects.

## Còn lại

UI quản lý LLM/Agent/MCP/Skill/Tool đã có; xem [System UI](SYSTEM_UI_2026-11-10.md).
Các phần còn lại gồm MainAgent/Auto/Pentest chuyên biệt, task model
chain/quota failover/usage ledger, code editor cho custom tools, deferred MCP,
browser image workflow, trigger merge policies hay multi-user auth. Token hiện là
quyền admin local. Coverage giữ nguyên. Test dùng PG riêng, scripted model, MCP SDK
và HTTP local; kết quả cụ thể ghi ở CHANGE_TRACKING.md, chưa benchmark model/target thật.
