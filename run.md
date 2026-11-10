# Chạy Dream bằng Docker

## Khởi động

Cài Docker Desktop (Windows/macOS) hoặc Docker Engine + Compose v2 trở lên (Linux).
Mở terminal tại thư mục chứa `docker-compose.yml`, chạy:

```sh
docker compose up -d --wait
```

Đợi build lần đầu, rồi mở **http://localhost:8386**. Lệnh này chạy PostgreSQL, API,
frontend production và bước khởi tạo token nội bộ. Không cần cài Node.js/Python trên
máy, tạo database hay tự ghép token UI/API. Không kèm target lab.

Có thể dùng `runfrontend.bat` trên Windows hoặc `bash runfrontend.sh` trên Linux/macOS;
hai script chạy cùng stack và chờ healthcheck hoàn tất.

Khởi động hằng ngày không ép build lại. Khi cập nhật source, dùng
`runfrontend.bat --build` hoặc `bash runfrontend.sh --build`.
Launcher hỗ trợ `--status`, `--logs`, `--stop` và `--verify`.
Compose dùng project `dream`; database tiếp tục dùng volume `dream_pgdata`, artifact
giữ trong `dream-work/`, `out/` và `dream-proxy/` hiện có. Không tự tạo database mới
hoặc xóa dữ liệu khi khởi động/cập nhật. Healthcheck API kiểm tra PostgreSQL và các
dịch vụ Tasks, operations, registry, MainAgent. API có 45 giây để dọn process khi dừng.

Windows có Docker Desktop thì launcher dùng Docker trực tiếp. Nếu chỉ có Docker
Engine trong WSL, launcher chuyển sang distro WSL mặc định; distro đó cần có Bash,
Docker và Compose. Terminal sẽ theo dõi log để giữ WSL hoạt động: giữ cửa sổ này mở
khi đang dùng Dream. Chạy `--stop` trong terminal khác để dừng có chủ đích.
Restart policy của container không giữ được WSL/máy host khi host đã tắt hoặc ngủ.

Xem trạng thái:

```sh
docker compose ps
docker compose logs --tail=100 api web
```

Nếu cổng mặc định đang được dùng, đặt `DREAM_WEB_PORT` và `DREAM_API_HOST_PORT` trong
`.env` rồi chạy lại. Mặc định web là 8386, API là 8000, cả hai chỉ publish loopback.
PostgreSQL không publish cổng ra host.

## Cấu hình model một lần

Giao diện mở được khi chưa có key; chạy agent cần key riêng của người sử dụng.
Sao chép `.env.example` thành `.env` rồi điền model/provider:

```dotenv
DREAM_MODEL=anthropic:claude-sonnet-4-5
ANTHROPIC_API_KEY=<key của bạn>
```

Với endpoint tương thích OpenAI, dùng `DREAM_MODEL=openai:<model của provider>`,
`DREAM_LLM_BASE_URL` và `DREAM_LLM_API_KEY`. Bỏ trống các provider không dùng.
Chạy lại `docker compose up -d --wait` để cập nhật environment của container.
UI quản lý LLM profiles chưa được triển khai. Agent chưa được gán profile riêng dùng
cấu hình model toàn cục từ `.env`. Nếu đã gán profile qua registry API, profile đó
được ưu tiên và không tự bị ghi đè khi sửa `.env`; xem [Agent registry](docs/AGENT_REGISTRY.md).

Để `DREAM_API_TOKEN` trống: Docker tạo token ngẫu nhiên, lưu trong volume nội bộ và
chia sẻ cho API/web khi khởi động. Token không nằm trong bundle trình duyệt. Có thể
đặt token riêng trong `.env`; API và web sẽ cùng dùng giá trị đó.
Không commit `.env` chứa key.

## Sử dụng Tasks

Mặc định tương ứng Weaver: không có deadline toàn task hoặc giới hạn số bước;
Planner không có timeout riêng; mỗi intent Worker có 1200 giây rồi lưu kết quả cuối.
`DREAM_DEADLINE`, `DREAM_MAX_TURNS`, `DREAM_PLANNER_TIMEOUT` nhận `0` để không giới hạn.
Pause/Stop và timeout của từng công cụ vẫn hoạt động. Các giá trị này là giới hạn
thực thi Dream, không phải hạn mức tiền/token của API key.

API chạy ngoài Docker có thể khởi động bằng `python run_local.py` từ `backend/`.
Launcher này đọc `.env` của project, không ép ngân sách smoke test. Bản local Windows
giữ chế độ HTTP-only; Linux Docker cung cấp toolchain shell/proxy.

1. Mở **Tasks → New task**, nhập mục tiêu và mô tả phạm vi/giới hạn.
2. Chọn tạo draft hoặc **Create & start**.
3. Trong **Session**, xem Main Agent, Planner, Workers và System audit. Planner là
   một luồng, gồm lịch sử nhiều lượt chạy.
4. Xem Exploration paths, Broadcast board, Findings, Test assets và Asset coverage
   để đối chiếu hoạt động với dữ liệu/evidence đã lưu. Dùng Pause/Resume/Stop khi cần.

