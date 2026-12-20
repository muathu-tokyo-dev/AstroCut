# AstroCut – trình dựng video kiểu Premiere Pro

Viết bằng Python, dùng PyQt6 cho giao diện và FFmpeg để xử lý video. Giao diện tông tối, chia thành các panel và workspace giống Premiere Pro 2021.

## Cài đặt (Windows)

1. Cài **Python 3.10 trở lên** từ python.org. Khi cài, nhớ tick “Add Python to PATH”.
2. Cài **FFmpeg 5 trở lên**: mở PowerShell, chạy `winget install Gyan.FFmpeg`, rồi mở lại PowerShell.
   Cách khác: chép `ffmpeg.exe` và `ffprobe.exe` vào thư mục `ffmpeg\bin` nằm cạnh `main.py`.
3. Trong terminal tại thư mục AstroCut, chạy `pip install -r requirements.txt`. Bản này dùng thêm PyAV để tua nhanh trên nguồn H.264 phù hợp. Mở Playback Diagnostics để xem bộ giải mã đang dùng. Nếu cần kiểm tra bằng OpenCV, đặt `ASTROCUT_AVC_SEEK=0` trước khi khởi động lại.
4. *(Không bắt buộc)* Để dùng tính năng tạo phụ đề tự động, chạy thêm `pip install faster-whisper`.
5. Chạy chương trình: `python main.py`, hoặc nháy đúp `run.bat`.

## Giao diện

**Workspace** nằm ở thanh trên cùng. Bấm vào tên workspace (hoặc nhấn Alt+Shift+1…7) để bố trí lại các panel:
Lắp ghép · Dựng phim · Màu sắc · Hiệu ứng · Âm thanh · Đồ họa · Phụ đề.
Kéo tiêu đề để ghép panel hoặc tách thành cửa sổ riêng. Viền xanh đánh dấu panel đang hoạt động trong cửa sổ chính. Dùng menu ≡ cạnh tên tab để phóng to, tách hoặc đóng panel. Mở lại panel từ **Window**.

- Nhấn phím dấu huyền để phóng to panel dưới con trỏ. Giữ thêm Shift để phóng to panel đang hoạt động. Nhấn lần nữa để trở về bố cục cũ. Nhấp đúp tiêu đề hoặc tab panel cũng có tác dụng này. Nhấp đúp tên sequence vẫn dùng để đổi tên.
- Shift+1 đến Shift+7 lần lượt mở Project, Source, Timeline, Program, Effect Controls, Audio Track Mixer và Effects.
- Trong menu ≡ cạnh workspace, **Save Changes to this Workspace** lưu bố cục hiện tại trên máy. **Reset to Saved Layout** nạp lại bố cục đã lưu. **Restore Default Layout** xóa bố cục đã lưu của workspace đó và trở về mặc định. Khi chuyển workspace thông thường, hàng dưới giữ kích thước nếu bố cục cho phép.

