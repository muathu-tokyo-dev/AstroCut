# AstroCut

AstroCut là trình dựng video đa track trên Windows dành cho gameplay, livestream và video YouTube.

- **Dựng video** · Cắt ghép, đặt marker và mở hai sequence cạnh nhau để chọn highlight.
- **Hình ảnh** · Thêm chữ, chỉnh màu, tạo chuyển cảnh và điều khiển chuyển động bằng keyframe.
- **Âm thanh và phụ đề** · Thu lời bình, trộn âm và nhập hoặc xuất phụ đề SRT.
- **Xuất video** · Xếp hàng nhiều sequence và kiểm tra thông số tệp sau khi xuất.

## Bắt đầu nhanh

Cài [Python 3.11 trở lên](https://www.python.org/downloads/windows/) và [FFmpeg 5 trở lên](https://ffmpeg.org/download.html). Đảm bảo `ffmpeg` và `ffprobe` có trong `PATH` hoặc đặt cả hai tệp `.exe` vào `ffmpeg\bin` trong thư mục AstroCut.

Mở PowerShell tại thư mục dự án và chạy lần lượt hai lệnh sau.

```powershell
.\setup.bat
.\run.bat
```

`setup.bat` tạo môi trường `.venv` và cài thư viện. Những lần sau chỉ cần chạy `run.bat`.

## Dựng video đầu tiên

Tạo dự án, nhấn **Ctrl+I** để nhập video rồi kéo clip từ **Project** xuống **Timeline**. Nhấn **Ctrl+S** để lưu dự án `.hcproj` và **Ctrl+M** để xuất video.

## Tài liệu

[Hướng dẫn sử dụng bản trước](https://github.com/muathu-tokyo-dev/AstroCut/blob/004a5d33e06ab6b80f351927105f8e854653dad6/README.md) · [Tính năng](docs/feature-matrix.md) · [Kiến trúc](TECHNICAL_MAP.md) · [Kiểm thử](TEST_GUIDE.md)
