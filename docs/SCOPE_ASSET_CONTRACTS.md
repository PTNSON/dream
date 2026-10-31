# Giới hạn target và phân biệt URL — gói 3

Ngày cập nhật: 2026-10-31. Bản chính: `dream#2/dream`.

## Đã sửa gì

- Target `http://172.17.0.1:3000` được giữ cả HTTP, IP và cổng 3000. Không tự
  cho phép HTTPS, cổng khác, hoặc host con. Bước lấy scope dự phòng từ câu goal
  cũng giữ URL/port, thay vì chỉ lấy hostname như trước.
- HTTP không tự theo redirect. Mỗi địa chỉ tiếp theo được kiểm tra trước khi gửi.
  Redirect ngoài scope bị chặn; response redirect ban đầu vẫn được lưu làm bằng chứng.
- Scope trống chặn HTTP. URL chứa userinfo, scheme khác HTTP/HTTPS hoặc port sai
  bị từ chối. Host header không được khác địa chỉ thực sự của request.
- Proxy dùng cùng quy tắc với HTTP tool và coverage. Request HTTP/CONNECT ngoài
  scope qua proxy bị trả 403 trước khi chuyển tiếp. 403 do Dream tạo không được
  lưu thành response của target. Proxy không kết nối upstream để sniff certificate.
- `/Admin` và `/admin`, query `token=AbC` và `token=abc` được lưu thành asset riêng.
  Chỉ scheme/host được chuẩn hoá chữ thường; giữ nguyên chữ hoa/thường của path,
  query và fragment. HTTP method tiếp tục so sánh không phân biệt hoa/thường.
- Quy tắc scope mới nằm trong từng dòng `task_scope.scope_rules`, không lấy quyền
  từ metadata có thể bị task khác ghi đè trong bảng asset dùng chung.

## Cách khai báo

Tool `add_task_scope(kind, value, reason)` hỗ trợ:

| Kind | Ví dụ | Cho phép |
| --- | --- | --- |
| `url` | `http://app.example.test:3000/Admin` | Cùng scheme, exact host và effective port. Path không hạn chế scope; ví dụ này cho toàn origin `http://app.example.test:3000`. |
| `host_port` | `app.example.test:3000`, `[::1]:3000` | Exact host + port, HTTP hoặc HTTPS. |
| `subdomain` | `app.example.test` | Exact hostname, mọi port HTTP/HTTPS; không tự gồm host con. |
| `root_domain` | `example.test` | Domain đó và host con theo ranh giới dấu chấm, mọi port HTTP/HTTPS. |
| `ip` | `192.0.2.1`, `::1` | Exact IP literal, mọi port HTTP/HTTPS. |
| `cidr` | `192.0.2.0/24`, `2001:db8::/32` | IP literal thuộc network, mọi port HTTP/HTTPS. Không tự resolve hostname thành IP để cấp quyền. |

Cổng mặc định HTTP 80 và HTTPS 443 được coi tương đương khi có/không viết port.
Host chuẩn hoá IDNA, trailing dot và IPv6; path/query vẫn giữ nguyên. Các rule được
kết hợp theo OR, gồm nhiều rule trên cùng asset. Scope vẫn do Goals/operator khai
báo; prompt Goals đã cập nhật để dùng `url`/`host_port` khi người dùng nêu URL/port.
Regex fallback chỉ áp dụng nếu Goals chưa khai báo scope, không phải bộ hiểu mọi
câu cho phép/cấm trong ngôn ngữ tự nhiên.

Snapshot Weaver đã audit có `db/task_scope.go::stripHostPort` chủ động loại port
khỏi task scope. Dream giữ port URL để tôn trọng target đã chỉ định; không tuyên bố
quy tắc này giống Weaver hoàn toàn.

## Coverage

Giữ cách tính theo các asset task đã chạm tới, có anchor từ Intent/Fact/Finding.
Mẫu số nay lọc bằng cùng policy host/port/CIDR dùng cho HTTP và proxy. Ví dụ task
chỉ có scope `http://app.example.test:3000` thì endpoint cổng 3001 không được tính.
Asset chỉ có hostname, không có port, cũng không tự được coi là khớp URL rule.
Tử số vẫn là asset có Fact/Finding anchor trực tiếp; không tự kế thừa anchor,
không sửa ý nghĩa `tested`, không chứng nhận đã kiểm đủ endpoint hoặc loại lỗ hổng.

## Dữ liệu cũ và nâng cấp

