# AstroCut

Read CLAUDE.md and HANDOFF.md first. Follow the project workflow in .claude/skills/astrocut-workflow/SKILL.md.
Use [RTK](.claude/skills/rtk/SKILL.md) for shell work throughout each session.
Use the actual tool identity for commit attribution.

## Quy tắc chủ dự án áp dụng đến khi người dùng thay đổi

Đọc [HANDOFF.md](HANDOFF.md) (trạng thái), [docs/feature-matrix.md](docs/feature-matrix.md) (kiểm kê) và CLAUDE.md trước khi đề xuất thay đổi. Cùng AGENTS.md, hai tài liệu hiện có đầu tiên thay cho PROJECT_STATUS và FEATURE_MATRIX. Không tạo bản quản lý song song. Giữ repo riêng tư, UI tiếng Anh, báo cáo tiếng Việt. Giữ hướng dẫn kỹ thuật hợp lệ. Khi kế hoạch cũ xung đột với chỉ thị mới, theo chỉ thị mới.

- Cố định **Premiere Pro 2021 (15.4)**. Ưu tiên lần lượt chính xác, ổn định, sử dụng hằng ngày, hiệu năng, hoàn thiện tính năng hiện có, giống thao tác 15.4, tính năng mới. Tạm ngừng mở rộng danh mục, kể cả AI và hệ sinh thái. Không đổi chuẩn sang phiên bản mới.
- Giai đoạn 1 chỉ kiểm tra, thử an toàn và báo cáo. Dừng để chủ dự án xác nhận phạm vi trước Stabilization. Phát hiện không cấp quyền sửa. Các roadmap, danh sách và nhắc việc cũ chỉ là lịch sử. Không suy diễn quyền chạy tiếp từ yêu cầu tự chủ cũ.
- A gồm crash, hỏng/mất dữ liệu, không mở được dự án, xuất sai nặng, chức năng cốt lõi tê liệt. B gồm hành vi sai, độ trễ đáng kể, lệch preview/export, thiếu phần thiết yếu trong thao tác cũ. Chỉ đề xuất tối đa 10 vấn đề A/B có bằng chứng. C nhỏ và D tùy chọn chỉ ghi ngắn khi cần. Không chuyển nghi vấn hoặc UNVERIFIED thành công việc.
- **IF IT WORKS, PRESERVE IT.** Trước khi làm, tra thao tác, registry, mã và test. Chỉ ra phần đã tồn tại. Chỉ mở lại khi tái hiện lỗi, có regression, đo được nút thắt, có phụ thuộc bắt buộc hoặc người dùng yêu cầu. Ưu tiên sửa cục bộ. Muốn viết lại phải nêu vấn đề, bằng chứng, vì sao sửa nhỏ không đủ, lợi ích, rủi ro, chi phí và phạm vi. Chờ phê duyệt trước thay đổi lớn.
- Chốt trước mục tiêu người dùng, giới hạn, phép thử, kết quả trước/sau và điểm dừng. Đo đúng tình huống lỗi trước tối ưu, xác định nút thắt, tách thời gian thành phần khỏi đầu cuối. So cùng dữ liệu và điều kiện, giữ cả lượt kém, kiểm chất lượng và hồi quy. Dừng khi đạt. Không chạy lại chỉ để làm đẹp số.
- **Definition of Done** theo phạm vi đã chốt. Có xử lý thật, dùng được bằng đường dự kiến, hành vi chính đúng, không còn lỗi nghiêm trọng đã biết trong phạm vi, đạt đích hiệu năng đã thống nhất. Kiểm phối hợp, lưu/mở, hoàn tác/làm lại, xem/xuất khi liên quan. Không có hồi quy trong phạm vi đã thử và có bằng chứng nghiệm thu. Đạt thì đóng. Chỉ xét lại tiêu chí giữa chừng khi lỗi thực làm mất giá trị kết quả.
- Không tự sinh chuỗi mốc, chia vụn việc hay dùng hết dãy số. Không tạo mốc chỉ để đo, đổi tên, cập nhật tài liệu hoặc đóng gói trừ bàn giao được yêu cầu riêng. Không sửa lịch sử. Khi được duyệt, tự chủ đúng các mục được duyệt, ghi ngắn phát hiện khác, chỉ xử lý phụ thuộc bắt buộc tối thiểu và giải trình. Xong thì dừng.
- Chỉ cập nhật phần thay đổi hoặc có chứng cứ mới theo phương pháp ở đầu ma trận. Không chấm lại từ đầu, hạ kết quả thiếu căn cứ, tự ước lượng phần trăm hoặc dự báo theo số milestone.