| Panel | Chức năng |
|---|---|
| Find | Trong Project, dùng Ctrl+F tìm theo metadata và F3 để chọn kết quả tiếp theo. New Search Bin lưu điều kiện trong dự án và tự cập nhật kết quả. Xóa Search Bin giữ nguyên các nguồn. Chuột phải để đổi Label, Automate To Sequence hoặc xem trước Remove Unused. Ctrl+C rồi Ctrl+V vào bin đích tạo bản sao tham chiếu cùng file với media gốc. |
| Clip Marker và Synchronize | M đặt hoặc sửa marker trong Source hoặc trên clip đang chọn dưới playhead. Bỏ chọn clip để đánh dấu sequence. Clip > Synchronize căn các track theo nguồn Reference. Project > Merge Clips tạo sequence ghép. Modify chỉnh kênh, FPS, field hoặc Make Offline. Link Media để kết nối lại. |
| Nest và Audio Clip Mixer | Kéo sequence có tiếng vào Timeline để tạo cặp hình và tiếng liên kết. Window > Audio Clip Mixer chỉnh âm lượng và pan của clip tại playhead, thêm FX và lưu preset. Send 1 theo track gửi tín hiệu sau fader vào Submix 1. Chọn crossfade để kéo cạnh hoặc đặt Alignment. |
| Program và Effects | Chọn Edit on Program trong Crop hoặc Corner Pin để kéo tay nắm. Chọn Free Draw Bezier để vẽ mask hiệu ứng và Enter để đóng. Dùng dấu / khi đặt tên preset để tạo thư mục. |
| Workspace và Graphics | Window > Workspace > Save as New Workspace lưu bố cục, tab và cửa sổ. Trong Graphics, dùng dấu + ở Graphic Layers để thêm chữ, hình hoặc Pen Path. Enter đóng đường. Chọn nhiều lớp rồi Group để di chuyển và ẩn chung. Edit chỉnh lớp con. Paragraph Width 0 dùng chữ điểm. |
| Multi-Camera | Chọn từ hai video trong Project, Create Multi-Camera Source Sequence, chọn Synchronize Point và Audio Master. Kéo sequence vào Timeline, bật MC trên Program. Bấm ô hoặc phím 1–9 để đổi góc khi dừng và cắt khi phát. Menu Multi-Camera trên clip đổi góc sau dựng. |
| Bàn giao dự án | File > Media Cache and Proxies quản lý preview và proxy. File > Batch Export xuất nhiều sequence. Preflight trong Export Settings quét vùng xuất. Project Manager thêm Consolidate and Transcode. |
| Project | Kho media kiểu Premiere Pro 2021: Bin lồng nhau (tạo Ctrl+/, đổi tên tại chỗ F2/Enter, nhấp đúp mở tab bin, giữ Ctrl mở ngay trong panel, giữ Alt mở cửa sổ nổi, đường dẫn bin + nút Navigate Up), kéo nhiều mục vào/ra bin (List, Icon, Freeform, thả lên nút New Bin), nhập file vào bin đang mở hoặc bin dưới chuột; List/Icon/Freeform (Ctrl+Page Up/Down, Shift+\\), thẻ Icon có thời lượng và badge loại, rê chuột để tua (Shift+H bật/tắt), cỡ thumbnail Shift+[ / ]; tìm kiếm + lọc theo loại (kính lúp), Sort Icons; kéo item sang Source Monitor; tạo proxy, tạo mục mới (nền màu, lớp điều chỉnh, chữ, hình khối). Clear Bin không bao giờ xóa file trên đĩa |
| Source | Xem file gốc. Đặt điểm vào/ra (I/O), rồi chèn (,), ghi đè (.) hoặc kéo xuống timeline |
| Program | Kết quả dựng. Kéo hình để di chuyển, kéo góc để đổi cỡ, vùng an toàn, xuất khung hình, chọn chất lượng xem trước, bật proxy |
| Timeline | Track V/A/Phụ đề với khóa, ẩn/hiện, M/S. Có thanh công cụ, marker, In/Out, hút cạnh, đồng hồ âm thanh |
| Effect Controls | Vị trí, tỉ lệ, xoay, độ mờ, âm lượng, cân bằng kênh, **keyframe** (đồng hồ bấm giờ — tắt khi đã có keyframe sẽ hỏi trước, ◀ ◆ ▶; chuột phải key: Temporal Interpolation, Keyframe Velocity…; đồ thị vận tốc kéo được: dọc = tốc độ, ngang = ảnh hưởng, Ctrl tách hai phía, Esc hủy; key Position: Spatial Interpolation Linear/Bezier — đường đi và tay nắm hiện trong Program Monitor), chuyển cảnh, tốc độ |
| Effects | 41 hiệu ứng video, 35 chuyển cảnh hình, preset màu và hiệu ứng âm thanh. Tìm theo tên hoặc từ khóa, kéo hiệu ứng lên clip hoặc chuyển cảnh tới điểm cắt. Trong Effect Controls, Clip End của clip trước và Clip Start của clip sau cùng chỉnh một chuyển cảnh chung. Với hai đoạn liên tục của cùng nguồn, thử Cross Zoom hoặc Dip to Black để thấy rõ thay đổi. |
| Lumetri Color | Nhiệt độ màu, sắc độ, phơi sáng, tương phản, vùng sáng/tối, trắng/đen, bão hòa, độ rực, LUT `.cube`, vignette, preset có ảnh xem trước, nút Tự động |
| Lumetri Scopes | Waveform, RGB Parade, Histogram, Vectorscope |
| Essential Sound | Phân loại âm thanh (Lời thoại / Nhạc / SFX / Nền). Giảm tạp âm, làm rõ giọng, **tự giảm nhạc khi có lời (Auto Ducking)**, đo độ lớn LUFS |
| Audio Track Mixer | Fader, cân bằng trái/phải, M/S cho từng track, đồng hồ Master |
| Essential Graphics | Chữ có chuyển sắc, viền, nền tự co giãn, **nhiều lớp bóng đổ**; hình chữ nhật/elip |
| Phụ đề | Track phụ đề riêng nằm trên cùng. Sửa dạng bảng, nhập/xuất `.srt`, **Speech to Text** (chạy Whisper ngay trên máy) |
| Hàng đợi xuất | Xuất chạy nền giống Media Encoder, vẫn dựng tiếp được trong lúc xuất |

