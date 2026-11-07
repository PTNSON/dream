# Dashboard UI — 2026-11-05

Dashboard là màn hình tổng quan toàn hệ thống tại `/`. Sidebar sáng đã được chốt vẫn
được dùng chung; `/sidebar-preview` giữ trang review độc lập. Không thêm account/login.
Các module ngoài Dashboard chưa được nối trang, nên nút của chúng chưa khả dụng trên
Dashboard; trang sidebar preview vẫn cho thử trạng thái chọn để review thiết kế.

## Nội dung và ý nghĩa số liệu

- Năm chỉ số theo bố cục tham khảo: active/total tasks, confirmed findings, asset nodes,
  traffic interactions và tổng token đã ghi nhận. Dashboard dùng chữ tối, các khối trắng
  có viền. Giữ icon Phosphor nhỏ, nét đậm ở nhãn KPI và tiêu đề khối theo phản hồi mới nhất; không thêm ảnh hoặc icon cho empty state.
- LLM token usage: input cache miss, output, cache read, cache hit rate; chọn 7/30/90/180/365
  ngày theo `Asia/Ho_Chi_Minh` (GMT+7), lọc model có trong metadata lịch sử.
- Mức độ nghiêm trọng chỉ tính finding `confirmed`; severity thiếu/không hợp lệ vào
  `unrated`, không tự nâng/hạ thành low. Finding dismissed không nằm trong tổng này.
- Tám task mới nhất: tìm kiếm/lọc trên chính tám dòng đó; status kết quả và
  execution_state vẫn phân biệt. `open` thiếu runner không được gắn nhãn Running.
- Năm finding confirmed mới nhất kèm tóm tắt; activity feed lấy 25 event gần nhất và lọc kind.
- Bảng Tasks có status, Engine dựa trên execution state, goal met/total, số intent running
  và thời điểm activity gần nhất. Goal progress không được diễn giải thành coverage.
- Hàng dưới gồm asset distribution, nhóm HTTP status và System status. Model/profile là
  cấu hình, không phải kiểm tra provider đang online. Traffic capture hiển thị trạng thái
  cấu hình; approval queue chưa có nên ghi không kết nối, không tạo số pending giả.
- Task, findings, tool calls và activity loại `conversation_only` khỏi tổng hợp.
  Asset inventory là kho dùng chung, không phải coverage. Không thay `_coverage`.
- Số liệu tổng quan là all-time; bộ chọn thời gian chỉ đổi cửa sổ token usage. Không có phần
  trăm tiến độ giả, delta so sánh giả hoặc phép cộng coverage giữa các task.

## Đường dữ liệu

`frontend /api/overview?days=7|30|90|180|365` → backend cùng contract.

Token được đọc từ metadata của `model_response` đã ghi. Ưu tiên LangChain usage_metadata;
fallback metadata OpenAI/Anthropic nếu có. Normalized/OpenAI input đã gồm cache thì không
cộng cache lần nữa; raw Anthropic input được cộng read/write cache theo format provider.
Mỗi nhóm generations chỉ tính candidate đầu, không cộng lặp alternatives. Call thiếu
usage metadata được đếm riêng và loại khỏi tổng token, không ước lượng từ độ dài nội dung.
Response thiếu tên model vào Unattributed; không suy ngược profile hiện tại cho lịch sử.
Chỉ chiếu usage/model metadata khi đọc, không xuất prompt hoặc nội dung model trong DTO.

Backend đọc một transaction PostgreSQL repeatable-read, read-only; response có schema
Pydantic, ID bigint dạng chuỗi và Cache-Control no-store. Endpoint dùng shared-token
guard như các management reads hiện có. Không gọi provider, không admit task và không
khởi động Engine khi xem Dashboard.

Next.js giữ token ở server. Ưu tiên `DREAM_API_TOKEN` trong môi trường frontend, nếu
thiếu thì đọc đúng giá trị đó từ `.env` ở thư mục project cha. Không sửa `.env`.
`DREAM_API_URL` là origin backend riêng của server; fallback `NEXT_PUBLIC_API_URL`,
rồi `http://127.0.0.1:8000`. Không đưa token vào NEXT_PUBLIC hoặc URL.

UI refresh thủ công hoặc mỗi 30 giây khi tab hiện. Có loading, empty, unavailable và
stale snapshot; mất API ban đầu hiển thị `—`, không biến thành số 0 hoặc tự dùng fixture.
Nếu một lần refresh thất bại, UI giữ snapshot thành công trước đó và báo dữ liệu cũ.

## Chạy local

Trong `frontend`, chạy `npm ci` rồi `npm run dev -- --turbopack`, mở
`http://127.0.0.1:8386/`. Đường dẫn project chứa `#` làm build Webpack trước đó gặp lỗi;
preview hiện dùng Turbopack. Không tuyên bố production build đã qua trong đợt Dashboard.

API cần chạy với `DREAM_API_TOKEN` đã cấu hình. Lượt này không bật API runtime/database
ứng dụng, không tự thay token, không gửi model/target request. Khi backend chưa bật,
Dashboard báo trạng thái mất kết nối và cho refresh.

