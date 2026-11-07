# Kiểm tra lại một finding

Cập nhật 2026-11-03, bản chính `dream#2/dream`. Đây là phần Retester của mục 3;
chưa hoàn thành toàn bộ bằng chứng, coverage và Reporter.

> Cập nhật cùng ngày: Retester có thêm `get_finding_evidence` đọc bản sao bằng chứng
> gốc của finding, kể cả traffic/log nguồn đã xóa. Đây vẫn là lịch sử, không được dùng
> binding ID làm test_event_id của lần retest. Xem
> [FINDING_EVIDENCE_CONTRACTS.md](FINDING_EVIDENCE_CONTRACTS.md).

## Cách chạy

Sau khi build image chứa thay đổi, chạy từ thư mục dự án:

```powershell
docker compose run --rm dream python -m dream.main --task 4 --retest 12
```

Thay 4 bằng task ID và 12 bằng finding ID. Có thể retest finding đang confirmed hoặc
dismissed. Mỗi lần là một phiên mới, dùng scope/constraints cũ và giữ khóa task để
không đua với Worker hoặc một lượt retest khác. Không tự chạy lại Goals/Planner.

## Khi nào được kết luận?

| Kết luận | Yêu cầu | Sau khi phiên kết thúc bình thường |
| --- | --- | --- |
| `reproducible` | Có kết quả probe mới trong chính phiên này; agent xác nhận đã thấy hành vi lỗi gốc và giải thích trong detail | Finding chuyển confirmed, bỏ cờ fixed cũ |
| `fixed` | Có probe thử lỗi và một probe đối chứng bình thường riêng; xác nhận điều kiện kiểm tra tương đương; xác thực vẫn đúng hoặc lỗi gốc không cần đăng nhập; agent không thấy hành vi lỗi | Finding chuyển dismissed, fixed=true |
| `cannot_confirm` | Không đủ điều kiện trên, mất target/auth, WAF, lỗi, timeout hoặc chưa chạy đủ | Giữ trạng thái finding trước đó |

Không coi request thất bại là bằng chứng lỗi đã được sửa. HTTP 200 cũng không tự
chứng minh đúng user, role hay dữ liệu mong đợi: agent phải đọc nội dung và đối chiếu
PoC gốc. Lỗi có thể trả 4xx/5xx khi tái hiện thành công; mã HTTP không tự quyết định
`reproducible`. Trường hợp không chắc phải chọn `cannot_confirm`.

## Agent dùng gì?

- `get_retest_context`: finding gốc, source intent, chỉ mục traffic lịch sử và retest cũ.
  `traffic_get` đọc nội dung traffic trong đúng task; lịch sử không phải proof mới.
- `http_request`, `web_fetch`, `run_command`: thử có giới hạn trong scope/Guard hiện có.
- `get_retest_observations`: lấy ID kết quả tool đã lưu trong chính phiên hiện tại;
  mặc định trả 10 quan sát gần nhất và tổng số. Chỉ kết quả HTTP/shell được dùng để
  xét điều kiện verdict ở bản này. Chưa định nghĩa proof contract cho custom domain tools.
- `conclude_retest`: lưu đúng một yêu cầu kết luận mỗi phiên. `detail` bắt buộc giải
  thích bước thử, kết quả, identity/prerequisites và giới hạn. ID do tool cung cấp,
  không đoán hoặc dùng ID của finding/traffic như event ID.

`reproducible` cần `test_event_id`, `issue_observed=true`.

`fixed` cần `test_event_id`, `control_event_id` khác nhau,
`prerequisites_verified=true`, `issue_observed=false`,
`authentication=verified|not_required`. Khi verified, cần `auth_event_id` của phép
kiểm tra identity/session thành công; có thể dùng cùng event đối chứng nếu nó thực
sự kiểm tra cả identity. Chỉ chọn not_required khi lỗi gốc không cần xác thực.

Backend kiểm event thuộc đúng task/finding/phiên Retester và có tool_start/tool_end
ghép đúng run ID. Output lỗi, blocked, timeout, output không đọc được không đủ proof.
HTTP đối chứng/auth cần 2xx; HTTP thử lỗi âm tính không được là 5xx/429. Shell đối
chứng/thử âm tính cần exit 0 và không timeout; output exit khác 0 vẫn có thể là dữ
liệu tái hiện một lỗi, nhưng agent phải giải thích được nội dung thực tế.