## Công cụ & phím tắt (giống Premiere)

| Phím | Tác dụng |
|---|---|
| V / B / N / R / C / Y / U / H / T | Chọn / Ripple / Rolling / Rate Stretch / Razor / Slip / Slide / Hand / Type |
| Space, J / K / L | Phát/dừng; phát lùi / dừng / phát tới (nhấn nhiều lần để nhanh hơn) |
| ← / → (Shift: 5 khung), ↑ / ↓ | Đi từng khung hình; nhảy đến điểm nối trước/sau |
| I / O, Shift+I / Shift+O | Đặt điểm vào/ra; đi đến điểm vào/ra |
| , / . | Chèn / ghi đè từ Source |
| Ctrl+K, Ctrl+Shift+K | Cắt tại đầu phát; cắt mọi track |
| Q / W | Cắt phần trước/sau đầu phát và tự dồn khoảng trống |
| Delete / Shift+Delete | Xóa / xóa và dồn khoảng trống |
| Ctrl+D / Ctrl+Shift+D | Thêm chuyển cảnh hình / âm thanh mặc định |
| Ctrl+R, Ctrl+L | Đổi tốc độ & thời lượng; liên kết/bỏ liên kết hình với tiếng |
| Ctrl+C / Ctrl+V / Ctrl+Alt+V | Sao chép / dán / dán thuộc tính |
| M, Shift+M | Thêm marker; đến marker tiếp theo |
| S, = / - / \ | Bật/tắt hút cạnh; phóng to / thu nhỏ / vừa khung timeline |
| Ctrl+T | Thêm chữ mới |
| Ctrl+M, Ctrl+Shift+E | Xuất video; xuất khung hình |
| Alt + nhấp | Chọn riêng phần hình hoặc phần tiếng của clip đã liên kết |
| Ctrl + thả file | Chèn file (đẩy các clip phía sau ra) thay vì ghi đè |

## Đóng gói để chuyển máy

1. Chọn **File → Project Manager…**. Đánh dấu sequence muốn giữ. Shift-click vào ô chọn để bật hoặc tắt tất cả. AstroCut tự kèm sequence lồng, kể cả khi bạn bỏ dấu chọn của chúng.
2. **Collect Files and Copy to New Location** sao chép nguyên file. **Exclude Unused Clips** chỉ giữ nguồn dùng trong các sequence đã chọn và các subclip trỏ tới nguồn đó. Bỏ chọn nếu muốn giữ cả media chưa dựng. Bật **Include Proxies** để mang theo proxy.
3. Chọn **Browse…** và **Calculate** để so sánh dung lượng media với chỗ trống. Nếu thiếu file, khôi phục nguồn hoặc dùng **File → Link Media…** rồi mở lại Project Manager.
4. Bấm **OK**. AstroCut sao chép trạng thái hiện tại, gồm cả chỉnh sửa chưa lưu. **Cancel** dừng sao chép và dọn dữ liệu tạm. Khi xong, chọn **Open Folder**.
5. Chuyển nguyên thư mục **Copied_…** gồm file `.hcproj` và thư mục **Media**. Mở file trong gói để dựng tiếp. Bản gốc vẫn mở trên máy cũ. Nếu thêm file ngoài gói, hãy đóng gói lại trước lần chuyển tiếp theo.

