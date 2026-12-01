# Gắn finding với bằng chứng đã ghi

Ngày 2026-11-03, bản chính `dream#2/dream`. Đây là phần liên kết bằng chứng của mục 3.
Không thay coverage, tự chạy probe hoặc chứng nhận nội dung lỗ hổng bằng hash.

> **Cập nhật report version, 2026-11-03:** đã có report_evidence_version, kiểm version
> lúc save, trạng thái stale/unversioned/current và ghi chú export. Xem
> [GOAL_REPORT_COMPLETION.md](GOAL_REPORT_COMPLETION.md). Phần mô tả chưa port report
> freshness bên dưới giữ mốc triển khai binding ban đầu; không còn là trạng thái hiện tại.

## Worker ghi finding

Ví dụ tham số `report_finding` (ID chỉ là ví dụ):

```json
{
  "title": "Issue actually reproduced",
  "poc": "Recorded reproduction steps",
  "asset_ids": [12],
  "traffic_refs": [
    {"traffic_id": 21, "role": "baseline", "note": "Normal comparison"},
    {"traffic_id": 24, "role": "proof", "note": "Trigger and response"}
  ],
  "trace_refs": [{"activity_id": 38, "role": "verification", "note": "Command output"}]
}
```

Lấy traffic_id từ traffic_search/traffic_get, activity_id từ get_worker_trace của
intent tương ứng, rồi đọc nội dung trước khi chọn. Không lấy ID finding/asset/retest
event thay thế. URL/time/task filters chỉ tìm candidate, không tự chứng minh liên quan.
Ref xác định nguồn bản ghi; model vẫn phải đánh giá nó chứng minh đúng claim hay không.

- Omit/null hoặc [] không tạo binding, không kế thừa traffic từ intent. Thiếu capture,
  non-HTTP hoặc không có match thì giữ PoC/output và nêu giới hạn; không probe lại chỉ
  để có bản ghi. Finding không có ref vẫn lưu được.
- Mỗi mảng giữ thứ tự khai báo; trong batch HTTP đứng trước command, batch sau append
  phía cuối. Đây không tự suy thời gian xen kẽ HTTP/shell; Reporter phải đọc timestamp/trace.
- Role mặc định supporting. Ref trùng giữ role/note đầu; snapshot link đã có không bị
  sửa role/note, không tạo bản sao hoặc tăng version. [] không xóa binding hiện có.
- Tối đa 50 nguồn khác nhau/call. ID phải là bigint dương; bool, chuỗi số, số thực bị
  từ chối. Role/note sai hoặc field viết nhầm bị từ chối.
- Nguồn phải cùng task. HTTP proxy có thể có node_id=NULL. Command ref chỉ nhận
  activity kind=tool_use, summary bắt đầu `$ `, thuộc intent cùng task. Không nhận
  thinking, model prose hoặc fact/result; activity này chưa có exit_code/timed_out riêng.

Bất kỳ ref sai hoặc lỗi DB sau tạo snapshot đều rollback finding/edges/anchors/
snapshots/bindings mới. Callback chỉ chạy sau transaction thành công. Chưa có durable
outbox bảo đảm callback/Reporter scheduling không mất khi process tắt sau commit.

## Append, đọc và giới hạn quyền

Worker có `bind_finding_evidence(finding_id, traffic_refs, trace_refs, expected_version)`.
Version tùy chọn; truyền version cũ bị từ chối trước ghi. Chưa có unbind, edit hay reorder.

`get_finding_evidence(finding_id)` trả index: version, binding ID, snapshot hash, loại/id
nguồn, role/note/position và summary, không body. Mặc định 50, tối đa 100; khi has_more,
truyền next_after_position vào after_position. Truyền binding_id để lấy full snapshot,
không đọc lại nguồn sống hoặc gửi request.

Reporter/Retester chỉ đọc finding được giao; Worker đọc/append finding trong cùng task.
Hai tool mới dùng được trong wrap-up vì chỉ đọc/lưu dữ liệu có sẵn. Reporter có 6 tool,
không được bind/unbind hoặc testing. get_finding_detail có bound_evidence và version;
evidence/intent_evidence cũ và traffic_search vẫn là direct records/candidate, không
tự đổi thành explicit proof. Retester dùng binding như lịch sử; không dùng binding ID
thay fresh retest event ID và không suy trạng thái target hiện tại từ snapshot cũ.

## Lưu trữ và export

- `finding_evidence_snapshots`: task, loại/id nguồn, JSON content, SHA-256 ID. Hash từ
  JSON canonical sau scrub NUL, gồm source kind/id/task; datetime nguồn đổi thành chuỗi.
  Không hash byte gốc đã mất do capture/truncate, không phải chữ ký target.
- `finding_evidence_bindings`: finding, snapshot, role/note/position. Không FK tới nguồn
  sống: xóa nguồn không làm mất copy. Xóa task xóa bindings/snapshots cùng task; chưa
  GC snapshot mồ côi khi chỉ xóa một finding.
- `exploration_nodes.evidence_version`: mặc định 0 cho legacy; tăng khi thêm snapshot
  link mới. Không backfill/đoán binding từ source intent/URL cũ.
- Writer khóa finding, đọc share-lock nguồn; insert snapshot theo hash tăng dần tránh
  deadlock khi hai finding dùng nguồn theo thứ tự ngược. Reader share-lock finding khi
  đọc version/bindings; dùng được trong transaction của TaskOwner fence.
- Source thay đổi rồi bind lại tạo snapshot/version mới, copy cũ giữ nguyên. Reader/
  export kiểm hash và báo lỗi nếu lệch; không có tool sửa snapshot. DB admin vẫn được tin cậy.

Markdown có ID/role/nguồn và excerpt tối đa 6.000 ký tự/binding, báo rõ khi cắt; JSON
giữ toàn bộ nội dung đã lưu. Fence code đủ dài để backtick trong response không đóng
nhầm block. Không sửa report cũ trên đĩa. Schema idempotent, chỉ kiểm trên DB test ở
lượt triển khai; ứng dụng áp dụng khi bootstrap image mới. Không sửa `.env`/Juice Shop.

Chưa có report_evidence_version, chặn ghi report cũ hoặc tự chạy lại Reporter khi
append. Report đã lưu có thể dựa trên bộ bằng chứng trước, chưa được chứng nhận bao
phủ ref mới. Không đổi coverage hay finding state chỉ vì thêm ref. Tests không chứng
nhận claim đúng hoặc model thật chọn đúng bằng chứng.

## Kiểm chứng

`tests/test_finding_evidence.py` kiểm strict IDs, optional refs, order/role/dedup,
no auto-binding, atomic rollback, sai task/thinking, concurrent append/CAS/opposite
order, nguồn sửa/xóa, paging/assignment/fence, hash corruption, Worker lưu ref qua
LangGraph/callbacks thật, Reporter đọc copy sau xóa traffic gốc, Markdown/JSON và
task deletion cascade. Model scripted, dữ liệu fixture, PostgreSQL riêng; không gọi
target/provider thật. Kết quả và dọn test ghi trong entry tương ứng CHANGE_TRACKING.md.
