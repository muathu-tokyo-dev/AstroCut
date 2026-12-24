<p align="center">
  <img src="docs/banner.svg" alt="AstroCut — trình dựng video đa track cho Windows" width="100%">
</p>

<h1 align="center"><img src="assets/icon.png" alt="" width="40" height="40"> AstroCut</h1>

<p align="center">
  Dựng highlight từ gameplay, livestream và video dài trên Windows.<br>
  Cắt nhiều track, chỉnh màu, trộn âm và xuất video trong cùng một dự án.
</p>

<p align="center">
  <a href="https://github.com/muathu-tokyo-dev/AstroCut/releases/latest"><strong>Tải bản Windows x64</strong></a> ·
  <a href="#bắt-đầu">Bắt đầu</a> ·
  <a href="#dựng-video-đầu-tiên">Dựng video đầu tiên</a> ·
  <a href="#phát-triển">Phát triển</a>
</p>

![Giao diện Edit của AstroCut với dự án Solar Ridge, hiệu ứng Glow và hai track hình ảnh](docs/editor.png)

*Solar Ridge trong workspace Edit. Chỉnh Glow ở bên trái, xem kết quả trên Program và đặt chuyển cảnh giữa các clip ở Timeline.*

## Bắt đầu

### Dùng bản Windows x64