File trùng tên được thêm số để giữ đủ nội dung. **Consolidate and Transcode** tạo bản QuickTime ProRes 422 với âm thanh PCM và relink trong bản sao. **Handles** thêm số khung hình ở mỗi đầu khoảng sử dụng của từng file. Nếu dùng nhiều đoạn rời nhau, gói giữ cả khoảng ở giữa. Các nguồn có hiệu ứng, transition, subclip, đảo chiều, remap hoặc take giữ đủ thời lượng. File không phù hợp như ảnh, audio rời, ProRes, video đổi FPS và một số định dạng có alpha được sao chép nguyên file. Chế độ này bỏ qua proxy. Calculate hiển thị dung lượng nguồn, ProRes có thể lớn hơn nhiều.

## Duplicate Sequence

Chọn một hoặc nhiều sequence trong Project, nhấn **Ctrl+Shift+/** hoặc chọn **Duplicate** trong menu chuột phải hay Edit. Trong Timeline, phím tắt nhân bản sequence đang mở. Chuột phải lên một tab → **Duplicate Sequence** để nhân bản đúng tab đó.

Bản sao nằm cùng bin và có tên dạng `Rough Cut Copy 01`, `Rough Cut Copy 02`. Project chọn bản sao mới. Nhấn F2 để đổi tên hoặc nhấp đúp để mở. Timeline đang dựng và vị trí playhead vẫn giữ nguyên đến khi bạn mở bản khác. Ctrl+Z hoàn tác cả lượt nhân bản.

Có thể chỉnh riêng các clip, track, keyframe, hiệu ứng, chuyển cảnh, marker và âm thanh. Các bản vẫn dùng chung file media và tham chiếu đến cùng sequence lồng. Nếu sửa bên trong sequence lồng, mọi nơi dùng nó sẽ thấy thay đổi.

## Match Frame và Replace Edit

- Đặt playhead trên clip rồi nhấn **F** (Sequence → Match Frame). Source mở đúng frame gốc, kể cả khi đổi tốc độ, phát ngược hoặc giữ hình. Vị trí trên Timeline không đổi. AstroCut ưu tiên track hình đích cao nhất có clip media đang bật, sau đó mới tới track tiếng đích. Ngay điểm cắt, clip bên phải được dùng. Muốn chỉ rõ clip, bấm chuột phải lên clip dưới playhead rồi chọn Match Frame.
- Chọn clip trên Timeline rồi mở **Clip → Replace With Clip** hoặc dùng menu chuột phải. **From Source Monitor** dùng điểm In (mặc định là đầu file) và lấy đủ thời lượng của đoạn dựng, bỏ qua Out. **From Bin** dùng một file hoặc subclip đang chọn trong Project. Có thể giữ **Alt** khi kéo từ Source hoặc Project lên clip để thay trực tiếp.
- **From Source Monitor, Match Frame** căn frame đang xem trong Source vào vị trí playhead trên Timeline. Có thể giữ **Alt+Shift** khi kéo từ Source. Ví dụ clip nằm từ giây 3 đến 6, playhead ở giây 4 và Source ở giây 3 thì đoạn thay ở tốc độ thường lấy từ giây 2 đến 5 của nguồn mới.
- Khi kéo, Linked Selection quyết định có thay cả cặp hay không. Kéo biểu tượng Video Only hoặc Audio Only trong Source để thay riêng hình hoặc tiếng. Menu áp dụng cho các clip được chọn. Giữ điểm cắt, chuyển cảnh, hiệu ứng, keyframe và vị trí clip khác. Ctrl+Z hoàn tác một lần cho cả thao tác. Warp Stabilizer cần phân tích lại khi thay nguồn.
- Áp dụng cho media cùng loại có đủ thời lượng và luồng âm thanh. Nếu thiếu nguồn, khác loại hoặc có track đích bị khóa, toàn bộ lần thay bị từ chối. Không áp dụng cho nest hoặc đồ họa. **Replace Footage** (Ctrl+H) vẫn thay file trên toàn dự án.

## Chỉnh Value và Velocity trong Effect Controls

- Mũi tên trái/phải chỉ sáng và nhận click khi còn keyframe tương ứng trước/sau playhead ở chính hàng đó.
- Mở ▸ bên cạnh đồng hồ. Kéo thanh phân cách dưới từng đồ thị để đổi chiều cao. Esc hủy thao tác kéo.
- Kéo điểm vuông lên/xuống trong **Value** để đổi giá trị, trong **Velocity** để đổi tốc độ. Muốn đổi thời điểm, kéo marker trên hàng phía trên hai đồ thị.
- Chọn keyframe Bézier. Kéo tay nắm tròn trong **Velocity** theo chiều dọc để chỉnh tốc độ, theo chiều ngang để chỉnh **Influence**. Ctrl-kéo để tách hai phía, Ctrl-click tay nắm để nối lại. Số bên trái hiện giá trị tại playhead hoặc tại tay nắm đang kéo.
- Nhấp đúp điểm hoặc tay nắm Velocity để nhập số trong **Keyframe Velocity…**. Có thể nhấp đúp thang Velocity bên trái khi đang ở một keyframe hoặc đã chọn key.

Tham khảo [Adjust effect speed](https://helpx.adobe.com/premiere/desktop/add-video-effects/control-effects-and-transitions-using-keyframes/adjust-effect-speed.html) và [Edit keyframes graphs](https://helpx.adobe.com/premiere/desktop/add-video-effects/control-effects-and-transitions-using-keyframes/edit-keyframes-graphs.html) của Adobe.

## Sao chép keyframe trong Effect Controls

1. Chọn clip, mở Effect Controls (Shift+5). Chọn key hoặc kéo khung qua nhiều dòng thuộc tính rồi nhấn Ctrl+C.
2. Chọn clip đích nếu cần. Bấm thước thời gian **trong Effect Controls** để đặt playhead trong clip. Nhấn Ctrl+V hoặc dùng menu chuột phải trong vùng keyframe. Ở Timeline, Ctrl+C/V vẫn sao chép và dán clip.
3. Key sớm nhất nằm tại playhead. Những key còn lại giữ khoảng cách thời gian, nội suy và tay nắm. Key trùng thời điểm trên cùng thuộc tính được thay thế. Nhóm vừa dán vẫn được chọn, có thể kéo ngay hoặc hoàn tác bằng Ctrl+Z.

Khi dán sang clip khác, hiệu ứng phải có sẵn và khớp loại cùng thứ tự trong số các hiệu ứng cùng loại. Thuộc tính thiếu hoặc track khóa được bỏ qua và báo ở thanh trạng thái. Key vượt điểm Out được giữ nguyên. Bỏ chọn **Pin To Clip** trong menu chuột phải để xem và kéo chúng trở lại clip.

## Sequence Settings và timecode

- Mở **Sequence > Sequence Settings…** hoặc nhấp phải sequence ở Project. Chọn **Timebase** để đặt tốc độ khung hình. **Display Format** chỉ đổi cách đánh số. 29.97 và 59.94 hỗ trợ Drop-Frame và Non Drop-Frame. 23.976 dùng 24000/1001 khung mỗi giây.
- Chọn **Timeline ≡ > Start Time…** hoặc bấm số xanh cạnh **Start Time** trong Settings. Ví dụ nhập `01000000` để bắt đầu ở giờ 1. Clip, marker và thời lượng giữ nguyên. Mỗi sequence lưu mốc riêng.
- Ctrl+nhấp số xanh trên Timeline hoặc Program để chuyển định dạng cho cả hai. Nhấp phải để chọn trực tiếp, kể cả **Frames** và **Feet + Frames**. Source dùng mốc nhúng trong media khi nhập và có định dạng độc lập.
- Ở 29.97 DF, sau `00:00:59;29` là `00:01:00;02`. Phút chia hết cho 10 vẫn bắt đầu ở `;00`. Nhập nhãn bị bỏ qua sẽ giữ ô nhập để sửa. Dùng `+1` để tiến đúng một hình.
- Xuất H.264/HEVC MP4 hoặc ProRes MOV cùng tốc độ sequence sẽ ghi timecode đầu đoạn khi có mốc khác 0, xuất từ In khác 0 hoặc dùng DF. Khi đổi tốc độ xuất, AstroCut không gắn timecode của sequence.

## Render preview trên Timeline

Thanh dưới thước Timeline báo **đỏ** ở đoạn có thể phát không mượt, **vàng** ở đoạn nhẹ chưa render và **xanh lá** khi đã có preview hợp lệ. Rê chuột lên thanh để xem timecode và thời lượng. Đỏ và vàng là ước tính theo hiệu ứng và số lớp hình.

1. Đặt In và Out bằng I và O. Bỏ cả hai mốc để xét toàn sequence.
2. Khi Timeline hoặc Program đang nhận phím, nhấn **Enter** để chạy **Sequence > Render Effects In to Out** (chỉ vùng đỏ). Chọn **Render In to Out** để xử lý cả vùng đỏ và vàng. **Render Selection** chỉ render các khoảng có clip hình được chọn.
3. Mở **Render Details** để xem tốc độ xử lý. **Cancel** giữ các frame hoàn tất. Tắt **Sequence > Play After Rendering** nếu không muốn tự phát sau khi render.
4. Chọn **Delete In to Out Render Files** hoặc **Delete Render Files** trong Sequence để xóa preview của vùng đánh dấu hoặc toàn sequence hiện tại. Xác nhận bằng OK. Media gốc được giữ nguyên.

AstroCut lưu preview video PNG không mất dữ liệu ở kích thước phát (tối đa 960 px cạnh dài, có thể giảm theo Video Previews). Dự án đã lưu dùng thư mục `%LOCALAPPDATA%\AstroCut\Video Previews`. Dự án chưa lưu dùng thư mục tạm. Preview có thể chiếm nhiều dung lượng. Khi thay đổi nội dung hình, đoạn bị ảnh hưởng cần render lại. Khi dừng và khi xuất, AstroCut dựng hình trực tiếp từ nguồn.

## Source Monitor và Program Monitor

- Chọn Source (Shift+2) hoặc Program (Shift+4). Space, J/K/L, ←/→, Shift+←/→, Home/End và Ctrl+Shift+X điều khiển clip nguồn khi Source đang có focus. Ở các panel dựng khác, các phím này điều khiển sequence.
- Nhấp timecode màu xanh để nhập rồi nhấn Enter. Ví dụ ở 30 fps, `0120` là 1 giây 20 khung, `+12` tiến 12 khung, `-5` lùi 5 khung. Esc hủy. Có thể kéo ngang trên số để tua.
- Dùng I/O rồi kéo hai dấu ngoặc ở nửa dưới thước để chỉnh vùng chọn. Chuột phải để đi tới hoặc xóa điểm. Đồng hồ bên phải hiển thị độ dài vùng chọn. Kéo hai đầu thanh bên dưới để zoom thời gian, kéo giữa để cuộn, nhấp đúp để xem toàn bộ.
- Trên hình, lăn chuột để đi từng khung (giữ Shift để đi 5). Ctrl+lăn thay đổi độ phóng đại quanh con trỏ. Kéo bằng nút giữa để di chuyển hình. Menu cờ lê có Zoom to Fit và Safe Margins.
- Nhấn **+** để chọn và kéo sắp xếp các nút trong Button Editor, nhấn OK để lưu riêng từng monitor. Restore Defaults khôi phục bộ nút ban đầu. Khi panel hẹp, các nút bị khuất nằm trong **»**.

## Trim Mode trong Program Monitor

- Nhấp đúp mép nối của hai clip hình hoặc dùng **Sequence → Trim Mode**. **Shift+T** khi Timeline hoặc Program có focus chọn điểm cắt gần playhead nhất trên track hình được target, đang hiện và không khóa.
- Bên trái là khung cuối của clip đi ra, bên phải là khung đầu của clip đi vào. Hai timecode theo nguồn, hai bộ đếm theo số frame thay đổi từ lúc mở. Mỗi bên xem riêng clip trước khi chồng transition.
- Chọn giữa hai hình để **Rolling Edit**, chọn trái hoặc phải để **Ripple Out / Ripple In**. Kéo ngang trên hình hoặc tại mép cắt Timeline. Giữ **Ctrl** ở một bên để trim thường, có thể để lại khoảng trống. Đóng khoảng trống trước khi trở lại Rolling.
- Bấm **−5 / −1 / +1 / +5** để tinh chỉnh. Nút giữa áp dụng Cross Dissolve vào cut chưa có transition rồi thoát. Khi kéo, **Esc** hủy bản xem thử. Thả chuột ghi một bước undo. Bấm **Shift+T**, Esc khi không kéo hoặc click nền Timeline để thoát.
- Linked Selection chỉ chỉnh cạnh trùng thời điểm. Track khóa không dịch theo Ripple. Reverse, Frame Hold, Time Remapping và nguồn offline chưa hỗ trợ chỉnh cạnh.

### Dynamic Trimming

- Trong Trim Mode, chọn trái, giữa hoặc phải để chỉ định cạnh chỉnh. **J** tua lùi và **L** tua tới. Nhấn liên tiếp cùng phím để tăng tốc đến 8×. Hình và bộ đếm cập nhật trong khi tua. **K** chốt một bước undo, **Esc** bỏ bản nháp. Tới giới hạn media, AstroCut dừng và chốt phần hợp lệ.
- **Space** hoặc Play khi đang dừng để xem lặp quanh điểm cắt bằng đường phát có âm thanh. Bấm lại để về hai hình. Nút **…** mở Trim Playback, cho đặt Pre-roll và Post-roll theo giây, mặc định 2 giây mỗi phía. Tua chỉnh J/L chỉ xem hình.
- Trên Timeline, kéo thân clip với **Y (Slip)** để đổi phần nguồn được dùng. Hai hình lớn là In/Out của clip, hai hình nhỏ là cạnh hai clip kề. Với **U (Slide)**, clip dịch trên Timeline, hai hình lớn hiển thị cạnh kề đang thay đổi. **Gap** cho biết không có clip sát cạnh đó. Thả chuột để chốt hoặc nhấn Esc để khôi phục. Clip chỉ có tiếng không mở bốn hình.

Tham khảo [J/K/L](https://helpx.adobe.com/premiere/desktop/edit-projects/trim-clips/perform-j-k-l-dynamic-trimming-in-trim-mode.html) và [Slip](https://helpx.adobe.com/premiere/desktop/edit-projects/trim-clips/perform-slip-edits.html) của Adobe.

Tham khảo [Trim Mode của Adobe](https://helpx.adobe.com/premiere/desktop/edit-projects/trim-clips/about-trim-mode.html).

## Chỉnh trực tiếp trên Timeline

- Dùng Selection (V) để kéo clip. Kéo bình thường ghi đè vùng đích. Giữ Ctrl khi thả để chèn và đẩy phần sau trên các track đích cùng những track bật Sync Lock. Vị trí cũ để trống. Esc khi kéo hủy thao tác.
- Shift+click thêm hoặc bỏ clip khỏi nhóm chọn. Alt+click chọn riêng phần hình hoặc tiếng. Giữ Shift khi bấm nút khóa, đồng bộ, chọn track đích, ẩn hình, mute hoặc solo để áp dụng cùng trạng thái cho các track cùng loại.
- Alt+cuộn trên đầu track để chỉnh chiều cao. Giữ thêm Shift để chỉnh cả nhóm cùng loại. Có thể giữ Shift khi kéo đường chia chiều cao.
- Đặt transition hình ở điểm cắt giữa hai clip liền nhau. Bấm khối transition để mở thông số trong Effect Controls. Kéo hai mép để thay đổi thời lượng, kéo phần giữa để đổi vị trí so với điểm cắt. Nhấp đúp để nhập số khung hình. Nhấp phải để chọn Start at Cut, Center at Cut hoặc End at Cut. Nhấn Delete để xóa riêng transition. Sọc đỏ báo thiếu hình nguồn và phải lặp khung hình.
- Bấm hoặc kéo trên sơ đồ A/B để xem trước. Transition ở một đầu clip và fade âm thanh bám vào mép clip. Chỉnh Fade In và Fade Out độc lập. Muốn trim clip ngay bên dưới transition, hãy kéo mép ở hàng tên clip.

## Xuất

- **File > Batch Export** chọn các sequence, định dạng và thư mục. Mỗi mục dùng kích thước và tốc độ khung hình của sequence, xuất toàn bộ thời lượng. Các tên trùng được đánh số. **Retry** trong Export Queue thử lại bản chụp lúc xếp hàng. Nếu sửa dự án, hãy xếp hàng lại từ bản mới.
- **Export Settings > Preflight** báo font, LUT hoặc nguồn thiếu. **Scan Video and Audio** kiểm từng khung ở cạnh dài tối đa 320 px, khoảng trống, chồng clip cùng track, clip hình tắt, khung đen, khoảng lặng từ 1 giây, loudness và true peak trước mã hóa. Đây là cảnh báo để xem lại. QC sau xuất kiểm tra file thực tế.
- **File > Media Cache and Proxies** hiển thị dung lượng preview của sequence và proxy dự án. Chọn video để tạo, gắn hoặc ngắt proxy. Detach giữ file trên đĩa. Delete Render Files chỉ dọn preview của sequence hiện tại.

Các định dạng hỗ trợ: MP4 H.264, MP4 H.265/HEVC, MOV ProRes 422 HQ, GIF, MP3, WAV.

- Preset sẵn cho YouTube 1080p/4K/720p, Shorts/TikTok (khung dọc) và khung vuông.
- Xuất được toàn bộ timeline hoặc chỉ vùng In–Out.
- Tăng tốc bằng NVENC, Quick Sync hoặc AMF nếu máy và bản FFmpeg hỗ trợ.
- Có thể chuẩn hóa âm lượng về −14 LUFS và xuất kèm file `.srt`.

Ngoài ra, menu **Tệp → Sao chép chương YouTube** tạo danh sách mốc thời gian từ các marker, sẵn để dán vào phần mô tả video.

### Kiểm tra file sau khi xuất

Trong **Ctrl+M**, tùy chọn **Check output after export** bật sẵn. AstroCut kiểm tra file trước khi chạy job tiếp theo. Bạn vẫn có thể dựng trong lúc chờ. Để bỏ qua bước này, tắt tùy chọn hoặc bấm **Stop QC** trong hàng đợi. Có thể bấm **Run QC** sau đó.

Trong **Export Queue**, bấm **QC Passed**, **QC Warning** hoặc **QC Failed** để xem thông số yêu cầu và kết quả đo. Báo cáo đối chiếu thời lượng, số luồng hình/tiếng, codec, kích thước, tốc độ khung hình (trừ GIF), tần số lấy mẫu và số kênh. Với file có tiếng, AstroCut đọc toàn bộ âm thanh, cảnh báo khi tín hiệu quá yếu hoặc quá ngắn để đo, true peak đạt 0 dBTP trở lên hoặc âm lượng lệch quá 1 LUFS so với −14 LUFS khi bật chuẩn hóa.

**Copy Report** sao chép bảng. **Recheck** kiểm tra lại file hiện có tại đường dẫn xuất. QC không sửa hoặc xóa file. Báo cáo chỉ giữ trong phiên hiện tại và không phát hiện lỗi hình ảnh từng khung.

## Ghi chú

- Phần xem trước và phần xuất dùng chung một bộ dựng hình, nên video xuất ra giống hệt những gì bạn thấy trong Program.
- Khi phát mà bị giật: hạ chất lượng xem trước xuống 1/2 hoặc 1/4, hoặc tạo proxy rồi bật nút **Proxy**.
- Chương trình tự lưu bản sao `*.autosave.hcproj` mỗi 3 phút (chỉ khi dự án đã được lưu ít nhất một lần).
- Mở được dự án HuyCut 1: tiếng trong video được tự tách thành clip âm thanh liên kết.
