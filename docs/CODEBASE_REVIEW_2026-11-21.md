# Rà soát Dream và đối chiếu ScopeWeaver

Ngày rà soát: **21/11/2026**, Asia/Saigon.

Dream đã có một nền điều phối agent tương đối đầy đủ: hai graph, Planner/Worker, quản lý task, Pause/Resume/Stop, recovery, evidence, Reporter/Retester, registry, MCP và giao diện quản trị. Không nên xây lại các phần này theo kết luận trong báo cáo đầu tháng 11. Những việc đáng ưu tiên hiện tại là xử lý scope tự sinh không thu hồi được, sửa cách xác định root domain, làm bộ kiểm thử chạy đầy đủ và giảm việc đọc toàn bộ asset graph.

**Lượt này chỉ rà soát và đánh dấu. Không sửa mã chạy, không xóa thư mục, không chạy task lên target hoặc gọi model trả phí.** Danh sách đánh dấu nằm trong [TEST_CLEANUP_2026-11-21.csv](TEST_CLEANUP_2026-11-21.csv).

## Phạm vi và mức kiểm chứng

- Dream: `C:/Users/MKhang/Desktop/dream#2/dream`, HEAD `5b90ed413fd8c0e212ee82e2d2017be20d6f63bb`, cộng **38 file đã sửa và 8 file mới chưa được Git theo dõi** tại thời điểm bắt đầu. Các file mới có API asset, company service, test roadmap và component UI; cần đưa chúng vào cùng thay đổi khi bàn giao.
- Weaver: `C:/Users/MKhang/Desktop/weaver/scopeweaver`, HEAD `d999b19c0221680ffb32d84592510d820babafd4`; có thư mục tài liệu `docs/learning/` chưa được Git theo dõi.
- Đối chiếu trực tiếp source ở các trục execution, graph/scope, model runtime, evidence/report, recovery, API/frontend và kiểm thử. Inventory có 92 module trong `backend/dream`, 15 module API và 117 file TS/TSX/CSS trong frontend; đây là phạm vi inventory, không có nghĩa mọi dòng đã được kiểm chứng hành vi.
- Đã đọc roadmap cập nhật 14/11 ở thư mục cha. Các báo cáo `WEAVER_AGENT_PARITY.md` và `WEAVER_IMPLEMENTATION_REVIEW_2026-11-03.md` là lịch sử, không đại diện đầy đủ cho working tree hôm nay.
- “Có triển khai” dưới đây dựa trên source; “đã chạy đạt” chỉ dùng cho các kiểm tra thực sự chạy trong lượt này. Không lấy số test làm phần trăm tương đương Weaver hoặc thước đo chất lượng kết quả của LLM.

## Kết quả kiểm tra thực tế

| Kiểm tra | Kết quả | Ý nghĩa |
| --- | --- | --- |
| Backend: `.venv/Scripts/python.exe -B -m unittest discover -s tests` | **413 test được phát hiện: 129 đạt, 1 lỗi, 283 bỏ qua** | Bộ backend hiện chưa xanh. Không có `DREAM_TEST_PG_DSN`; nhiều bài PostgreSQL và môi trường tùy chọn chưa chạy. |
| Chạy riêng test lỗi về kill trong settlement | Lỗi được tái hiện | Kết quả thực tế `stopped, exhausted`, kỳ vọng `stopped, done`. |
| Chạy lại test đó với fixture đặt rõ `recent_target_refusals = AsyncMock(return_value=None)` trong bộ nhớ | **Đạt** | Khoanh được lỗi fixture khi bổ sung bộ ngắt lỗi kết nối; không kết luận Worker thực tế bị hỏng. Không chỉnh file test. |
| Frontend: `npx --yes --package tsx@4.23.15 tsx --test tests/*.test.ts` | **36/36 đạt** | Bao gồm proxy, bigint ID, lifecycle, projection/pagination/layout graph và coverage. |
| TypeScript: `tsc --noEmit --incremental false` | **Đạt** | Không phát hiện lỗi kiểu ở trạng thái hiện tại. |
| `npm run build` tại đường dẫn gốc có `dream#2` | **Lỗi** | Webpack/Next trace đường dẫn thành `dream\x00#2/.../_app.js`, gây lỗi null byte. |
| Cùng frontend và dependency hiện có, bản sao tạm ở đường dẫn không có `#` | **Build hoàn chỉnh đạt** | Qua compile, kiểm tra kiểu, tạo trang và build traces. Khoanh được vấn đề môi trường/đường dẫn Windows. |

