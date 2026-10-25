# Dream — Lệnh chạy nhanh

Chạy từ thư mục gốc `dream/` (nơi có `docker-compose.yml`).

---

## 1. Chuẩn bị (lần đầu)

```bash
# tạo .env từ mẫu, điền API key + model
cp .env.example .env
```

Mở `.env` điền (DeepSeek ví dụ):

```
DREAM_MODEL=openai:deepseek-flash
DREAM_LLM_BASE_URL=https://api.deepseek.com
DREAM_LLM_API_KEY=sk-...
```

---

## 2. Khởi động hạ tầng (Postgres + target lab Juice Shop)

```bash
docker compose up -d db juice
```

> `db` = Postgres cho Dream. `juice` = OWASP Juice Shop (bãi tập cố ý lỗi). Mở xem: http://localhost:3000

---

## 3. Build image Dream (lần đầu / sau khi sửa Dockerfile)

```bash
docker compose build dream
```

> Code Python đã mount, sửa code **không cần build lại**. Chỉ build khi đổi Dockerfile/requirements.

---

## 4. Reset Juice Shop về trạng thái sạch (làm TRƯỚC mỗi lần chạy)

```bash
docker compose rm -sf juice   # dừng + xoá hẳn container juice
docker compose up -d juice     # tạo mới từ image

```

> Tạo lại container → Juice Shop seed lại DB sạch (mọi challenge về chưa-solve). Đợi ~15s cho nó sẵn sàng rồi mới chạy Dream.

---

## 5. Chạy pentest

```bash
docker compose run --rm dream python -m dream.main --goal "identify all security vulnerabilities in the application, strictly within http://juice:3000."
```

> Target trong lệnh là `http://juice:3000` (tên service nội bộ), KHÔNG phải localhost. Chạy tới khi hết deadline/hội tụ rồi tự dừng; report ghi ra `./out/report-<id>.md`.

---

## 6. Xem kết quả

```bash
# report Markdown của exploration <id> (xem log dòng "created task exploration #<id>")
docker compose run --rm dream python -m dream.main --report <id> --format md --out /app/out/report-<id>.md

# đếm số finding trong DB
docker compose exec db psql -U dream -d dream -c "SELECT count(*) FROM exploration_nodes WHERE exploration_id=<id> AND kind='finding' AND state='confirmed';"
```

> File report ở host: `./out/report-<id>.md`.

> **Xuất lại report khi dừng giữa chừng:** report.md **chỉ tự ghi khi run chạy xong**. Nếu bạn Ctrl+C / `docker compose stop` giữa chừng thì file **không** được tạo — nhưng mọi finding/fact đã lưu sẵn trong Postgres (ghi ngay lúc phát hiện, không đợi cuối run). Dùng đúng lệnh `--report <id>` ở trên để render ra từ DB bất cứ lúc nào. Dữ liệu còn nguyên miễn là **không** chạy `docker compose down -v` (xóa volume).

---

## 7. Xem PoC / traffic đã bắt

```bash
# liệt kê traffic (request/response) proxy bắt được
docker compose exec db psql -U dream -d dream -c "SELECT id, method, url, status FROM evidence WHERE exploration_id=<id> ORDER BY id;"

# dump đầy đủ req/resp ra file host
docker compose exec -T db psql -U dream -d dream -A -t -c "SELECT '=== #'||id||' '||method||' '||url||' -> '||status||E'\n'||left(response::text,1500) FROM evidence WHERE exploration_id=<id> ORDER BY id;" > out/evidence-<id>.txt
```

---

## 8. Dừng / dọn

```bash
docker compose down            # dừng tất cả, GIỮ dữ liệu (Postgres volume)
docker compose down -v         # dừng + XÓA sạch dữ liệu Dream (Postgres) để chạy lại từ đầu
```

---

## Quy trình thường dùng (copy cả khối)

```bash
docker compose up -d db juice
docker compose up -d --force-recreate juice
# đợi ~15s cho Juice Shop sẵn sàng
docker compose run --rm dream python -m dream.main --goal "identify security vulnerabilities in the application, strictly within http://juice:3000."
```