Dashboard/Tasks đọc API thật. Khi API không sẵn sàng, UI hiển thị trạng thái kết nối;
không tự thay bằng dữ liệu mẫu. Không có task/model call nào được tạo chỉ vì mở UI.

## Kiểm chứng Docker / Pause / Resume / recordings

Chạy sau khi Docker đã hoạt động:

```sh
docker compose --profile verify run --build --rm verify
```

Hoặc dùng `runfrontend.bat --verify` / `bash runfrontend.sh --verify`.
Lệnh này dùng model giả lập, không cần API key, không gọi provider và không truy cập
Juice Shop. Nó dùng PostgreSQL test riêng (dữ liệu trong RAM), schema riêng,
thư mục làm việc tạm, API HTTP riêng
và tự dọn dữ liệu test sau khi xong; không thêm Task mẫu vào Dashboard đang sử dụng.
Test giả lập không đánh giá năng lực pentest của model thật.

Mặc định giữ Worker hoạt động 330 giây để kiểm tra vượt mốc 5 phút, sau đó:
Pause → kiểm tra checkpoint/recordings → khởi động lại API test → kiểm tra còn Paused
→ Resume → Completed. Một lỗi model có chủ đích được ghi để kiểm chứng truy vết lỗi.
Token trong báo cáo là số giả lập để kiểm tra đường ghi/đọc, không phải chi phí thực.

Kết quả ở `out/verification/result.json`, chi tiết ở `lifecycle.json`, lịch sử ở
`task-history.jsonl`, `failure-history.jsonl` và log API/`verification.log`.
Mã thoát khác 0 nghĩa là có kiểm tra thất bại. Có thể đặt
`DREAM_SMOKE_ACTIVE_SECONDS=0` cho lượt kiểm tra nhanh; đây là độ dài test, không
thay đổi timeout Task thật. Khởi động lại dịch vụ không tự resume Task đã Pause.
Launcher `--verify` tự dừng/xóa container database test sau kiểm tra. Nếu gọi trực
tiếp bằng Compose, dọn riêng bằng `docker compose --profile verify stop verify-db`
và `docker compose --profile verify rm -f verify-db`; database thật không bị tác động.

## Browser cho Worker

Docker đóng gói Chromium + Playwright MCP/CLI và skill `playwright-cli` với đủ
9 tài liệu tham chiếu. Sau cập nhật, build lại bằng `runfrontend.bat --build` hoặc
`bash runfrontend.sh --build`. Worker nhận browser qua registry; mỗi intent có
cookie/storage và CLI session riêng. Đọc [cách hoạt động và giới hạn khôi phục](docs/BROWSER_RUNTIME.md).

Chạy `runfrontend.bat --verify-browser` hoặc `bash runfrontend.sh --verify-browser`
để kiểm tra Chromium thật trên fixture nội bộ, không dùng model API hay lab thật.
Kết quả ở `out/verification/browser-result.json`.

## Juice Shop / target chạy riêng

Dream Compose **không có service Juice Shop**, không quản lý container lab có sẵn.
Bạn tự chạy target theo cách của mình. Để Dream truy cập một container đang chạy,
gắn container đó vào network của Dream:

```sh
docker network connect dream_default juice-shop
```

`dream_default` là tên mặc định khi checkout nằm trong thư mục `dream`; xem tên
thực tế bằng `docker network ls` nếu bạn đổi project name. Thay `juice-shop` bằng
tên container bạn đang dùng, ví dụ `juice-lab`. Trong task, dùng
`http://juice-shop:3000` (hoặc `http://juice-lab:3000`) và ghi đúng hostname vào scope.
Container cần nằm trên cùng Docker Engine với Dream.

Với dịch vụ publish trên máy host, có thể dùng `http://host.docker.internal:3000`.
Compose đã thêm host-gateway cho Linux. Dịch vụ phải lắng nghe trên interface mà
Docker truy cập được; một dịch vụ chỉ bind loopback trên Linux có thể không tới được
qua địa chỉ gateway. Cùng network container thường là cách đơn giản hơn.
Không dùng `http://127.0.0.1:3000` trong task để trỏ về host: đó là loopback của
container API. Chỉ nhập target bạn sở hữu hoặc được phép kiểm thử.

## Dừng, cập nhật và dữ liệu

```sh
docker compose stop
docker compose up -d --build
```

`stop` và `down` thông thường giữ dữ liệu. Volume `pgdata` chứa task, history,
findings và registry; `runtime-config` chứa token nội bộ. `out/`, `dream-work/` và
`dream-proxy/` trên host chứa artifacts, work files và proxy CA. `down -v` xóa các
named volume, bao gồm database; không dùng cho việc dừng hàng ngày.

Sau khi cập nhật source, dùng `docker compose up -d --build`. Image đóng gói source
tại thời điểm build; không mount source phát triển vào container production.

## CLI tùy chọn

CLI không khởi động cùng web mặc định. Chạy khi cần:

```sh
docker compose run --rm dream python -m dream.main --help
docker compose run --rm dream python -m dream.main --logs <task_id>
```

CLI dùng chung database/artifacts với API; không chạy thêm một CLI task trùng task
đang được API quản lý. Nếu phát triển frontend ngoài Docker, vẫn dùng `npm ci` và
`npm run dev` trong `frontend/`; cổng 8386 phải đang trống.