1. Tải **[AstroCut-1.1.1-Windows-x64.exe](https://github.com/muathu-tokyo-dev/AstroCut/releases/download/v1.1.1/AstroCut-1.1.1-Windows-x64.exe)** từ [GitHub Releases](https://github.com/muathu-tokyo-dev/AstroCut/releases/tag/v1.1.1).
2. Nhấp đúp vào tệp vừa tải. Chọn **New Project** hoặc mở dự án `.hcproj` có sẵn.

**Chỉ cần một tệp EXE.** Bản Windows x64 đã tích hợp Python, FFmpeg và FFprobe. Bạn có thể nhập, xem và xuất video mà không cần cài thêm các công cụ này hay chỉnh `PATH`. Khi khởi động, ứng dụng giải nén các thành phần vào thư mục tạm nên có thể mất vài giây.

<details>
<summary>Kiểm tra tệp tải xuống bằng SHA-256</summary>

Tải cả tệp `.exe.sha256` trong cùng Release. Mở PowerShell ở thư mục chứa hai tệp và chạy đoạn sau. Kết quả `True` cho biết mã băm khớp.

```powershell
$file = "AstroCut-1.1.1-Windows-x64.exe"
$expected = ((Get-Content "$file.sha256" -Raw) -split '\s+')[0]
(Get-FileHash $file -Algorithm SHA256).Hash -eq $expected
```

</details>

## Dựng video đầu tiên

| Thao tác | Cách làm |
| --- | --- |
| Nhập nguồn | Nhấn <kbd>Ctrl</kbd> + <kbd>I</kbd>, chọn media rồi kéo clip từ **Project** xuống **Timeline**. |
| Chọn highlight | Dùng <kbd>Space</kbd> để phát hoặc dừng. Nhấn <kbd>C</kbd> để cắt bằng Razor, <kbd>V</kbd> để trở về Selection. |
| Nối hai cảnh | Kéo **Blur Dissolve** từ **Effects → Video Transitions** vào điểm cắt. Chọn chuyển cảnh để chỉnh thời lượng và tiến trình. |
| Chỉnh hình | Thêm **Glow** vào clip rồi chỉnh ngưỡng sáng, bán kính và cường độ trong **Effect Controls**. |
| Lưu dự án | Nhấn <kbd>Ctrl</kbd> + <kbd>S</kbd> để lưu `.hcproj`. Giữ lại các tệp nguồn để lần sau mở được đầy đủ media. |
| Xuất video | Nhấn <kbd>Ctrl</kbd> + <kbd>M</kbd>, kiểm tra vùng xuất, định dạng và đường dẫn trước khi xuất. |

## Có gì trong AstroCut?

- **Timeline đa track** · Đặt marker, mở hai sequence cạnh nhau và theo dõi độ lệch hình–tiếng sau khi Unlink. Mở lại cùng đường dẫn dự án trên máy này để tiếp tục với tab, mức zoom, vùng nhìn và playhead đã lưu.
- **Chuyển cảnh** · Crash Zoom, Swish Pan, Blur Dissolve và Light Leaks Dissolve hỗ trợ tiến trình tự động hoặc keyframe theo thời lượng.
- **Hình ảnh và màu sắc** · Dùng mask và keyframe cho hiệu ứng, chỉnh vùng tối, trung và sáng bằng Lumetri, hoặc dùng ASC CDL trong chuỗi hiệu ứng. Camera Shake và Video Glitch có seed để giữ mẫu chuyển động khi tua lại.
- **Âm thanh và lời thoại** · Trộn nhiều track, thu lời bình, theo dõi mức âm stereo và nhập hoặc xuất phụ đề SRT.
- **Xuất hàng loạt** · Thêm nhiều sequence vào Export Queue và kiểm tra thông số tệp sau khi xuất.

> **Mẹo khi dựng 1080p60** — Nếu đoạn có nhiều hiệu ứng phát chưa mượt, thử giảm độ phân giải xem trước từ **Full** xuống **1/2** hoặc dùng proxy. Chọn độ phân giải đầu ra riêng trong Export.

## Phát triển

### Chạy từ mã nguồn

Cài [Python 3.11+](https://www.python.org/downloads/windows/) bản x64 và FFmpeg. Với bản mã nguồn, có thể đặt `ffmpeg.exe` và `ffprobe.exe` trong `ffmpeg\bin` của repo thay vì thêm vào `PATH`.

```powershell
git clone https://github.com/muathu-tokyo-dev/AstroCut.git
Set-Location AstroCut
.\setup.bat
.\run.bat
```

`setup.bat` tạo môi trường `.venv` và cài các thư viện trong [requirements.txt](requirements.txt). Những lần sau chỉ cần chạy `run.bat`.

### Đóng gói

Chỉ cần bước này nếu bạn tự tạo bản phát hành. Sau khi chạy setup, chuẩn bị [FFmpeg 9.1 full build x64 của Gyan](https://www.gyan.dev/ffmpeg/builds/). Mở PowerShell tại thư mục repo. Nếu `ffmpeg.exe` đã có trong `PATH`, chạy lệnh sau.

```powershell
.\scripts\build-release.ps1
```

Nếu tự giải nén gói Gyan, dùng `.\scripts\build-release.ps1 -FFmpegRoot "C:\Tools\ffmpeg-9.1-full_build"`. Thư mục này cần có `bin\ffmpeg.exe`, `bin\ffprobe.exe`, `LICENSE` và `README.txt`.

Script kiểm tra SHA-256 của hai công cụ, cài PyInstaller trong thư mục tạm riêng, tạo một tệp EXE kèm tệp đối chiếu SHA-256 rồi in đường dẫn kết quả.

### Thành phần đi kèm

FFmpeg và FFprobe chạy dưới dạng hai chương trình riêng trong gói AstroCut. Bản Windows dùng bản dựng tĩnh Gyan 9.1 full, GPLv3. Xem [giấy phép](https://github.com/muathu-tokyo-dev/AstroCut/releases/download/v1.1.1/FFmpeg-GPLv3.txt), [cấu hình build](https://github.com/muathu-tokyo-dev/AstroCut/releases/download/v1.1.1/FFmpeg-9.1-build.txt) và [mã nguồn FFmpeg](https://github.com/muathu-tokyo-dev/AstroCut/releases/download/v1.1.1/FFmpeg-9.1-source.tar.gz).

### Kiểm thử và đóng góp

Đọc [hướng dẫn kiểm thử](TEST_GUIDE.md) trước khi chạy thử. Khi báo lỗi, ghi rõ phiên bản Windows, phiên bản AstroCut, codec, FPS, các bước tái hiện và kết quả mong đợi. Nếu lỗi chỉ xuất hiện lúc phát hoặc xuất, ghi thêm độ phân giải xem trước và mốc thời gian xảy ra lỗi.

| Tài liệu | Nội dung |
| --- | --- |
| [Hướng dẫn sử dụng bản trước](https://github.com/muathu-tokyo-dev/AstroCut/blob/004a5d33e06ab6b80f351927105f8e854653dad6/README.md) | Hướng dẫn chi tiết cho phiên bản cũ. Một số thao tác có thể đã thay đổi. |
| [Ma trận tính năng](docs/feature-matrix.md) | Phạm vi đã kiểm chứng và các giới hạn. |
| [Bản đồ kỹ thuật](TECHNICAL_MAP.md) | Các module, luồng xử lý và điểm bắt đầu khi đọc mã. |
| [Kiểm thử](TEST_GUIDE.md) | Môi trường cách ly và quy trình hồi quy. |