## Kiểm chứng

- TypeScript `tsc --noEmit` đạt; app sinh OpenAPI có route overview và DTO cụ thể.
- `test_overview.py`: 9/9 đạt (5 PostgreSQL, 4 normalization) trên cluster riêng port 55443. Kiểm empty,
  loại conversation, confirmed/unrated, task state, bigint vượt JS safe integer,
  cửa sổ 7/30/90/180/365/GMT+7, token cache không cộng trùng, alternatives, unmetered,
  HTTP status, goal/in-flight, auth, validation và no-store. Cluster riêng đã dừng.
- Browser QA tại 1440px, 390px và empty tại 1024px: tìm kiếm ID, lọc Running/Completed,
  cửa sổ token 7 ngày/1 năm, model filter, activity kind, refresh, sidebar đóng/mở,
  ID nguyên vẹn, đủ các khối tham khảo, chữ tối và không tràn ngang document đều đạt.
  Biểu đồ đo lại container để nhãn giữ cỡ chữ đọc được trên mobile.
- Browser QA dùng snapshot từ schema test riêng, chỉ inject fetch trong phiên Chrome
  headless dành cho QA. Không lưu fixture vào frontend hoặc dùng làm fallback sản phẩm.
- BFF kiểm period sai trả 400, backend offline trả 503/no-store. Không chạy lại full
  backend suite hoặc benchmark pentest; không gọi đây là nghiệm thu dữ liệu ứng dụng thật.

Artifacts QA nằm ngoài source tại thư mục visualization của thread hiện tại.


## 2026-11-06 — Tinh chỉnh component theo Tremor

- Giữ nguyên bố cục Dashboard, sidebar, icon Phosphor, dữ liệu và cách tính token/goal.
- Tham khảo Tremor Raw Select/Toggle v1.0.0; tích hợp Radix Select 2.4.1 và Toggle Group 1.2.1 để xử lý portal, bàn phím, focus và lựa chọn đơn. CSS Modules thay cho utilities Tailwind 4; không nâng cấp Tailwind 3 của toàn project. Chỉ thêm component dùng trên Dashboard, không thêm Accordion khi bố cục không cần.
- Dropdown có indicator/check, giới hạn chiều cao và collision handling. Bộ lọc thời gian/activity có kích thước thống nhất và lựa chọn nền tối/chữ trắng rõ ràng; không dùng nền màu nhạt cho trạng thái chọn.
- Biểu đồ token dùng Recharts 3.10.1 (React 19 tương thích, react-is 19.0.0), thay phần SVG tự vẽ. Giữ nguyên nhóm ngày và phép tính; thêm tooltip theo cột gồm ngày/khoảng ngày, breakdown và total, hỗ trợ bàn phím. Không animate cột/fade dữ liệu.
- Chỉnh nút refresh, ô tìm kiếm, khoảng cách panel/card, header bảng, hover hàng và badge trạng thái. Menu portal được định kiểu sáng riêng, không kế thừa root dark của phần legacy. Nguồn/giấy phép tại frontend/THIRD_PARTY_NOTICES.md.
- TypeScript đạt. Playwright MCP kiểm model bằng chuột/bàn phím (All 12K, fixture-a 4,800, fixture-b 7,200), Escape trả focus, period 7/30, single selection luôn giữ một giá trị, event filter, Running filter, ID bigint/search, goal 1/2, refresh và chart tooltip bằng bàn phím.
- Kiểm responsive 1440/1024/768/390: document không tràn ngang sau layout ổn định, dropdown nằm trong viewport. Bảng chỉ cuộn ngang bên trong. Kiểm empty 1024 và offline thật đều đạt; browser console cuối không có lỗi/warning mới ngoài phản hồi 503 dự kiến khi backend off.
- Snapshot kiểm thử chỉ được route trong phiên Playwright và đã gỡ sau kiểm tra. Không thêm mock fallback vào sản phẩm, không sửa API/DB/engine, không chạy provider/target. Backend vẫn tắt; không chạy lại backend suite hoặc production build cho thay đổi giao diện này.
- npm audit vẫn báo Next.js/PostCSS từ dependency có sẵn; các gói UI thêm trong lượt này không nằm trong báo cáo. Không tự nâng cấp dependency nền ngoài phạm vi.


### Điều chỉnh hàng KPI sau review

Năm ô KPI dùng Card/CardHeader/CardContent có sẵn, theo cấu trúc stat cards được đối chiếu từ Weaver. Chỉ hàng này được thu gọn (~93–97px trên desktop), bỏ shadow và khoảng trống dư; nhãn trung tính, màu ở số phụ. Khi không có snapshot, không hiển thị severity giả hoặc —/—. Responsive riêng 5/3/2 cột, căn cùng cao độ số trên mobile. TypeScript và Playwright populated/empty/offline, bốn kích thước màn hình đạt. Không đổi logic/data hoặc các panel đã chốt.