Môi trường kiểm tra là Windows, Python 3.11 và Node 24.14.0. Docker CLI không có trong phiên này; không có PostgreSQL test đang lắng nghe ở các cổng kiểm tra. Chưa chạy lại Docker lifecycle/browser suite, benchmark agent dài hoặc suite Weaver. Không suy kết quả build Windows thành xác nhận Docker production.

Bản sao build tạm được giữ tại `C:/Users/MKhang/AppData/Local/Temp/dream-review-build-20261121-390sumwo/frontend`. Thao tác dọn bản sao này bị chính sách tự động chặn mà không cung cấp lý do cụ thể; không có thao tác xóa nào được áp dụng vào thư mục dự án.

Chạy trực tiếp test TypeScript bằng `node --test` không resolve được import TS/Next trong cấu hình hiện tại; runner `tsx` được tài liệu frontend chỉ định đã chạy thành công. Nên chuẩn hóa runner vào package script thay vì bắt người dùng tự đoán lệnh.

## Những phần đã ổn và nên giữ

| Phần | Dream hiện tại | Đối chiếu Weaver và đánh giá |
| --- | --- | --- |
| Hai graph và ranh giới dữ liệu | Asset graph toàn cục, exploration theo task; key do code tính, unique `(type,key)` và anchor nối hai graph | Cùng mô hình cốt lõi. Giữ mô hình này; không làm lại bảng assets chỉ vì giao diện từng task trước đây trông như dữ liệu riêng. [D01] [D02] |
| Chia việc cho Worker | `claim_next` có transaction, kiểm trạng thái task/control và `FOR UPDATE SKIP LOCKED` | Cơ chế chống nhận trùng hợp lý và tương ứng ý tưởng claim của Weaver. [D03] [W01] |
| Planner và tín hiệu recon | Có `list_untested_assets`, `untested_total`, `services_without_endpoints` được tính từ dữ liệu thật | Đã xử lý nhiều khoảng trống của báo cáo cũ. Không cần viết lại recon skill hay thêm crawler mặc định chỉ để giống Weaver. [D04] [D05] |
| Coverage | Tập mục tiêu gồm asset khớp scope/company hoặc anchor của task và task nguồn trực tiếp; chỉ Fact của task hiện tại đánh dấu tested | Tiến bộ so với cách cũ chỉ đếm asset tự anchor và tính cả Finding. **Có khác biệt chủ đích:** Weaver tính Fact từ cả context task nguồn; Dream giữ tested cục bộ. Dream trả pct 0–100, không đối chiếu trực tiếp với tỷ lệ 0–1 của Weaver. [D04] [D05] [W02] |
| Quản lý task | Có task queue bền vững, giới hạn admission, process riêng, điều khiển Pause/Resume/Stop bằng DB | Không còn tình trạng chỉ có CLI/dashboard đọc. Các suite regression về task và process phải được giữ. [D06] [D07] |
| Recovery và ngân sách | Có owner fencing, checkpoint theo intent, deadline và settlement, dừng khi mọi goal đã được chứng minh | Đây là nền tốt để tiếp tục phát triển; còn cần chạy đầy đủ kiểm thử DB sau mỗi thay đổi lifecycle. [D08] [D09] |
| Evidence và báo cáo | Binding snapshot, evidence version/report freshness, Retester staged verdict và finalization | Đã có hợp đồng dữ liệu rõ hơn việc chỉ lưu văn bản finding. Giữ các test evidence/retest/recovery, không dọn như dữ liệu thử. [D10] [D11] [D12] |
| Cấu hình agent | Registry, prompt version, model profile theo agent, lựa chọn tool/skill/MCP và hội thoại | Không còn đúng khi nói Dream chỉ có một cấu hình agent tĩnh. Tuy vậy profile chưa đồng nghĩa có router/failover toàn hệ thống. [D13] [D14] |
| Frontend và API bridge | Allowlist route/query, token nội bộ phía server, xử lý bigint và chặn ghi cross-origin | Có bằng chứng thực thi 36 test frontend đạt và build ở đường dẫn sạch đạt. Đây là phần nên giữ, sau đó mở rộng test hành trình thực. [D15] |
| Browser runtime | Docker đóng gói browser/MCP/CLI và có bộ kiểm thử riêng | Đã có source triển khai. `run_local.py` trên Windows chủ động tắt browser, shell và proxy; chạy native không đại diện đủ khả năng Docker. [D16] |

