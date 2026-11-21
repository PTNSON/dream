# Proxy và traffic của Dream sau đối chiếu Weaver

Ngày 21/11/2026. Bổ sung khả năng lưu và đọc traffic theo hướng Weaver, tiếp tục dùng PostgreSQL của Dream để giữ nguyên evidence ID, ranh giới task và hợp đồng finding/report hiện có.

## Những khả năng đã triển khai

| Chức năng | Dream hiện tại |
| --- | --- |
| HTTP/HTTPS MITM | `mitmproxy`, CA riêng; tool/browser được cấu hình đi qua listener của task. |
| Body lớn và nhị phân | Giữ đầy đủ byte body trong `traffic_bodies.content`, dedup bằng SHA-256. Không còn cắt bản lưu mới ở 50.000 ký tự. |
| Xem trước | Text nhỏ giữ trong JSON; text lớn có preview 8 KiB, binary có mô tả và con trỏ. Byte gốc luôn còn trong DB. |
| Headers | Giữ cả dictionary tương thích cũ và `header_pairs` để không mất header lặp như `Set-Cookie`. |
| Tìm traffic | Task hiện tại hoặc toàn bộ task cho operator; exact host/port, URL, header/body text, method, status/code class, response size, sort và phân trang. |
| Công cụ agent | `traffic_search`, `traffic_get`, `traffic_blob`; đọc từng phần tối đa 8.192 byte với offset, exact Base64 và preview text. |
| Giao diện | Traffic có phạm vi All tasks/từng task, bộ lọc, sort, trang từ server, inspector và tải body/HTTP. |
| Export | HAR theo task và exact host/port, chứa đủ body gốc; body binary dùng Base64. Export đọc bản lưu, không gửi request tới target. |
| Dọn traffic | Chọn host chính xác, có xác nhận trên UI. `example.test` không xóa `example.test.evil`; chỉ định port không xóa port khác. |
| Giữ bằng chứng | Finding snapshot pin các body liên quan. Xóa traffic gốc không làm mất byte đã gắn vào finding. |
| Scope | Kiểm tra policy hiện hành trước mỗi request/CONNECT; lỗi/timeout đọc policy sẽ từ chối. Response của request đã được chuyển đi vẫn được ghi nếu scope thay đổi khi đang chờ. |
| Upstream | Có `DREAM_PROXY_UPSTREAM` để nối tiếp qua một proxy HTTP(S) không có thông tin đăng nhập trong URL. Mặc định kết nối thẳng tới target. |

Search lập nội dung từ headers và tối đa **4 MiB text giải mã của mỗi body**, tương tự giới hạn lập chỉ mục của Weaver; toàn bộ byte vẫn được giữ dù nằm ngoài phần tìm kiếm. Tìm chuỗi dùng PostgreSQL `ILIKE` có escape literal `%`/`_`, không yêu cầu extension hoặc quyền superuser. Chưa có chỉ mục trigram tương đương FTS của Weaver; cần đo và bổ sung chỉ mục khi traffic lớn.

## Hợp đồng dữ liệu và khả năng tương thích

- Bảng `evidence` giữ nguyên ID và trường request/response. Migration thêm metadata host/port, độ dài byte và khóa tham chiếu body; không xóa dữ liệu cũ.
- `traffic_bodies` chứa bytea bất biến theo hash. Body trùng giữa request/response hoặc task dùng chung một bản vật lý, nhưng quyền đọc phải có evidence/snapshot thuộc task của agent.
- `finding_evidence_bodies` pin body bằng FK theo snapshot. GC chỉ bỏ body không còn evidence hoặc snapshot tham chiếu. Ghi capture và GC dùng advisory lock shared/exclusive để không đua với nhau.
- Bản lưu cũ chỉ có JSON vẫn xem, tìm và export được. Phần từng bị cắt trước đây không thể phục hồi từ nội dung đã mất; UI ghi rõ đây là legacy saved body.
- Proxy lưu body wire nhận từ mitmproxy, gồm byte gzip nếu response nén. HTTPX fallback lưu body đã được HTTPX giải mã và đánh dấu `body_representation=decoded`; HTTP download của fallback điều chỉnh header encoding/length theo nội dung được lưu.
- Không thêm SQLite hoặc thư mục blob cần backup riêng. Backup PostgreSQL chứa cả metadata, body và snapshot.
- Body được mitmproxy/HTTPX buffer trong bộ nhớ; đây chưa phải hệ capture streaming cho payload nhiều GiB.

## API và công cụ

Các endpoint yêu cầu bearer token và trả `Cache-Control: no-store`. Frontend giữ token ở server; download binary và HAR được chuyển tiếp bằng stream, không giải mã binary thành text hoặc nạp toàn bộ HAR vào một object JavaScript.

| Endpoint | Công dụng |
| --- | --- |
| `GET /api/traffic` | Metadata toàn hệ thống; cùng filter/pagination với endpoint task. |
| `GET /api/tasks/{task}/traffic` | Metadata giới hạn trong task, vẫn hỗ trợ cursor cũ. |
| `GET /api/tasks/{task}/traffic/{id}` | Request/response preview và capture metadata. |
| `GET /api/tasks/{task}/traffic/{id}/body?side=response&offset=0&length=8192` | Đọc chính xác một đoạn body. |
| Endpoint body với `download=true` | Tải byte body; thêm `raw=true` để kèm phần đầu HTTP dạng văn bản. |
| `GET /api/tasks/{task}/findings/{finding}/evidence/{binding}/body` | Đọc body từ proof snapshot kể cả khi traffic nguồn đã bị xóa. |
| `GET /api/traffic/hosts?task_id=...` | Host/port, số flow và tổng response bytes. |
| `GET /api/traffic/export?task_id=...&host=...` | HAR được tạo dưới một DB snapshot rồi đóng DB trước khi chuyển file cho client. |
| `DELETE /api/traffic/hosts?task_id=...` với `{"hosts":["example.test:8443"]}` | Xóa host/port chính xác; task_id bỏ trống áp dụng toàn bộ task. |