- `schema.sql` thêm cột JSONB nullable `task_scope.scope_rules`, chạy lại an toàn.
  Dòng cũ NULL được đọc theo loại asset: root_domain gồm descendants, subdomain
  exact host, ip/CIDR tương ứng, service/endpoint dùng URL origin. Không thể khôi
  phục port đã bị bỏ mất ở task cũ; scope hostname/IP cũ vẫn không hạn chế port.
- Sau schema bootstrap, `create_pool` chạy `storage/migrations.py` để sửa key URL
  dựa trên payload hiện còn. Migration khoá bảng asset trong transaction, chạy lại
  không đổi kết quả; lỗi giữa chừng rollback cả các key tạm.
- Giữ ID, payload, timestamp, anchor và edge cũ. Nếu nhiều row cùng chuẩn hoá về
  một key, giữ row đã có canonical key (nếu có, nếu không thì ID nhỏ nhất); row
  còn lại chuyển sang key `legacy-asset:<id>`. Row URL không hợp lệ cũng chuyển
  sang namespace này. Không gộp/xoá row hay chuyển bằng chứng giữa các ID.
- Không thể tách chính xác dữ liệu `/Admin` và `/admin` đã bị gộp trong lịch sử.
  Payload cũ chỉ cho biết biến thể còn lưu sau cùng. Migration không tự tạo Fact
  hay kết luận lại coverage của task cũ. Muốn benchmark thay đổi, tạo task/run mới.
- Đây là thay đổi cách tạo key; không chạy đồng thời binary cũ vẫn lowercase toàn
  URL với binary mới trên cùng database. Migration quét service/endpoint lúc
  bootstrap; cần tính thời gian khoá bảng nếu về sau asset table lớn.
- Trong lượt triển khai này chỉ chạy migration trên database test riêng, chưa
  kết nối/migrate database ứng dụng của người dùng.

## File liên quan và giới hạn

`backend/dream/scope.py` là matcher chung. Các đường dùng: `storage/assets.py`,
`storage/exploration.py`, `tools/web.py`, `proxy.py`, `engine/engine.py`.
`main.py`, `tools/goals.py`, `prompts/goals.py` giữ đúng kiểu scope khi tạo task.
`storage/db.py` gọi migration; `backend/requirements.txt` khai báo trực tiếp `idna`.

Đây chưa phải firewall/sandbox cho shell. Lệnh tự mở socket, bỏ qua proxy hoặc dùng
giao thức khác vẫn cần cách ly mạng bên ngoài; không thể bảo đảm chỉ nhờ prompt.
DNS rebinding/resolved-address pinning và path-prefix scope chưa được triển khai.
Proxy vẫn dùng state chung trong process, chưa hỗ trợ nhiều Engine đồng thời.
HTTP tool tắt proxy môi trường ngầm (`trust_env=False`), chỉ dùng proxy Dream khi bật.
Policy của proxy là snapshot lúc khởi động Engine; HTTP tool đọc policy mỗi hop.
Chưa sửa recovery, API lifecycle, độ đầy đủ của transcript hay tiêu chí proof/coverage.

## Kiểm tra

`test_scope.py` dùng matcher thật, HTTPX MockTransport/StructuredTool và PostgreSQL
riêng: exact origin/port, root/exact host, IPv4/IPv6/CIDR/IDNA, scope trống, URL sai,
fallback URL, path/query case, redirect, cookie/method semantics, bằng chứng từng
hop, task isolation, nâng schema/key lặp lại, giữ anchor và rollback khi migration lỗi.

`test_proxy_scope.py` chạy mitmproxy thật với server loopback tạm: request hợp lệ,
redirect khác port, giả Host header và CONNECT ngoài scope. Không gọi Juice Shop,
target thực hoặc LLM provider. Test này skip rõ ràng nếu không có mitmproxy.

Kết quả cuối: Linux Python 3.12 + PostgreSQL 16-alpine + mitmproxy thật:
**81/81 đạt, không skip** (36,377 giây). Windows Python 3.11 + PostgreSQL 17.6
test riêng: **77 đạt, 4 proxy test skip** vì thiếu mitmproxy (49,423 giây).
Đã dọn môi trường test, dừng PostgreSQL Windows, xác nhận không còn container/network
Linux dành riêng cho kiểm tra. AST parse 61 file Python và kiểm tra whitespace đạt;
96 bytecode file có sẵn giữ nguyên. Chưa chạy benchmark model/target thật.