Coverage vẫn là tỷ lệ asset có Fact liên quan, không chứng minh đã kiểm tra đầy đủ mọi kỹ thuật hoặc mọi yêu cầu bảo mật. Không dùng “coverage 100%” để thay thế bằng chứng goal.

So sánh file `api-recon` sau khi chuẩn hóa xuống dòng: **8 file giống nhau**, hai file tài liệu khác nhau. Riêng `SKILL.md` khác một liên kết bản dịch tiếng Hàn. Vì vậy giữ cơ chế recon hiện tại là hợp lý, nhưng không nên tiếp tục ghi “mọi file giống từng byte”.

## Những điểm cần cải thiện

### F01 — P1 — Scope tự sinh còn quyền truy cập sau khi bỏ scope gốc

**Bằng chứng chắc chắn từ source; chưa tái hiện end-to-end trên PostgreSQL trong lượt này.** `_add_auto_scope` lưu scope mới với `source='auto'` sau khi phát hiện asset hợp lệ. `_scope_policy_for_ids` dùng cả các dòng auto để cho phép request. Nhưng `remove_task_scope` chỉ xóa dòng manual được chọn và các bản legacy tương ứng; không thu hồi các dòng auto sinh từ quyền đó. UI cũng vô hiệu hóa nút xóa với dòng không phải manual. [D17] [D18]

Ví dụ: thêm `root_domain=example.test`, phát hiện `https://api.example.test`, rồi bỏ scope root domain. Dòng auto `subdomain=api.example.test` vẫn tham gia policy. Kiểm tra trực tiếp `ScopePolicy` với dòng auto còn lại trả `True` cho `https://api.example.test/private`. Nhánh bỏ company/company scope cũng cần được kiểm tra với cùng tình huống.

**Hệ quả:** người vận hành không thể thu hồi hoàn toàn quyền đã dẫn đến scope auto qua UI hiện tại. Đây là vấn đề về quyền truy cập, không chỉ sai số coverage. Weaver có API xóa từng scope row bất kể source; điều đó không tự chứng minh Weaver đã xử lý toàn bộ quan hệ thu hồi, nên không nên sao chép máy móc. [W03]

**Hướng xử lý:** tách scope dùng để khám phá/hiển thị khỏi quyền cho phép gửi request, hoặc lưu quan hệ scope auto → quyền gốc và chỉ cho phép khi còn ít nhất một quyền gốc hợp lệ. Đồng bộ hiệu lực với proxy đang chạy nếu proxy giữ policy riêng.

**Điều kiện đạt:** sau khi bỏ quyền gốc cuối cùng, HTTP tool và proxy từ chối request tiếp theo đến host đã từng được phát hiện; xóa một quyền không làm mất quyền độc lập còn hợp lệ. Kiểm tra domain, company, URL/port và scope được gắn qua asset.

### F02 — P2 — Xác định root domain sai với hậu tố nhiều cấp

`_registrable` lấy hai nhãn cuối. Kết quả chạy thực tế: `api.example.co.uk → co.uk`, `api.example.com.vn → com.vn`. Parent builder dùng kết quả đó làm root asset, có thể gộp cây của những domain không liên quan và làm sai ngữ cảnh/hiển thị. Không suy từ lỗi parent này rằng HTTP scope tự động mở toàn bộ các domain đó. [D19]

Weaver dùng `publicsuffix.EffectiveTLDPlusOne`. Dream nên dùng cách xác định registrable domain tương đương và có chính sách rõ cho host nội bộ/IP. **Điều kiện đạt:** hai ví dụ trên trả `example.co.uk` và `example.com.vn`, không phá key/edge hiện có, và có kế hoạch sửa dữ liệu parent cũ. [W04]

### F03 — P2 — Fixture deadline chưa cập nhật, khiến suite backend đỏ

`fake_store()` tạo `Mock(spec=Store)` nhưng chưa đặt giá trị trả về cho async method mới `recent_target_refusals`. Mock trả đối tượng truthy, bị hiểu là có nhiều lỗi target và làm engine tự dừng. Chạy riêng test lỗi và chạy lại với giá trị `None` rõ ràng đã phân biệt được nguyên nhân. [D20] [D21]

**Hướng xử lý:** cập nhật fixture mặc định, giữ nguyên assertion kiểm Worker được tái sử dụng, bổ sung bài riêng cho tín hiệu refusal thật. Không xóa test hoặc đổi kỳ vọng thành exhausted chỉ để làm suite xanh. **Điều kiện đạt:** bài lỗi đạt trên fixture không có refusal, bài refusal thật vẫn tạo pause và toàn suite mặc định không có failure.

