# TKB-AI: Xếp thời khóa biểu thông minh bằng AI

Ứng dụng web giúp sinh viên tải file thời khóa biểu học kỳ của trường, nhập yêu cầu bằng tiếng Việt tự nhiên hoặc bằng nút bấm (ngày muốn nghỉ, ca muốn tránh, mức độ dồn lịch...), rồi nhận về các phương án thời khóa biểu tối ưu cùng lời giải thích.

## Demo

- Ứng dụng: https://btl-ai-rho.vercel.app
- API (tài liệu Swagger): https://btl-ai-1d13.onrender.com/docs

> File tải lên và cơ sở dữ liệu nằm trên đĩa tạm, mất khi dịch vụ khởi động lại.

## Tính năng

- **Tải và đọc file TKB** (XLS, XLSX, CSV, tối đa 10MB): tự nhận dòng tiêu đề, gợi ý ánh xạ cột, cho phép chỉnh tay.
- **Chuẩn hóa dữ liệu:** quy đổi ca/tiết/giờ, ghép lớp lý thuyết với nhóm thực hành, bỏ dòng "Hủy" và buổi học thay thế từ giữa kỳ.
- **Nhập yêu cầu theo hai cách:**
  - Gõ câu tiếng Việt, mô hình ngôn ngữ (LLM) chuyển thành ràng buộc.
  - Chọn bằng nút: ngày nghỉ (ưu tiên hoặc bắt buộc), ca/tiết muốn tránh, mức dồn lịch, mức hạn chế ca trống.
- **Tối ưu bằng toán học:** mô hình CP-SAT (Google OR-Tools) chọn mỗi môn một lớp, tránh trùng giờ, trả về Top-K phương án.
- **Giao diện trực quan:** lưới thời khóa biểu theo ca hoặc tiết, hiển thị lý do chọn và thông số hiệu năng giải.

## Công nghệ

| Phần | Công nghệ |
|---|---|
| Frontend | React, Vite, TypeScript, Tailwind CSS v4, Zustand, Axios |
| Backend | Python, FastAPI, SQLAlchemy (SQLite), pandas, openpyxl |
| Tối ưu | Google OR-Tools CP-SAT |
| AI | LLM theo chuẩn OpenAI-compatible (demo dùng Groq, model `openai/gpt-oss-120b`) |
| Triển khai | Vercel (frontend), Render (backend) |

## Cấu trúc thư mục

```
tkb-ai/
├── backend/
│   ├── app/
│   │   ├── main.py            # Khởi tạo FastAPI, gắn router
│   │   ├── config.py          # Cấu hình, biến môi trường
│   │   ├── api/               # upload, preferences, optimize
│   │   ├── db/                # models, crud (SQLite)
│   │   ├── schemas/           # timetable, constraints
│   │   └── services/
│   │       ├── parser/        # đọc, ánh xạ cột, chuẩn hóa, gom nhóm, kiểm tra
│   │       ├── ai/            # llm_client, prompts, preference_parser
│   │       └── optimizer/     # model (CP-SAT), objective, topk, explanations
│   ├── tests/
│   └── requirements.txt
└── frontend/
    └── src/
        ├── api/               # client.ts, adapter.ts, mock.ts
        ├── components/        # FileDropzone, MappingEditor, PreferencePanel,
        │                      # PreferenceBuilder, TimetableGrid, ExplanationBox
        ├── pages/             # UploadPage, PlannerPage
        ├── store/             # trạng thái ứng dụng (Zustand)
        └── lib/               # ràng buộc, màu, tiện ích
```

## Chạy trên máy

Yêu cầu: Python 3.12 trở lên, Node.js 20 trở lên.

**Backend**

```bash
cd backend
python -m venv venv
venv\Scripts\activate          # Windows (macOS/Linux: source venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env         # macOS/Linux: cp .env.example .env
uvicorn app.main:app --reload --port 8000
```

Mở http://localhost:8000/docs để xem tài liệu API.

**Frontend**

```bash
cd frontend
npm install
npm run dev
```

Mở http://localhost:5173.

## Biến môi trường

**Backend** (`backend/.env`, không commit):

| Biến | Ý nghĩa |
|---|---|
| `LLM_API_KEY` | Khóa API của nhà cung cấp LLM (để trống thì chỉ dùng được cách chọn bằng nút) |
| `LLM_BASE_URL` | Địa chỉ API chuẩn OpenAI, ví dụ `https://api.groq.com/openai/v1` |
| `LLM_MODEL` | Tên model, ví dụ `openai/gpt-oss-120b` |
| `LLM_TIMEOUT_SECONDS` | Thời gian chờ LLM |
| `ALLOWED_ORIGINS` | Danh sách địa chỉ frontend được phép gọi API, dạng JSON: `["https://btl-ai-rho.vercel.app"]` |
| `DEBUG` | `false` khi triển khai |

**Frontend** (`frontend/.env.development` khi chạy local, biến môi trường của Vercel khi triển khai):

| Biến | Ý nghĩa |
|---|---|
| `VITE_API_URL` | Địa chỉ backend, ví dụ `http://localhost:8000` |
| `VITE_USE_MOCK`, `VITE_MOCK_UPLOAD`, `VITE_MOCK_OPTIMIZE`, `VITE_MOCK_PREFERENCES` | `true` để dùng dữ liệu giả, `false` để gọi backend thật |

> Mọi biến `VITE_*` đều công khai trên trình duyệt, không đặt khóa bí mật ở đó.

## Kiểm thử

```bash
cd backend
python -m pytest tests/test_parser.py tests/test_preferences.py
python -m pytest tests/test_upload_api.py     # chạy riêng
```

## Hạn chế đã biết

- Lịch được xếp theo đầu kỳ (tuần 1 đến 10); chưa có lựa chọn giai đoạn từ tuần 11.
- Dữ liệu chia theo ca: các từ như "sáng/chiều" chưa quy đổi sang ca, cần gõ ca cụ thể hoặc dùng nút bấm.
- Bộ tối ưu chọn một lớp cho mỗi môn; việc ghép lớp lý thuyết với nhóm thực hành đang được xử lý ở frontend.
- Các buổi học online hoặc chưa rõ thứ, ca không được hiển thị trên lưới.
- Gói miễn phí của Render: backend ngủ khi không dùng, đĩa lưu trữ tạm.
