# Hết giờ và dừng công việc — gói 2

Ngày cập nhật: 2026-10-31. Áp dụng cho bản `dream#2/dream`.

> Ghi chú 2026-11-03: phần phục hồi/ownership và deadline persisted được bổ sung ở
> [TASK_RECOVERY.md](TASK_RECOVERY.md). Nội dung gói 2 dưới đây giữ mốc triển khai cũ;
> hạn chế "chưa có khôi phục" đã được cải thiện trong phạm vi CLI task mới.

## Những gì đã sửa

- Khi hết giờ, Dream ngừng giao và nhận intent mới. Việc kiểm tra lại thời gian
  diễn ra cả khi ghi intent vào database; nếu hết giờ trong lúc ghi thì rollback.
- Worker chuyển sang lưu những gì đã có. Giai đoạn này cho đọc dữ liệu/bằng chứng
  đã lưu và ghi kết quả, nhưng chặn HTTP, shell, web search, skill và domain tool.
  Tool mới không nằm trong danh sách cho phép cũng bị chặn. Đây là chặn bằng code,
  không chỉ nhắc model trong prompt.
- HTTP được kiểm tra lại ngay trước khi gửi. Lệnh shell được kiểm tra lại sau khi
  người dùng duyệt lệnh, để không khởi chạy một lệnh đã hết thời gian chờ duyệt.
- Planner và lượt lưu kết quả cuối có giới hạn thời gian. Prompt cuối không còn
  vừa cấm tạo intent, vừa yêu cầu tạo intent khi chưa chứng minh được goal.
- Huỷ worker bao gồm cả lúc chuẩn bị chạy và lúc lưu cuối. Intent dang dở được ghi
  `stopped`; hết thời gian/số bước thì là `exhausted`, không phải `done`.
- Lệnh shell bị timeout/huỷ sẽ dừng cả tiến trình con thuộc nhóm của nó. Tiến trình
  nền còn lại sau khi shell thoát bình thường cũng được dọn. Output đã in được giữ
  lại khi lệnh timeout.
- Bước tách goal ban đầu cũng có giới hạn chờ; nếu hết giờ, dùng goal/scope đã lưu
  hoặc cơ chế fallback sẵn có. Retester có giới hạn thời gian và không tự ghi verdict
  `fixed` khi hết giờ. Các verdict đã lưu trước đó vẫn được giữ nguyên.
- Reporter còn dang dở không kéo dài vô hạn phần kết thúc task. Finding đã lưu
  vẫn còn; CLI in hướng dẫn dùng `--report-findings <task_id>` để tạo lại report.

## Cấu hình

| Biến | Mặc định | Tác dụng |
| --- | --- | --- |
| `DREAM_DEADLINE` | 0 | Không tự timeout toàn task. Khi đặt số dương, đồng hồ bắt đầu khi vào Engine. |
| `DREAM_RUN_TIMEOUT` | 1200 giây | Giới hạn một intent; không phải toàn task. `0` tắt giới hạn này. |
| `DREAM_PLANNER_TIMEOUT` | 0 | Không cắt riêng Planner; nếu task có deadline thì Planner vẫn chịu deadline đó. |
| `DREAM_SETTLE_TIMEOUT` | 60 giây | Cửa sổ lưu kết quả sau deadline; cũng giới hạn một lần Worker lưu cuối khi hết budget riêng. |

Từ 2026-11-06, các giới hạn tùy chọn nhận số hữu hạn không âm, `0` là không giới hạn.
`DREAM_MAX_TURNS=0` không cắt agent theo số bước; `DREAM_STAGNATION_ROUNDS=0` tắt
điều kiện dừng sau một số lượt idle không có fact mới. Settlement vẫn phải hữu hạn
và lớn hơn 0. Registry cũng hỗ trợ `max_turns=0` và `run_seconds=0`; cấu hình riêng
đã lưu không tự bị ghi đè khi migrate schema. Planner mới được seed với run_seconds=0.

Lượt Planner/Worker thông thường bị chặn theo cả thời gian riêng và deadline task.
Sau deadline, Worker được chờ tối đa 2/3 phần thời gian lưu cuối còn lại; sau đó huỷ
worker còn treo và để Planner đánh giá bằng chứng trong thời gian còn lại.
Reporter dùng phần thời gian còn lại của cửa sổ này. Ngoài đường kết thúc do
deadline, tổng thời gian chờ Reporter dùng `DREAM_REPORT_TIMEOUT` hiện có.