### F04 — P2 — Phân trang API chưa giới hạn lượng asset đọc từ DB

`_target_assets` đọc toàn bộ bảng assets rồi lọc scope/company trong Python. `list_assets` và `list_untested_assets` chỉ cắt trang sau khi đã đọc hết. `GraphReader.assets` gọi `_target_assets`, sau đó tính coverage qua `_coverage` và lại gọi `_target_assets` thêm lần nữa trong cùng request. `CompanyService._rebuild` cũng duyệt asset và update từng dòng. [D04] [D05] [D22] [D23]

**Hệ quả suy ra từ thuật toán:** chi phí mỗi lần mở trang phụ thuộc cả asset không liên quan; việc polling nhiều panel có thể khuếch đại tải. Đây là rủi ro mở rộng quy mô, chưa có số latency production được đo. Weaver đã đẩy scope/target/context selection vào SQL CTE. [W02]

**Hướng xử lý:** tái sử dụng tập target trong một snapshot trước; sau đó chuyển predicate có cùng semantics xuống SQL và phân trang trước khi trả payload. Chuyển rebuild company sang cập nhật theo tập hoặc chỉ tập bị ảnh hưởng. **Điều kiện đạt:** fixture 10.000/100.000 asset có query plan và số dòng đọc được ghi nhận; tăng asset ngoài scope không làm payload được tải vào Python tăng tuyến tính theo toàn bảng.

### F05 — P2 — Có test nhưng chưa có quy trình kiểm tra tự động đầy đủ

Không có workflow CI được theo dõi trong Dream. `frontend/package.json` chỉ có dev/build/start; runner test phải lấy qua `npx`. Bộ DB có thể bị bỏ qua hàng loạt khi thiếu DSN và vẫn dễ tạo cảm giác “đã chạy test”. Weaver có workflow PostgreSQL riêng, frontend tests, build và E2E. [D24] [D25] [W05]

**Hướng xử lý:** thêm script test/typecheck; CI khởi tạo PostgreSQL dùng riêng, chạy đủ bài DB và báo số skip theo từng nhóm; thêm một hành trình UI create → start → pause → resume → report bằng model kịch bản. **Điều kiện đạt:** CI không bỏ qua các bài DB chỉ vì thiếu DSN, có kết quả backend/frontend/build tách riêng và không dùng DB ứng dụng.

### F06 — P2 — Model profile chưa có failover và giới hạn request dùng chung

Dream đã có cache model theo profile và retry của provider. Bộ ngắt mới có thể pause task sau nhiều lỗi; đây là tiến bộ nhưng không thay thế cơ chế chuyển profile. Chưa thấy lớp giới hạn mọi model call dùng chung cho Worker, Planner, Reporter, chat và compaction. Semaphore hiện tại chỉ giới hạn Reporter trong từng engine; giới hạn task/worker không giới hạn mọi request LLM. [D13] [D14] [D26]

Weaver có pool chain, trạng thái sức khỏe, phân biệt quota exhaustion và concurrency provider. **Hướng xử lý:** ưu tiên bộ giới hạn request dùng chung theo provider/profile, lỗi có cấu trúc và chính sách retry/cooldown; failover là bước sau nếu cần. Không coi mọi HTTP 429 là hết quota. **Điều kiện đạt:** scripted provider xác nhận tổng request đang chạy không vượt cấu hình kể cả khi chat/Reporter hoạt động cùng Worker, và cancel giải phóng slot. [W06] [W07]

### F07 — P2 — Build native phụ thuộc đường dẫn không chứa ký tự `#`

Build tại checkout gốc lỗi null byte trong đường dẫn do Next/Webpack tracing. Build bằng bản sao cùng source và node_modules ở thư mục tạm không có `#` đã đạt hoàn chỉnh. Vấn đề nằm ở đường build native đang dùng; không phải lỗi TypeScript của component.

**Hướng xử lý trước mắt:** đặt checkout/build native ở đường dẫn như `dream-2`, hoặc dùng luồng Docker với đường dẫn nội bộ `/app`. Đây là đề xuất; chưa đổi tên hay di chuyển checkout. Nếu cần hỗ trợ mọi đường dẫn Windows, xác minh bản dependency sửa được lỗi rồi cập nhật kèm regression phù hợp. **Điều kiện đạt:** clean build tại đường dẫn hỗ trợ được ghi rõ, launcher báo nguyên nhân dễ hiểu khi gặp đường dẫn không hỗ trợ.

