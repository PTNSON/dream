# Gói 1 — Goal proof và context Planner–Worker

Ngày triển khai: 2026-10-31. Bản áp dụng: `C:\Users\MKhang\Desktop\dream#2\dream`.

## Mục tiêu và phạm vi

Agent phải đọc được nguồn gốc của một hướng kiểm thử và những kết quả đã ghi, rồi dùng một node bằng chứng hợp lệ để chứng minh goal. Gói này xử lý phần đầu của C06/C09/C11 trong audit core. Không đánh dấu toàn bộ các nhóm đó đạt parity với Weaver.

## Goal proof

Tool yêu cầu đủ ba tham số:

```json
{"goal_id": 20, "evidence_id": 18, "reason": "Vì sao kết quả đã ghi đáp ứng outcome của goal"}
```

- Hai ID phải là số nguyên dương trong giới hạn PostgreSQL bigint; schema từ chối ép kiểu bool/float/string thành ID.
- `goal_id` thuộc task hiện tại và là goal. Chỉ chuyển từ `open` sang `met`; goal đã met/abandoned trả false, không ghi đè proof cũ.
- `evidence_id` là **exploration node ID** của fact/finding đang `confirmed`, cùng task. Không phải ID của bảng traffic evidence hoặc activity.
- `reason` không được rỗng sau khi bỏ NUL/khoảng trắng.
- Store khóa các node theo thứ tự ID và ghi trạng thái, thời gian, cạnh `proves` và `payload.proof` trong cùng transaction. Khi hai lời chứng minh cạnh tranh, chỉ một lời được lưu. Nếu ghi cạnh lỗi, toàn bộ thay đổi được rollback.
- `payload.proof` có dạng `{"evidence_id": 18, "reason": "..."}`. Giữ nguyên text/vulnclass và các trường payload cũ.

Store kiểm tính hợp lệ của tham chiếu và trạng thái. Agent vẫn phải đánh giá nội dung bằng chứng có thực sự đáp ứng mục tiêu hay không; inferred fact hoặc fact “chưa test” không tự biến thành bằng chứng hoàn tất chỉ vì có ID hợp lệ. Chưa có structured execution-status/acceptance policy ở gói này. Proof cũng chưa tự bị thu hồi khi bằng chứng thay đổi về sau.

## Lineage và node detail

- Overview giữ các trường cũ và bổ sung `parents`, `yields`, `from_intent` cho các node trong danh sách context; intent/fact có `summary`, recent fact có `confidence` ở cấp ngoài để khớp prompt.
- `node_detail` trả payload, state, owner, blocked_reason, actual anchored asset IDs và direct lineage. Duyệt sâu bằng cách đọc tiếp các node ID liên quan.
- Các cạnh nối sang node của task khác bị loại khỏi context, kể cả dữ liệu legacy có edge sai task.
- `add_intent` nhận finding parent và tạo Finding → Intent `derived_from`. Fact → Intent hiện tại được giữ. Parent goal/intent/begin vẫn được hỗ trợ qua `spawns` để tương thích local contract của Dream.
- Parent không tồn tại, khác task hoặc sai loại bị từ chối trước khi tạo intent. IDs lặp được gộp. Không tự sửa hoặc backfill parent/cạnh cũ.
- `frontier_open` là tổng số intent open thật; `open_intents` vẫn chỉ là sample tối đa 20 và được sắp theo priority. Hai giá trị phục vụ mục đích khác nhau.

`from_intent` là nguồn trực tiếp của một kết quả theo cạnh `yields`; không phải toàn bộ ancestry. Các thao tác ghi kết quả chuẩn của Dream tạo một source intent cho mỗi result node.

## Tool đọc context

| Agent | Tool được bổ sung |
| --- | --- |
| Planner | `get_worker_output`, `get_worker_trace`, `search_worker_traces` |
| Worker | `node_detail`, `list_findings`, `list_assets`, `get_worker_trace` |

Reporter giữ bộ 5 tool hiện có; không mở rộng quyền probing. Worker vẫn chỉ ghi kết quả cho intent được bind.

`get_worker_output(intent_id)` trả latest saved `result`, hoặc `text` nếu chưa có result; kèm `activity_id`, state, summary, final_text. Đây là output **đã được ghi vào activity**, không khẳng định đang giữ đầy đủ câu trả lời cuối hoặc transcript của mọi LLM step. Khi chưa ghi output, activity_id là null và nội dung rỗng.

`get_worker_trace` có hai cách dùng:

```json
{"intent_id": 12, "limit": 20, "after_id": 0, "query": ""}
```

Trả lightweight index các activity theo ID tăng dần. Có `has_more`, `next_after_id`; truyền cursor đó vào lần tiếp theo. Limit mặc định 20, tối đa 100. Có thể lọc literal substring trên summary/detail. Index không kèm full detail.

```json
{"intent_id": 12, "step_ids": [40, 42]}
```

Trả full **stored** detail cho tối đa 5 step IDs phân biệt, theo thứ tự được yêu cầu. IDs trùng được gộp; ID không tồn tại, sai task/intent hoặc không hiển thị sẽ làm cả yêu cầu bị từ chối. Không kết hợp với query/after_id. Thinking steps không được trả. Full stored detail vẫn chịu giới hạn của nơi capture ban đầu; không khôi phục nội dung đã mất trước khi lưu.

`search_worker_traces` vẫn trả dạng lightweight cũ; các ký tự `.`, `%`, `_`, `\` nay được tìm như literal text thay vì áp regex/SQL wildcard. Số kết quả được giới hạn tối đa 50. Muốn đi qua một intent dài hơn giới hạn search, dùng trace cursor.

`list_findings`/`list_assets` của Worker là lookup các kết quả gần đây có giới hạn, không phải cơ chế dedup tự động hoặc danh mục toàn bộ asset chưa test. Chưa bổ sung `list_untested_assets` trong gói này.

## Tương thích và migration

- Không cần đổi schema: proof dùng JSONB hiện có, trace dùng activity hiện có.
- Không backfill các goal đã met hoặc sửa kết luận cũ. Cần review riêng các goal legacy không có proof.
- Các caller của `prove_goal` phải truyền evidence ID; đây là thay đổi hợp đồng có chủ đích.
- Direct asset anchors, semantics coverage và migration derived_from trước đây giữ nguyên.
- Chưa thay scope, deadline/cancel/recovery, report evidence version, compose hoặc API lifecycle. Các mục đó tiếp tục nằm trong backlog audit.

## Kiểm chứng

Chạy toàn bộ suite bằng Python của `.venv` với `DREAM_TEST_PG_DSN` trỏ PostgreSQL 17.6 mới, riêng tại port 55449: **40/40 pass, 0 skip** ở lượt triển khai ban đầu. Gồm 29 test database và 11 test không cần database. Cluster riêng bind 127.0.0.1; các test tạo/drop schema ngẫu nhiên. Không sử dụng database ứng dụng, LLM provider hay target.

Các gate chính: missing/invalid proof; sai task/kind/state; rollback khi lỗi cạnh; hai proof đồng thời; finding parents; lineage loại cạnh sai task; frontier nhiều hơn sample; trace hơn 50 steps với cursor; full detail; literal search; isolation theo task/intent/step; StructuredTool schema và một Planner LangGraph thật dùng model kịch bản để đọc context rồi prove goal.

Test scripted model xác nhận luồng tool/data hoạt động, không đo chất lượng suy luận của model thật hoặc chứng nhận parity toàn bộ Weaver.