Các filter gồm `host`, `q`, `contains`, `body_contains`, `method`, `status=404|4xx`, `resp_min`, `resp_max`, `sort=id|time|status|size`, `order=asc|desc`, `page` từ 0 và `limit` tối đa 500. Export HAR áp dụng task/host, không mặc định áp các filter UI khác; tên nút trên UI chỉ rõ phạm vi này.

`traffic_blob` nhận `hash`, `offset`, `length` từ capture metadata. Hash không tự cấp quyền đọc dữ liệu task khác. Kết quả Base64 giữ đúng byte kể cả khi ranh giới trang cắt giữa ký tự UTF-8; trường text chỉ là preview.

## Những điểm chưa đồng nhất với Weaver

- Weaver lưu traffic riêng với SQLite/FTS và file blob; Dream giữ mọi dữ liệu trong PostgreSQL.
- Proxy Dream vẫn chạy theo task/process và flow proxy gắn ở cấp task, chưa có attribution chính xác tới Worker/intent. Đây không phải listener toàn cục để tự cấu hình mọi browser bên ngoài.
- Không bật tự động bỏ MITM rồi cho tunnel đi qua khi lỗi HTTPS như nhánh passthrough của Weaver. Dream tiếp tục từ chối khi không kiểm tra được scope.
- Không thêm SOCKS5 upstream, credential upstream, luồng hot/cold task archive và import archive của Weaver. HAR export không phải task archive import.
- Interception/Approvals vẫn kiểm lệnh gọi tool; không biến thành trình sửa từng request trực tiếp như Burp Intercept.
- Scope auto còn hiệu lực được coi là quyền bởi hợp đồng scope hiện có. Việc refresh policy không thay thế thay đổi riêng để xử lý quan hệ thu hồi scope auto đã nêu trong báo cáo rà soát.

## Kiểm chứng

- `test_traffic_capture.py`: **9/9 đạt** trên PostgreSQL dùng riêng và mitmproxy thật. Gồm HTTPS loopback với CA, gzip, binary, body lớn, header lặp, host/port, phân trang, dữ liệu legacy, đọc khác task bị từ chối, giữ proof khi dọn traffic, ghi/xóa đồng thời, download/HAR/auth và upstream proxy cục bộ.
- Bộ finding evidence hiện có: **15/15 đạt** sau thay đổi lưu body/snapshot.
- Frontend: **37/37 đạt**, trong đó có bài kiểm tra byte binary đi qua bridge, giữ filter/task khi xóa, export và chặn cross-origin.
- TypeScript và production Docker build của frontend: **đạt**.
- Trình duyệt: kiểm tra exact host/port + status class, đổi task, inspector/body paging, download binary 390.000 byte và HAR 6 entry trên dữ liệu tổng hợp. Xác nhận xóa host/port trong task #1 chỉ bỏ 6 flow được chọn, 6 flow ở port khác còn nguyên. Viewport 390 px không tràn trang; bảng cuộn ngang trong vùng riêng. Không có JavaScript error.
- Lượt hồi quy đầy đủ đã chạy **421 test trong 638,8 giây**: 416 đạt; 4 lỗi do container kiểm tra chưa mount launcher ở `/runfrontend.sh`; 1 lỗi vì assertion toolset Reporter chưa có `traffic_blob` mới. Đã cập nhật assertion cho reader mới, giữ các giới hạn quyền của Reporter, mount đúng launcher và chạy lại **15/15 Reporter + 4/4 launcher đều đạt**. Chín test capture ở source cuối cùng cũng đã chạy lại đạt. Không trình bày lượt 421 test ban đầu là một lượt xanh hoàn toàn.

Fixture deadline cũ được bổ sung giá trị `recent_target_refusals=None` rõ ràng; giữ nguyên assertion Worker được tái sử dụng và không sửa engine để che lỗi fixture.

## Bản xem thử và cập nhật bản chính

Bản xem thử ở `http://localhost:8390/traffic`, chạy bằng các container có label `dream.review=traffic-20261121`, dùng database `traffic_preview` và dữ liệu tổng hợp. Chưa restart container chính hoặc áp migration vào DB chính.

Khi cập nhật stack chính, dùng quy trình build/restart hiện có trong README/run.md sau khi bảo toàn DB. Schema startup sẽ bổ sung bảng/cột và catalog sẽ đăng ký `traffic_blob` cho các role tương ứng. Không cần di chuyển hoặc xóa evidence cũ. Native Windows launcher vẫn tắt browser/shell/proxy như trước; kiểm tra MITM trên Docker.

Source chính: `backend/dream/proxy.py`, `backend/dream/traffic.py`, `backend/dream/storage/evidence.py`, `backend/dream/storage/finding_evidence.py`, `backend/api/traffic.py`, `frontend/src/components/features/traffic-page.tsx` và hai API bridge.