### F08 — P2 — Dependency Python chưa được khóa để tái tạo môi trường

Phần lớn `requirements.txt` dùng cận dưới `>=`, không có lock được theo dõi. Lượt test đã phát cảnh báo `create_react_agent` bị deprecate, trong khi nhiều agent vẫn import từ `langgraph.prebuilt`. Cài lại có thể chọn tổ hợp khác với môi trường vừa kiểm chứng. Đây là rủi ro về khả năng tái tạo, không phải kết luận dependency hiện có chứa lỗ hổng. [D27]

**Hướng xử lý:** khóa phiên bản đã kiểm thử, ghi Python/Node mục tiêu và lập thay đổi riêng để chuyển API agent khi cần. **Điều kiện đạt:** tạo môi trường mới từ lock cho cùng kết quả suite; nâng dependency phải qua kiểm tra checkpoint/recovery/tool-call contracts.

### F09 — P3 — Tài liệu hướng dẫn agent và acceptance đang lệch hiện trạng

`CLAUDE.md` vẫn nói không có test suite, hướng dẫn Compose dùng service `dream/juice`, và mô tả `.with_fallbacks()`/`DREAM_MODEL_FALLBACKS` không đúng source. README vẫn nói chỉnh skill package trên UI chưa bền vững trong khi đã có module package/API triển khai; cần rà lại toàn bộ mô tả theo source trước khi đánh dấu hoàn tất. [D28] [D29]

Roadmap 14/11 vẫn để mở benchmark dài, migration lên DB chính và mục 4.4 tùy chọn. Không chuyển các mục đó sang “đã nghiệm thu” từ việc đọc code hoặc từ run ngắn trước đây. **Điều kiện đạt:** hướng dẫn một người mới chạy đúng service và đúng test; báo cáo cũ có chỉ dẫn tới bản hiện tại; benchmark/migration có kết quả mới riêng. [D30]

## Những khác biệt sản phẩm có thể lên kế hoạch sau

- **Xác thực người dùng:** backend router mới có bearer token, nhưng frontend proxy tự đính token nội bộ và chưa có đăng nhập người dùng tương ứng Weaver. Hai endpoint legacy `/api/tasks`, `/api/dashboard` không gắn dependency `authenticated`. Compose mặc định chỉ bind loopback, nên không xếp đây là sự cố triển khai mặc định; cần xử lý trước khi mở cho nhiều người/mạng khác. CORS và kiểm Origin không thay thế đăng nhập. [D15] [D31] [W08]
- **Thông báo:** Dream hiện có kênh in-app; Weaver có nhiều transport và chính sách render/filter. Chỉ bổ sung kênh ngoài khi có nhu cầu vận hành, không gọi phần in-app là notification parity đầy đủ. [D32] [W09]
- **Loại asset và truy vấn:** Dream giới hạn năm loại asset; Weaver hỗ trợ mô hình/query rộng hơn. Chưa cần port mọi loại nếu mục tiêu vẫn là kiểm thử web. Ưu tiên tính đúng của scope, parent và truy vấn trước. [D01] [W02]
- **Tải frontend và bảo trì:** `task-panels.tsx` hiện 1.073 dòng; có nhiều panel polling riêng. Nên tách theo chức năng và chia sẻ snapshot/event invalidation khi thực sự sửa phần này. Backend đã có durable SSE nhưng task bridge hiện chưa expose stream; tích hợp có thể giảm polling, song không cần thay đồng loạt các màn hình đang hoạt động. [D18] [D33] [D34]

## Đánh dấu thư mục test và dữ liệu có thể dọn

Kích thước là logical MiB tại lượt rà soát, có thể đổi sau khi chạy/build. Các mục lồng nhau không được cộng hai lần. `git_tracked=0` chỉ có nghĩa chưa được theo dõi, **không** có nghĩa dữ liệu không quan trọng.