## Chỗ thực hiện

- `backend/dream/execution.py`: trạng thái chạy riêng cho từng phiên; tác vụ con
  kế thừa trạng thái này qua `ContextVar`.
- `backend/dream/tools/_harden.py`, `web.py`, `shell.py`: chặn gọi tool; kiểm tra
  lại trước hành động có tác động ra ngoài.
- `backend/dream/storage/exploration.py`: chặn tạo/nhận intent sau deadline, kể cả
  kiểm tra trước commit. Không sửa cách tính coverage hay anchor kết quả.
- `backend/dream/engine/engine.py`, `main.py`, `config.py`, `prompts/planner.py`:
  giới hạn chờ, dừng worker, lưu trạng thái và thống nhất lời nhắc kết thúc.
- `backend/dream/processes.py`, `_windows_command.py`: quản lý lệnh trên Linux
  bằng process group và trên Windows bằng Job Object có `KILL_ON_JOB_CLOSE`.
  Helper Windows vào Job trước khi chạy shell; nếu không tạo được Job thì không
  chạy lệnh. Tham khảo [tài liệu Job Objects của Microsoft](https://learn.microsoft.com/en-us/windows/win32/procthread/job-objects).

## Giới hạn còn lại

- Đây chưa phải chức năng khôi phục sau khi tắt process/mất điện. Chưa có
  pause/resume hay thu hồi intent `running` bị bỏ lại sau crash. Nếu database không
  phản hồi, việc ghi trạng thái cuối được thử trong tối đa 5 giây rồi báo lỗi.
- Timeout dùng cơ chế huỷ của asyncio. Model/tool phải nhường quyền và xử lý huỷ;
  code đồng bộ chặn event loop hoặc cố tình nuốt huỷ không được bảo đảm dừng đúng
  hạn. Dọn tiến trình/ghi trạng thái có thể cần thêm tối đa 5 giây mỗi bước.
- Không thu hồi được request đã gửi. Cơ chế dọn shell không phải sandbox: dịch vụ
  ngoài process group/Job, hoặc tiến trình cố tình tách khỏi nhóm trên POSIX,
  không nằm trong bảo đảm này.
- Chưa thay cách kiểm tra hostname/port/CIDR/redirect hay key asset. Chưa thay đổi
  tiêu chí đánh giá `fixed` của Retester, phiên bản bằng chứng, checkpoint hội thoại
  hay API quản lý task. Việc lưu Fact không tự chứng minh nội dung Fact là đúng.
- Chưa chạy target, Juice Shop hoặc LLM thật trong gói này. Các bài kiểm tra model
  dùng phản hồi được lập trình sẵn; kiểm tra shell dùng tiến trình Python nhỏ tại local.

## Kiểm chứng

Chạy từ `backend/`:

```powershell
# Dùng riêng database test, không dùng DREAM_PG_DSN của ứng dụng.
$env:DREAM_TEST_PG_DSN = 'postgresql://dream_context_test@127.0.0.1:55449/dream_context_test'
.venv/Scripts/python.exe -B -m unittest discover -s tests -v
```

`test_deadline.py` kiểm tra hết giờ, huỷ giữa lúc nhận/lưu việc, không gửi HTTP
sau khi chờ scope, không chạy shell sau khi chờ duyệt, Retester/Goals không chờ
mãi, Reporter và lượt kết thúc có giới hạn. Có bài chạy Worker LangGraph thật với
tool thật để xác nhận vẫn lưu Fact được nhưng không gọi probe trong giai đoạn cuối.
`test_processes.py` chạy tiến trình thật để kiểm tra cả timeout, huỷ, race lúc spawn,
output và tiến trình nền. Hai test PostgreSQL trong `test_agent_context.py` kiểm
tra chặn intent và rollback khi hết giờ giữa transaction.

Kết quả cuối: Windows Python 3.11 + PostgreSQL 17.6 test riêng: **61/61 đạt,
không skip**. Linux Python 3.12 trong container không có network: **30 đạt,
31 test DB skip**. Cả hai môi trường đều chạy 5 bài kiểm tra tiến trình thật.
Schema test đã được dọn và PostgreSQL test đã dừng. AST parse 57 file Python và
kiểm tra whitespace trên các file code/tài liệu liên quan đều đạt.
