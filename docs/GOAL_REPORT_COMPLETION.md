# Dừng khi đủ goal và nhận diện report dùng bằng chứng cũ

Ngày 2026-11-03. Gói số 1 sau đối chiếu toàn hệ thống. Theo yêu cầu người dùng,
**giữ nguyên coverage**: tập asset, Fact/Finding anchors, thang pct và scope không đổi.

## Đã đối chiếu Weaver trước khi sửa

Checkout `C:/Users/MKhang/Desktop/weaver/scopeweaver`, HEAD `d999b19c`:

- `server/engine.go`, nhánh `case met`: lưu task `done`, gọi
  `cancelExec(AbortGoalMet)` ngay; Worker dừng nhận intent của task terminal.
- `db/finding_traffic.go`: `LockFindingEvidenceTx` khóa finding và so sánh version;
  `SetFindingReportVersionByNodeID` lưu report cùng `report_evidence_version`.
  Không truyền version thì dùng 0 khi chưa có bindings, -1 khi đã có bindings.
- `agent/promptcatalog.go`, `ReporterDefaultPrompt`: truyền version đã thực sự đọc;
  nếu conflict thì đọc lại và viết lại, không chỉ thay version rồi gửi bản cũ.
- `agent/finding_workflow.go`: Reporter bind traffic là workflow riêng khi bật cờ;
  gói này không tự thêm quyền bind hay bật tính năng đó trong Dream.

## Task kết thúc như thế nào

`complete_if_goals_met` chỉ đổi task `open` thành `achieved` khi tồn tại goal và
tất cả goal đều `met`. Không đợi intent `open`/`running` kết thúc. Engine kiểm tra
khi bắt đầu chạy, đầu round và sau khi Planner kết thúc round. Nếu Planner lỗi sau
khi proof đã commit, round tiếp theo vẫn nhận ra goal đã đạt.

Sau khi lưu thành công, Engine đóng nhận việc mới và hủy Worker đang chạy, không
chờ vòng polling 1 giây. Worker bị hủy được lưu `stopped`, lý do task đã đủ goal;
không ghi `done` cho công việc chưa hoàn tất. Intent chưa chạy giữ `open` trong
task terminal để còn lịch sử, nhưng `claim_next` không nhận chúng nữa.

Storage khóa task khi claim để phân thứ tự với cập nhật terminal. Claim đã thắng
trước thời điểm hoàn thành vẫn có thể tồn tại; Engine hủy nó bằng cơ chế dọn Worker
hiện có. Các Fact/Finding đã commit không bị xóa. Reporter đã xếp hàng vẫn được
chờ trong timeout hiện có trước khi xuất report/đóng pool.

Giữ tên trạng thái `achieved` của Dream thay vì `done` của Weaver. Giữ đường kết
thúc task không có goal theo frontier và quy tắc deadline hiện có. Không thêm task
nguồn, không nới kiểm tra `prove_goal`, không chỉnh stagnation trong gói này.

## Report gắn với phiên bản bằng chứng

`update_finding_report(finding_id, report_markdown, evidence_version=None)` khóa
finding trong cùng transaction với lưu report. Binding append cũng khóa finding,
nên hai thao tác không thể xác nhận một bản cũ là dựa trên bằng chứng mới.

- Truyền version đã đọc, đúng version hiện tại: lưu cả nội dung và version.
- Version không khớp: từ chối, giữ nguyên report cũ. Reporter phải đọc và viết lại.
- Bỏ version: tương thích Weaver, lưu 0 nếu evidence_version=0, ngược lại lưu -1.
  Không đoán version hiện tại để gắn cho nội dung chưa được xác nhận.
- Report lịch sử có version NULL: giữ nguyên và đánh dấu chưa biết version;
  chạy lại schema không tự chứng nhận report lịch sử.

Metadata xuất trong `get_finding`, finding context, evidence index/detail và JSON:

| `report_status` | Ý nghĩa |
| --- | --- |
| `missing` | Chưa có report có nội dung |
| `unversioned` | Có report nhưng không biết version đã đọc (NULL hoặc -1) |
| `stale` | Version report khác version bằng chứng hiện tại |
| `current` | Hai version khớp nhau |

Có thêm `report_evidence_version` và `report_stale` (true cho stale/unversioned).
Markdown giữ nguyên nội dung cũ kèm ghi chú cần viết lại hoặc chưa biết version.
Export lấy nội dung report, phiên bản và bindings dưới cùng khóa đọc để tránh
ghép report cũ với metadata của report vừa được ghi đồng thời.

Runner chỉ báo tổng hợp thành công khi agent có tool save thành công và report
vẫn `current` khi kiểm tra cuối. Với `DREAM_AUTO_REPORT=1`, resume task còn mở xếp
lại các report missing/stale/unversioned; kể cả khi goal đã đủ thì vẫn hoàn tất
report trước khi trả về. Task terminal vẫn không được mở lại bằng `--resume`.
Viết lại report cho task đã kết thúc qua CLI trong thư mục dự án:

```powershell
docker compose run --rm dream python -m dream.main --report-findings <task_id>
```

## Giới hạn còn giữ

- Version chỉ chứng nhận tập bindings được dùng, không tự chứng minh nội dung
  lỗ hổng, remediation hoặc độ đầy đủ của việc đọc bằng chứng.
- Không thêm binding mới thì nguồn traffic đổi/xóa không làm đổi version: snapshot
  đã đóng băng vẫn là bằng chứng được tham chiếu.
- Hai report lưu với cùng evidence version vẫn theo lần ghi cuối, như Weaver;
  chưa thêm report revision để chặn mọi kiểu ghi đè nội dung.
- Không tự chạy Reporter mỗi lần append khi task đang chạy; chưa có durable report
  job queue. Người vận hành dùng CLI; resume có xếp lại khi auto-report bật.
- Không thêm feature toggle/bind permission của Reporter, registry, API, MCP,
  compaction hoặc task nguồn. Coverage tiếp tục theo hợp đồng Dream hiện tại.

## Kiểm thử

`backend/tests/test_goal_report_completion.py` dùng PostgreSQL riêng và model
scripted local: đủ/từng phần goal, task terminal, claim cạnh tranh với completion,
hủy Worker và giữ Reporter, resume đã có proof, stale/unversioned/legacy report,
save cạnh tranh append, strict version input, conflict rồi đọc/viết lại, kiểm tra
cuối sau save và xuất Markdown/JSON. Các test cũ kiểm scope/anchors/coverage vẫn giữ.
Kết quả chạy cụ thể ghi ở `CHANGE_TRACKING.md`.