| Đánh dấu | Thư mục | Quyết định |
| --- | --- | --- |
| **GIỮ** | `backend/tests/` | 39 file `test_*.py`, cùng harness/fixture; 47 file đã được theo dõi chiếm khoảng 0,511 MiB, chưa tính test mới chưa được theo dõi. Không phải rác runtime. |
| **GIỮ** | `backend/tests/fixtures/` | 7 chương trình fixture, khoảng 0,020 MiB. Nhiều test process, MCP và recovery gọi trực tiếp. Lab local còn có tài liệu smoke tham chiếu. |
| **GIỮ** | `frontend/tests/` | 6 file, khoảng 0,028 MiB; 36 kiểm thử vừa đạt. Đã bị loại khỏi Docker context production. |
| **CÓ THỂ TẠO LẠI** | `backend/**/__pycache__/` thuộc mã ứng dụng/tests | Khoảng 2,207 MiB; chỉ bytecode. Manifest không đề xuất dọn cache trong `.venv` một cách rời rạc. |
| **CÓ THỂ TẠO LẠI** | `frontend/.next/` | Khoảng 156,261 MiB sau build native thất bại. Dọn khi không có dev server/build đang dùng; build lại từ đường dẫn được hỗ trợ. |
| **CÓ THỂ BỎ KHI RỖNG** | `backend/dream-work/` | Hiện rỗng; runtime tạo lại khi cần. Khác thư mục `dream-work/` ở root. |
| **LƯU BẰNG CHỨNG RỒI BỎ** | `out/verification/` | 16 file, 0,55 MiB; log/JSONL/ảnh. Giữ kết quả mới nhất và ảnh được tài liệu dẫn trước khi dọn. |
| **LƯU BẰNG CHỨNG RỒI BỎ** | `../.playwright-mcp/` | 23 file, 2,43 MiB; tài liệu graph còn dẫn `exploration-preview-v9.png`. Cần chuyển ảnh được dẫn hoặc cập nhật liên kết trước. |
| **LƯU BẰNG CHỨNG RỒI BỎ** | `frontend/.taste-skill/` | 43 file, 0,88 MiB; có screenshot và plan/build/gate metadata. Không phải thư viện chạy; tài liệu System UI có tham chiếu. |
| **CHỈ DỌN SAU KHI KIỂM TRA TASK** | `dream-work/` | 6.314 file, 286,08 MiB. Gồm công việc agent, output, source target; có thể còn được evidence/artifact/checkpoint tham chiếu. Chưa đủ cơ sở xóa toàn bộ. |
| **TEST CỦA TARGET, CÓ ĐIỀU KIỆN** | `dream-work/exp12/i772/i772/src/test/` | 161 file, 1,17 MiB; thuộc source target tải về, không thuộc suite Dream. Có thể bỏ cùng bản sao target khi hết nhu cầu tái hiện; không động vào bản đang dùng. |
| **MÔI TRƯỜNG, KHÔNG PHẢI TEST** | `frontend/node_modules/` | 524,00 MiB; có thể cài lại từ lock nhưng sẽ cần cài trước lần chạy kế tiếp. Không phải ưu tiên làm sạch source. |
| **GIỮ MÔI TRƯỜNG HIỆN TẠI** | `backend/.venv/` | 2.212,45 MiB; không phải dữ liệu test. Chỉ thay khi đã có môi trường/lock tái tạo được. |
| **GIỮ DỮ LIỆU RUNTIME** | `backend/.runtime/` | 937,37 MiB, có `postgres/data`. Không xóa cả thư mục; chỉ phân loại log lẻ sau khi bảo toàn DB/config. |
| **GIỮ KHÓA VÀ CẤU HÌNH** | `dream-proxy/` | 54 file, 0,08 MiB; có CA/config, không coi là cache test để xóa. |

Ngoài kho Dream, manifest cũng đánh dấu `weaver/.playwright-mcp/` (0,48 MiB) và `weaver/.dream-roadmap-benchmark/` (5,60 MiB) là dữ liệu thử nghiệm **cần lưu bằng chứng/kiểm tra tham chiếu trước**. Không đề xuất xóa các package Go có `*_test.go`, thư mục `e2e/` hoặc suite của Weaver: chúng là source kiểm thử của dự án tham chiếu.

Ưu tiên dọn cache/build output trước. Xóa hai thư mục test nguồn chỉ thu lại khoảng **0,54 MiB mã đã được theo dõi**, nhưng làm mất kiểm tra regression. Cả hai đã được loại khỏi Docker build context, nên xóa chúng cũng không giúp giảm image production. [D24]

## Thứ tự thực hiện đề xuất

1. Xử lý F01 và F02 trong các thay đổi riêng, có test cho thu hồi scope và domain nhiều hậu tố; không trộn với dọn dữ liệu.
2. Sửa fixture F03, chuẩn hóa runner và dựng CI PostgreSQL riêng theo F05. Đưa các file mới chưa được theo dõi vào cùng gói thay đổi.
3. Khóa dependency và ghi rõ đường build Windows được hỗ trợ; cập nhật `CLAUDE.md`, README và liên kết các báo cáo cũ.
4. Tối ưu `_target_assets` và company rebuild, đo trên fixture lớn; sau đó bổ sung giới hạn model call dùng chung.
5. Chạy benchmark dài trên môi trường riêng và kiểm tra migration trước khi áp DB chính. Dọn từng mục theo manifest sau khi bảo toàn bằng chứng liên quan.

