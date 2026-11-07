# API đọc hai graph, ba cách xem trên UI

Cập nhật 2026-11-04. Đây là backend để FE vẽ Asset Graph tổng quát,
Asset/Coverage Graph theo task và Exploration Graph theo task. Chưa triển khai UI.
Các route chỉ đọc PostgreSQL, không gọi model, không tạo task/job và không đổi coverage.

## Ba màn hình

| Màn hình | API | Phạm vi |
| --- | --- | --- |
| Asset Graph tổng quát | `GET /api/assets/graph` | Kho asset chung của mọi task, quan hệ parent → child. Không có tỷ lệ `tested` toàn cục. |
| Asset/Coverage Graph task | `GET /api/tasks/{task_id}/asset-graph` | Asset được node của task neo, asset trực tiếp trong task_scope, cộng node cha để nối cây. |
| Exploration Graph task | `GET /api/tasks/{task_id}/graph` | Begin, Goal, Intent, Fact, Finding, Hint, Digest cùng các cạnh thuộc task. |

Mọi route trong tài liệu yêu cầu `Authorization: Bearer <DREAM_API_TOKEN>` và trả
`Cache-Control: no-store`. Đây là API người vận hành có quyền dùng token quản trị hiện tại;
chưa có ACL nhiều người dùng. Không đăng ký các route này thành tool cho agent, không đổi
phạm vi của tool agent hoặc scope HTTP. Global view không tự thêm asset vào task.

Asset task chỉ mở rộng **lên các node cha**, không lấy mọi con của một domain dùng chung.
Endpoint do task khác phát hiện không tự xuất hiện chỉ vì cùng domain hoặc cùng origin.
Nếu cần xem toàn kho dùng global view; đây không phải thay đổi mẫu số coverage.

## Bộ lọc và phân trang graph

Cả ba graph có `after_id=0`, `node_limit=100`, `edge_cursor` tùy chọn và
`edge_limit=200`. Mỗi limit nằm trong 1..500. Node/cạnh được tải thành hai luồng độc lập.

- Exploration có `kind`, `state`, `q`, `node_id`. `node_id` lấy một node và hàng xóm trực tiếp.
  Bộ lọc kind/state/q áp dụng lên node; chỉ giữ cạnh có cả hai đầu trong tập đã lọc.
- Asset có `type`, `q`. Search trên canonical key là substring literal, không diễn giải `%`
  hoặc `_` thành wildcard. Giữ các node cha cần thiết dù chúng không khớp bộ lọc.
- Các type asset hỗ trợ: root_domain, subdomain, ip, service, endpoint. Chưa port app/company
  coverage node kiểu Weaver. Exploration có đủ các kind của schema Dream.

Ví dụ response rút gọn:

```json
{
  "schema_version": 1,
  "view": "exploration",
  "task_id": "12",
  "nodes": [{"id":"21","key":"node:21","kind":"intent","state":"running","label":"Inspect login"}],
  "edge_nodes": [{"id":"20","key":"node:20","kind":"goal","state":"open","label":"Inspect authentication"}],
  "edges": [{"src":"20","dst":"21","rel":"spawns"}],
  "total_nodes": 150,
  "total_edges": 160,
  "page": {
    "nodes": {"after_id":"0","limit":100,"has_more":true,"next_after_id":"120"},
    "edges": {"limit":200,"has_more":false,"next_cursor":"opaque-cursor"}
  }
}
```

Response thật còn có `snapshot_at` và `filters`. Node và edge IDs trả dạng **chuỗi** để
không mất độ chính xác với PostgreSQL bigint trên JavaScript. Cạnh dùng `src`/`dst` là ID,
không phải chuỗi `key` đã thêm namespace. Asset có `key: asset:<id>` và `canonical_key`
riêng chứa khóa nghiệp vụ. Không dùng canonical key làm khóa duy nhất của phần tử UI.

`edge_nodes` bổ sung hai đầu của cạnh chưa nằm trong node page hiện tại. Vì thế mỗi
response đều vẽ được các cạnh đã trả mà không có đường nối tới một ID không tồn tại.
Không tính `edge_nodes` là một trang node mới; merge/deduplicate theo `id` trong từng graph.
Chúng có cùng summary DTO và có thể trùng node đã nhận từ request trước.