Đây là kiểm tra điều kiện tối thiểu và nguồn bằng chứng, **không phải bộ tự chứng minh
nội dung lỗ hổng**. Backend chưa tự biết hai probe có cùng identity, đủ quyền, đúng
payload gốc, đúng endpoint hoặc đã vượt WAF. Những nhận định đó vẫn do model đưa ra,
cần đọc proof/PoC để đánh giá. Không dùng test scripted làm chứng nhận model thật.

## Kết luận chỉ có hiệu lực sau khi agent kết thúc

`conclude_retest` lưu yêu cầu trong `verification.requested_conclusion`; bản ghi còn
`finalized=false`, `conclusion=cannot_confirm` và chưa thay đổi finding. Khi invocation
kết thúc bình thường và trạng thái session được lưu completed, Engine chốt kết luận
và trạng thái finding trong cùng transaction. Gọi finalize lại không tạo bản sao.

Nếu timeout, cancel, model lỗi sau khi lưu yêu cầu, hoặc agent chưa lưu verdict hợp lệ,
Engine lưu `cannot_confirm` cùng lý do. SIGKILL trước finalize để lại bản ghi pending,
không đóng finding; chưa có cơ chế chạy tiếp riêng phiên Retester cũ. Nếu không tạo
được session history, không nhận proof cho fixed/reproducible; Engine ghi một kết quả
cannot_confirm nếu database còn ghi được. DB không truy cập được thì CLI có thể báo
lỗi và không hứa có bản ghi kết luận; kết quả staged chưa được coi là fixed.

Log operator vẫn best-effort. Kết quả đã ghi thực sự có thể dùng làm proof; việc không
thấy log không chứng minh request chưa gửi. Không dựng checkpoint/replay từ log và
không thay policy resume Worker theo Weaver vừa triển khai.

## Dữ liệu và báo cáo

`finding_retests` thêm `session_id`, `verification`, `finalized`. Một session chỉ có
một retest row. Các cột được thêm idempotent khi bootstrap, row lịch sử mặc định đã
finalized nhưng không được tự bổ sung proof hay chứng nhận lại. Chỉ chạy migration
trên DB test riêng trong lượt triển khai; database ứng dụng áp dụng khi chạy image mới.

Markdown/JSON export có kết luận, pending/finalized, session ID và các event ID test,
control/auth. Đọc log bằng `--logs <task_id> --format json`; lọc các event có session
ID đó. Bộ lọc CLI `--intent` vẫn dành cho intent, chưa có bộ lọc finding/session riêng.
Không đưa thinking/operator log vào tool tra cứu chéo của Planner/Worker.

Giữ report gốc và lịch sử retest. Chưa làm report freshness/version hoặc buộc Reporter
viết lại khi finding đổi trạng thái; đó là phần tiếp theo của mục 3. Không sửa mẫu số
hoặc định nghĩa coverage ở lượt này. `cannot_confirm` giữ nguyên một finding từng
dismissed; nó không chứng nhận finding hiện vẫn fixed.

## Đối chiếu Weaver và kiểm chứng

Weaver local `agent/retester.go::RetesterDefaultPrompt` yêu cầu môi trường/đăng nhập/
điều kiện tương đương và đối chứng hoạt động trước fixed; lỗi quyền, target, WAF hoặc
thiếu bằng chứng phải inconclusive. Dream giữ tên verdict sẵn có là cannot_confirm/
reproducible. Dream bổ sung kiểm ID kết quả thực tế để thực hiện hợp đồng trong kế
hoạch core; không tuyên bố Weaver có cùng schema hoặc mọi kiểm tra backend này.
Việc re-confirm khi tái hiện lại là yêu cầu riêng trong kế hoạch Dream; prompt Weaver
đã đối chiếu chỉ nói verdict fixed tự cập nhật disposition, verdict khác giữ nguyên.

`tests/test_retest.py` dùng PostgreSQL riêng, LangGraph/callbacks thật và model lập
trình sẵn. HTTPX MockTransport trả dữ liệu fixture, không gửi request target/provider.
Kiểm fixed/reproducible, mất target/auth/server error, thiếu probe, nguồn proof khác
phiên/task, verdict trùng, pending, rollback, timeout/cancel/error sau khi lưu yêu cầu,
log session không tạo được, không gọi conclude và Markdown/JSON export.
Kết quả chạy và việc dọn test được ghi trong entry tương ứng ở CHANGE_TRACKING.md.
