# AstroCut — Implementation Roadmap

Mốc: commit `641ce3e`, working tree sạch (18/12/2026). Mỗi đợt = một hoặc vài commit, mỗi commit có test và bộ đầy đủ `run_all.sh` đạt (rc 0 + FAILS: 0/OK + REG_SAME).

| Đợt | Mục tiêu | Rủi ro | Phụ thuộc | Nghiệm thu | Test |
|---|---|---|---|---|---|
| **A** | Kiểm kê, 7 tài liệu trong `docs/` | Tài liệu lệch mã | — | Mỗi yêu cầu của 3 đặc tả được gán vào một đợt | — |
| **B1** | EC: hover sạch, xác nhận stopwatch, Temporal Interpolation rõ | Hỏi nhầm khi rebuild/bật; style lan sang Lumetri | A | Cancel/Esc giữ nguyên dữ liệu + history; OK giữ giá trị tại playhead, xóa đúng key, 1 undo phục hồi; linked audio + fx | `t2_test` mở rộng; ui4, k2, m4 |
| **B2** | Velocity Graph chỉnh trực tiếp | Vận tốc không khớp đạo hàm; chia 0 | B1 | Kéo dọc/ngang/Ctrl, Esc hủy, thả = 1 undo; vận tốc = đạo hàm số của `keys_value` (sai số nhỏ) | `t2_test`; so đạo hàm số |
| **B3** | Spatial Interpolation Position | Đổi kết quả dự án cũ | B2 | Dự án cũ render y hệt; Linear/Bezier path; tay nắm trong Program; preview = export | `t2_test`; t6 so khung |
| **C** | Registry, Browser Favorites/Recent, presets | Hỏng project cũ khi đổi id | A | Effect cũ mở đúng; preset lưu/mở | `k2_test` |
| **D** | Effect mới có xử lý thật | Preview ≠ export; chậm | C | Mỗi effect có test pixel + keyframe tham số | `k2_test` + test mới |
| **E** | Audio transitions thật + mô hình transition | Lệch mẫu; dự án cũ đổi âm | A | Constant Power gain 0.707 ở giữa; Constant Gain tuyến tính; dự án cũ không đổi | `t1_test`, r2, probe ffmpeg |
| **F** | Video transitions mới + tham số | Render chậm; lệch căn cắt | E | Mỗi transition test pixel tại 0/50/100 % | `t1_test` |
| **G** | Test tích hợp, hiệu năng | Bộ test quá lâu | B–F | Ngữ nghĩa trim, export audio-only/hủy, SRT round-trip, đo EC rebuild/History | test mới, benchmark |

## Nguyên tắc chung

- Không đổi công nghệ, không đổi định dạng `.hcproj` trừ khi có migration + test dự án cũ.
- Mọi xử lý hình qua `Renderer`, tiếng qua `build_audio_mix_command` (preview = export).
- Một thao tác người dùng = một `commit()`; kéo = `live()` + commit khi thả; Esc khôi phục snapshot.
- Không chạy lại phần đã đạt; mỗi phiên chạy lại test liên quan và bộ đầy đủ trước commit.
