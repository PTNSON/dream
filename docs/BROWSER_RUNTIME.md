# Playwright browser cho Worker

Docker đóng gói Node 22, Chromium, Playwright MCP, CLI và test runner. Chạy
`docker compose up -d --build --wait` sau khi cập nhật source. Không cần cài browser
trên máy host và Worker không cần tải npm package trong lúc chạy Task.

`DREAM_BROWSER=1` là mặc định của Compose. Khi nâng cấp database lần đầu, registry
thêm MCP `browser` và skill `playwright-cli` cho Worker. Những lần startup sau giữ
nguyên cấu hình, trạng thái bật/tắt và các binding đã được người dùng chỉnh sửa.
Planner không được tự động cấp browser. `DREAM_BROWSER=0` tắt runtime tích hợp.
Task đang chạy cần Pause rồi Resume để nhận bộ công cụ mới.

## Hai cách điều khiển

* MCP cung cấp công cụ `mcp__browser__browser_*`: snapshot, click, fill, navigate,
  evaluate, tabs, network, screenshot và chạy đoạn Playwright. Schema/description
  do server chính thức cung cấp. Phiên bản ghim hiện dùng tên
  `browser_run_code_unsafe` cho thực thi JavaScript phía server.
* CLI dùng `run_command`: `playwright-cli open <target>`, `snapshot`, `click`,
  `eval`, `run-code`, tracing, video và quản lý storage/session. Đây là CLI chính
  thức, có wrapper nhỏ để quản lý vòng đời và tách phiên cho Dream.

Worker chọn công cụ dựa trên intent, tool description và hướng dẫn skill. Không cần
người dùng viết syntax CLI trong Task. Nên dùng một giao diện cho một luồng đăng nhập:
MCP và CLI có browser state, tab và element ref riêng. Muốn đổi giao diện phải
chuyển storage state rõ ràng. Element ref cần lấy lại bằng snapshot sau navigation.

Skill có `SKILL.md` và đủ 9 reference: element attributes, Playwright tests, request
mocking, running code, session management, storage state, test generation, tracing
và video recording. Worker đọc bằng
`skill(name="playwright-cli", reference="references/storage-state.md")`.
Chỉ skill được gán mới có thể đọc; reference không được thoát ra ngoài thư mục skill.

Chỉ headless Chromium được đóng gói. Firefox/WebKit, browser desktop attachment,
annotation window và debug tương tác cần môi trường cấu hình riêng. Với test runner
đã cài, dùng `playwright test` và `require('@playwright/test')`; không tải npm package
mới trong Worker. Test tự viết phải sử dụng cấu hình proxy của Task và scope được cấp.
Mock request chỉ dùng để khảo sát UI; phản hồi giả không chứng minh lỗ hổng thật.

## Tách phiên, Pause và artifact

Mỗi intent có working directory riêng với `.playwright/cli.config.json` và
`browser/`. MCP tạo context riêng; CLI có HOME, cache/registry và các session riêng.
Hai Worker cùng gọi `-s=auth` vẫn không dùng chung cookie. `kill-all` được ánh xạ
sang đóng các session của intent hiện tại, tránh hành vi upstream quét mọi daemon.
Không có browser/profile dùng chung cho toàn Task.

Khi Worker đóng sạch (kể cả Pause), Dream lưu cookie, localStorage và IndexedDB,
đóng browser rồi khôi phục state khi Worker tiếp tục cùng intent. Worker cần mở lại
URL và lấy snapshot mới. Live DOM/tab, sessionStorage, request đang chờ và file
đang upload không phải checkpoint bền vững. Hard kill chỉ có thể dùng state đã lưu
gần nhất. Lease theo run/PID giúp dọn CLI daemon tách process group khi run biến mất.

State ở `browser/mcp-state.json` và `browser/cli-state/`. Screenshot/tracing/output
của MCP ở `browser/artifacts/`; CLI có thêm output/session file trong working dir.
State có thể chứa credential của target: giữ cùng dữ liệu runtime, không commit.
Ảnh MCP được ghi thành artifact và trả đường dẫn, không nhét base64 vào text prompt.
Agent history vẫn ghi tool call/result qua cơ chế recordings hiện có.

Browser tích hợp đi qua recording proxy của Task (`DREAM_PROXY=1`). Navigation được
kiểm tra scope; proxy kiểm tra request/subrequest và lưu traffic. Nếu proxy chưa
khởi động, browser báo lỗi thay vì tự đi trực tiếp. Generic shell, JavaScript phía
server và MCP tùy chỉnh vẫn là công cụ tin cậy, không phải sandbox hay network
firewall. Scope trong Task phải dùng địa chỉ mà container truy cập được.

## Phiên bản và kiểm tra

`backend/browser/package-lock.json` ghim toàn bộ dependency:

| Package | Version |
| --- | --- |
| `@playwright/mcp` | `0.0.85` |
| `@playwright/cli` | `0.1.24` |
| `@playwright/test` | `1.66.0-alpha-1794252756000` |

CLI/MCP upstream hiện phụ thuộc bản Playwright alpha; lockfile giữ các bản tương
thích đã kiểm tra, không tự cập nhật lúc chạy Task. Chromium revision 1254 được tải
khi build image. Khi nâng phiên bản cần chạy lại browser verification vì CLI wrapper
có dùng module nội bộ của phiên bản đã ghim.

```sh
bash runfrontend.sh --verify-browser
```

Kiểm tra dùng Chromium thật, SPA fixture chạy nội bộ, proxy thật và PostgreSQL test
riêng; model giả lập, không dùng API key hay target đang pentest. Bao gồm tách cookie,
SPA, state restore, CLI named sessions, cleanup, scope/traffic và Worker tool binding.
Kết quả ở `out/verification/browser-result.json` và `browser-verification.log`.
Không xóa hay dùng lại database Task thật.

Skill/reference được chuyển từ `scopeweaver/skills/playwright-cli` theo yêu cầu,
giữ bản LICENSE AGPL-3.0 của nguồn trong thư mục skill và bổ sung hướng dẫn Dream.
Các package Microsoft Playwright giữ giấy phép Apache-2.0 của upstream.