Cách tải đủ một graph tĩnh:

1. Gọi từ `after_id=0`, không có edge_cursor.
2. Merge `nodes` và `edge_nodes` theo id; merge cạnh theo `(src,dst,rel)`.
3. Gửi `page.nodes.next_after_id` và `page.edges.next_cursor` cho request kế tiếp.
4. Dừng khi **cả hai** `has_more` đều false. Cursors vẫn giữ vị trí cuối khi một luồng hết,
   nên có thể tiếp tục luồng còn lại mà không quay về đầu.

Cursor cạnh là opaque, gắn với graph/task/filter/focus. Đổi bộ lọc phải bắt đầu lại;
cursor không khớp trả 400. Cursor không phải token cấp quyền; SQL luôn lọc lại task.

Mỗi response dùng một transaction read-only repeatable-read: counts, node/cạnh, endpoints,
scope flags và coverage nhất quán với nhau trong request. Không giữ transaction qua HTTP
hoặc giữa hai lần tải trang. Các trang của task đang chạy có thể thấy các mốc khác nhau;
FE cần bắt đầu lại chu kỳ refresh để nhận cạnh mới hoặc thay đổi trên node cũ.
Đây chưa phải API event stream hay snapshot nhiều trang bất biến.

## Ý nghĩa asset theo task

Mỗi node asset task có:

- `direct`: có anchor của chính task hoặc membership trực tiếp trong task_scope.
- `context_only`: chỉ được thêm qua quan hệ cha để dựng cây (`!direct`).
- `matches_filter`: thuộc tập asset task khớp bộ lọc type/q, trước khi thêm node cha.
- `in_scope`: kết quả policy scope hiện tại, có xét origin/port/CIDR như core.
- `coverage_eligible`: trong mẫu số hiện tại, tức có anchor từ intent/fact/finding của task
  và thỏa scope. Node cha hoặc asset mới chỉ được khai scope không tự nằm trong mẫu số.
- `tested`: coverage_eligible và có anchor Fact/Finding, đúng cách đếm cũ, kể cả Fact bị
  dismissed hoặc chỉ ghi chưa thực hiện. Không suy luận ngữ nghĩa test từ nội dung Fact.
- `intent_count`, `fact_count`, `finding_count`: số node của task neo trực tiếp vào asset.

`coverage` trong response gọi nguyên `Store._coverage` và là tỷ lệ **toàn task**, không phải
chỉ những node khớp filter hoặc trang đang xem. `total_nodes` là số asset của view gồm node
cha/scope; nó có thể lớn hơn `coverage.in_scope`. Không dùng hai con số đó thay cho nhau.
Global view có `matches_filter`/`context_only`, không có in_scope/tested vì chúng cần task.

## Bấm vào node/asset

| Route | Dùng để |
| --- | --- |
| `GET /api/tasks/{id}/nodes/{node_id}` | Full payload của node, state/owner/priority/thời gian, parents/yields/source intent, asset IDs và số cạnh. Finding có report freshness/version. |
| `GET /api/assets/{asset_id}` | Full asset payload tổng quát, số cha/con. |
| `GET /api/tasks/{id}/assets/{asset_id}` | Full asset payload trong view task, scope/coverage flags và số cha/con trong view đó. |
| `GET /api/assets/{asset_id}/neighbors` | Mở nhánh toàn cục, `direction=children\|parents`, `after_id`, `limit`. |
| `GET /api/tasks/{id}/assets/{asset_id}/neighbors` | Mở nhánh chỉ trong tập asset task cùng node cha, không lấy nhánh task khác. |
| `GET /api/tasks/{id}/assets/{asset_id}/references` | Các node neo trực tiếp vào asset trong task, optional kind/after_id/limit. |
| `GET /api/assets/{asset_id}/tasks` | Danh sách task tham chiếu trực tiếp qua anchor/task_scope; không suy thêm task dùng asset con. |
| `GET /api/tasks/{id}/history` | Lịch sử agent của task, `after_id`, `limit` tối đa 100. |
| `GET /api/tasks/{id}/intents/{intent_id}/history` | Lịch sử theo Intent, cùng cursor/limit. |