Chủ sở hữu thực hiện chưa được xác định. Các mục F01/F02/F04/F06 thuộc backend, F03/F05/F07/F08 thuộc người duy trì kiểm thử/build, F09 thuộc người duy trì tài liệu; đây là gợi ý phân công, không phải danh sách người đã nhận việc.

## Chỉ mục bằng chứng

Các đường dẫn dưới đây tính từ kho Dream. Với Weaver, dùng đường dẫn tuyệt đối để phân biệt hai kho.

| Mã | Source |
| --- | --- |
| D01 | `backend/schema.sql:253` — companies/assets, loại asset, unique/index, task_scope |
| D02 | `backend/dream/storage/__init__.py:1` — Store theo concern và task |
| D03 | `backend/dream/storage/exploration.py:177` — claim_next |
| D04 | `backend/dream/storage/assets.py:200` — target selection, list_assets/list_untested_assets |
| D05 | `backend/dream/storage/exploration.py:535`; `backend/dream/prompts/planner.py` — coverage/untested và recon prompt |
| D06 | `backend/dream/task_manager.py` — admission/process management |
| D07 | `backend/api/tasks.py`; `backend/dream/task_control.py` — task lifecycle |
| D08 | `backend/dream/recovery.py`; `backend/dream/checkpoints.py` — owner/checkpoint |
| D09 | `backend/dream/engine/engine.py:446`; `backend/dream/execution.py` — complete/governed tool admission |
| D10 | `backend/dream/storage/finding_evidence.py:55` — snapshot và version |
| D11 | `backend/dream/storage/retest.py:131` — finalization |
| D12 | `backend/dream/report.py`; `backend/dream/storage/report.py` — report freshness |
| D13 | `backend/dream/registry.py`; `backend/dream/llm.py:27` — profile registry/model factory |
| D14 | `backend/dream/agent_runtime.py:123` — runtime assembly, tool/MCP/model selection |
| D15 | `frontend/src/lib/server/task-proxy.ts`; `frontend/src/lib/server/system-proxy.ts`; `frontend/tests/` |
| D16 | `backend/Dockerfile`; `backend/dream/browser_runtime.py`; `backend/run_local.py` |
| D17 | `backend/dream/storage/assets.py:149`, `:172`, `:338`; `backend/dream/tools/web.py:29` — remove/auto/authorization |
| D18 | `frontend/src/components/tasks/task-panels.tsx:527` — auto scope không xóa được ở UI |
| D19 | `backend/dream/storage/assets.py:61` — _registrable và parent builder |
| D20 | `backend/tests/test_deadline.py:27`, `:165` — fixture và bài lỗi |
| D21 | `backend/dream/engine/engine.py:130`, `:700` — refusal check |
| D22 | `backend/dream/graph_reader.py:211` — target selection rồi coverage trong cùng request |
| D23 | `backend/dream/storage/companies.py:109` — rebuild từng asset |
| D24 | `backend/tests/README.md`; `backend/.dockerignore`; `frontend/.dockerignore` |
| D25 | `frontend/package.json`; inventory `git ls-files .github` không có file |
| D26 | `backend/dream/engine/engine.py:81`, `:107`; `backend/dream/llm.py:27` — Reporter slots/retry/pause |
| D27 | `backend/requirements.txt:1`; `backend/dream/agents/worker.py`; cảnh báo trong lần chạy suite |
| D28 | `CLAUDE.md:36`, `:40`, `:100`, `:139` — hướng dẫn lỗi thời |
| D29 | `README.md:84`; `backend/api/skill_packages.py` — mô tả package editing cần đối chiếu lại |
| D30 | `C:/Users/MKhang/Desktop/dream#2/ROADMAP.md:167` — acceptance/migration còn mở |
| D31 | `backend/api/main.py:142`, `:164`; `docker-compose.yml:89`, `:119` — legacy auth/loopback binding |
| D32 | `frontend/src/components/system/notifications-page.tsx`; `backend/api/governance.py` |
| D33 | `frontend/src/lib/task-client.ts:28`; `frontend/src/lib/server/task-proxy.ts:8` |
| D34 | `backend/api/events.py`; `backend/dream/events.py` — durable SSE |
| W01 | `C:/Users/MKhang/Desktop/weaver/scopeweaver/db/exploration.go:1173` — claim |
| W02 | `C:/Users/MKhang/Desktop/weaver/scopeweaver/db/task_assets_context.go:25`; `db/task_scope.go:328` — context/coverage |
| W03 | `C:/Users/MKhang/Desktop/weaver/scopeweaver/db/task_scope.go:225` — xóa scope theo task |
| W04 | `C:/Users/MKhang/Desktop/weaver/scopeweaver/db/nkey.go:27` — RootDomain/publicsuffix |
| W05 | `C:/Users/MKhang/Desktop/weaver/scopeweaver/.github/workflows/ci.yml`; `.github/workflows/e2e.yml` |
| W06 | `C:/Users/MKhang/Desktop/weaver/scopeweaver/server/llmpool.go`; `server/task_llm.go` |
| W07 | `C:/Users/MKhang/Desktop/weaver/scopeweaver/server/llm_concurrency.go:13` |
| W08 | `C:/Users/MKhang/Desktop/weaver/scopeweaver/server/auth.go` |
| W09 | `C:/Users/MKhang/Desktop/weaver/scopeweaver/notify/` |