Graph chỉ trả nhãn tối đa 500 ký tự, không kéo theo toàn bộ PoC/report/chi tiết của mọi
node. Full payload chỉ đọc khi bấm chi tiết. Các ID quan hệ trong detail trả chuỗi; nội dung
payload/model/tool giữ nguyên dữ liệu đã lưu, không chuyển đổi các số bên trong payload.
Mảng lineage/asset IDs trong một node detail không bị cắt; graph focus/neighbor routes và
asset references/history có phân trang. Payload rất lớn của một node vẫn là một response lớn.

Neighbors trả `center`, `nodes`, `edges`, `has_more` và `next_after_id`. References trả `nodes`;
asset task links trả `tasks`, có `anchored`/`in_task_scope`. Các route một luồng này dừng khi
has_more=false và next_after_id=null. Task/node/asset không tồn tại trong view trả 404;
ID/filter/cursor sai trả 400/422. Conversation-only workspace không được giả làm task graph.

History trả message/tool payload đã ghi trong PostgreSQL, session_id và run_id. Tool events
có `tool_name`, tra từ tool_start cùng session/run khi callback kết quả thiếu tên. Ghép tool
theo cặp session_id/run_id, không nhầm với tool_call_id của model. Chỉ hiển thị nội dung model
thực sự trả về, không suy diễn hidden thinking. Session summary vẫn giới hạn 100 bản gần nhất
với cờ `session_summaries_truncated`; event stream được tải đủ qua cursor. Snapshot JSONL
toàn lịch sử vẫn dùng các route đã có trong [JSONL_HISTORY.md](JSONL_HISTORY.md).

## Đối chiếu Weaver và phần chưa port

Đã đọc local ScopeWeaver `d999b19c0221680ffb32d84592510d820babafd4`:

- `server/server.go::explorationGraph/explorationNodes`: nodes+edges và node/hàng xóm để
  dựng UI. Weaver graph overview giới hạn Nodes(2000)/Edges(5000); Dream thêm hai cursor và
  endpoint nodes có giới hạn mỗi trang. Đây là API tương ứng, không copy nguyên DTO/URL.
- `taskCoverageGraph/taskAssetRefs`, `db/task_scope.go::BuildCoverageGraph`,
  `db/task_assets_context.go`: asset hierarchy/tested/scope và references cho drawer.
  Dream giữ mẫu số/Fact-or-Finding của mình theo yêu cầu, không dùng coverage Weaver.
- `web/.../_tabs/graph-tab.tsx`, `coverage-graph-tab.tsx`: hai view task. Asset Graph tổng
  quát là API được người dùng yêu cầu bổ sung cho Dream; không tuyên bố Weaver có cùng
  global graph endpoint/UI. Dữ liệu global asset dùng nguồn PostgreSQL đã có.

Dream chưa gộp direct source task như Weaver; graph task chỉ chứa dữ liệu của chính task.
Đã bổ sung live SSE, full traffic/evidence/report và job Reporter/Retester API trong
[gói hoàn tất sáu bước](CORE_API_COMPLETION_2026-11-04.md). Chưa có UI/G6/layout, ETag,
sửa graph/attach asset qua API hoặc snapshot bất biến qua nhiều request. Chưa benchmark
kho asset rất lớn. Graph readers không đổi quyền tool, coverage hoặc model/prompt.

## Kiểm thử

`test_graph_api.py` kiểm tra global/task views, phân trang node/cạnh lớn hơn 100, bigint
ID và cursor, endpoint nodes, asset filter/ancestor cycles, same-host task isolation và
cạnh legacy chéo task, references/neighbor/task links, report freshness/full payload,
history tool-name correlation, read-only snapshot khi có writer, auth/status/OpenAPI.
Chỉ dùng DB/schema riêng và dữ liệu fixture; không chạy agent hoặc gửi request target.