Sơ đồ source hiện tại, không phải quan sát runtime: [DREAM_CURRENT_FLOW_2026-11-21.mmd](DREAM_CURRENT_FLOW_2026-11-21.mmd).

[D01]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/schema.sql:253>
[D02]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/storage/__init__.py:1>
[D03]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/storage/exploration.py:177>
[D04]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/storage/assets.py:200>
[D05]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/storage/exploration.py:535>
[D06]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/task_manager.py>
[D07]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/api/tasks.py>
[D08]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/recovery.py>
[D09]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/engine/engine.py:446>
[D10]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/storage/finding_evidence.py:55>
[D11]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/storage/retest.py:131>
[D12]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/report.py>
[D13]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/registry.py>
[D14]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/agent_runtime.py:123>
[D15]: <C:/Users/MKhang/Desktop/dream%232/dream/frontend/src/lib/server/task-proxy.ts>
[D16]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/Dockerfile>
[D17]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/storage/assets.py:149>
[D18]: <C:/Users/MKhang/Desktop/dream%232/dream/frontend/src/components/tasks/task-panels.tsx:527>
[D19]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/storage/assets.py:61>
[D20]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/tests/test_deadline.py:27>
[D21]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/engine/engine.py:130>
[D22]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/graph_reader.py:211>
[D23]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/storage/companies.py:109>
[D24]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/tests/README.md>
[D25]: <C:/Users/MKhang/Desktop/dream%232/dream/frontend/package.json>
[D26]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/dream/engine/engine.py:81>
[D27]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/requirements.txt:1>
[D28]: <C:/Users/MKhang/Desktop/dream%232/dream/CLAUDE.md:36>
[D29]: <C:/Users/MKhang/Desktop/dream%232/dream/README.md:84>
[D30]: <C:/Users/MKhang/Desktop/dream%232/ROADMAP.md:167>
[D31]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/api/main.py:142>
[D32]: <C:/Users/MKhang/Desktop/dream%232/dream/frontend/src/components/system/notifications-page.tsx>
[D33]: <C:/Users/MKhang/Desktop/dream%232/dream/frontend/src/lib/task-client.ts:28>
[D34]: <C:/Users/MKhang/Desktop/dream%232/dream/backend/api/events.py>
[W01]: <C:/Users/MKhang/Desktop/weaver/scopeweaver/db/exploration.go:1173>
[W02]: <C:/Users/MKhang/Desktop/weaver/scopeweaver/db/task_assets_context.go:25>
[W03]: <C:/Users/MKhang/Desktop/weaver/scopeweaver/db/task_scope.go:225>
[W04]: <C:/Users/MKhang/Desktop/weaver/scopeweaver/db/nkey.go:27>
[W05]: <C:/Users/MKhang/Desktop/weaver/scopeweaver/.github/workflows/ci.yml>
[W06]: <C:/Users/MKhang/Desktop/weaver/scopeweaver/server/llmpool.go>
[W07]: <C:/Users/MKhang/Desktop/weaver/scopeweaver/server/llm_concurrency.go:13>
[W08]: <C:/Users/MKhang/Desktop/weaver/scopeweaver/server/auth.go>
[W09]: <C:/Users/MKhang/Desktop/weaver/scopeweaver/notify>
