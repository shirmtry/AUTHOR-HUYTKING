# AUTHOR-HUYTKING

Agent Windows native nhận diện cử chỉ chuột, dự đoán hành động, thực thi và lưu bằng chứng đối chiếu. Dự án cố định tại `D:\AUTHOR-HUYTKING`. Code, Python portable, venv, cache, ảnh, log và Git đều được cấu hình lưu trong thư mục này.

Trạng thái thực tế: bộ nhận diện và điều khiển Win32 đã được kiểm tra trên cửa sổ riêng. Đây là nguyên mẫu có phạm vi thực thi giới hạn. Kết quả thử nghiệm không chứng minh dự đoán đúng ý định người dùng hoặc hoạt động đúng trên mọi ứng dụng Windows.

## Chạy bằng Windows PowerShell

Máy hiện tại đã có Python portable, Git, GitHub CLI và venv trên D:. Mở PowerShell rồi chạy:

```powershell
Set-Location -LiteralPath D:\AUTHOR-HUYTKING
. .\tools\env.ps1
.\tools\start.ps1
```

Agent nghe chuột toàn cục và chỉ thực thi trong cửa sổ `AUTHOR-HUYTKING Verification` thuộc tiến trình kiểm chứng. Chạy cửa sổ thử nghiệm để quan sát thao tác:

```powershell
.\tools\start.ps1 -Sandbox
```

Nếu agent đã chạy ở chế độ nền, dừng bằng lệnh bên dưới rồi chạy lại với `-Sandbox`. Bật cửa sổ demo là thao tác người dùng chọn; mặc định không mở terminal hệ thống hoặc đóng ứng dụng đang làm việc. Cử chỉ V và vòng tròn dùng panel terminal/command palette trong cửa sổ thử nghiệm.

```powershell
.\tools\stop.ps1
```

Khi sao chép repo sang máy khác, đặt **bản CPython Windows portable đầy đủ** tại `D:\AUTHOR-HUYTKING\tools\python\python.exe`, bản MinGit native tại `tools\git\cmd\git.exe` và GitHub CLI native tại `tools\gh\gh.exe`. Gói Python embeddable không cung cấp đủ `venv`. Sau đó chạy:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File D:\AUTHOR-HUYTKING\tools\setup.ps1
```

Setup tạo venv bằng Python trên D: và cài đúng phiên bản trong `requirements.txt` với `--no-cache-dir --target=D:\AUTHOR-HUYTKING\venv\Lib\site-packages`. Không cần Linux, WSL, Git Bash hoặc cài vào hồ sơ người dùng trên C:.

## Kiểm tra kết quả

```powershell
. .\tools\env.ps1
& .\venv\Scripts\python.exe -m auto_agent --self-test
& .\venv\Scripts\python.exe -m auto_agent --verify-desktop
& .\venv\Scripts\python.exe .\tools\verify_live_loop.py
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\tests\test_sync.ps1
& .\venv\Scripts\python.exe -m auto_agent --check-completion
```

`--self-test` kiểm tra nhận diện, lưu mẫu, giới hạn đường dẫn và điều kiện hoàn thành. `--verify-desktop` mở cửa sổ Win32 riêng và chạy chuỗi trace → phân loại → SendInput → đối chiếu bộ đếm sự kiện thực nhận cho 10 cử chỉ. Chuỗi đầu vào là dữ liệu thử nghiệm, kết quả đầu ra được đo trên GUI thật; nguồn học ghi `sandbox_observed`. `--check-completion` trả mã 1 khi còn điều kiện chưa đạt.

Xem `artifacts\desktop_verification.json`, `artifacts\unit_tests.json`, `artifacts\completion.json` và `artifacts\last_cycle.json`. Mỗi chu kỳ in JSON theo cấu trúc prediction/execution/verification/disk_audit và ghi log tiếng Anh tại `logs\agent.log`, `logs\cycles.jsonl`. Cửa sổ đang focus, ảnh màn hình, trace hai giây, file trong dự án, hash và thời điểm push được thu thập qua adapter tương ứng. File đọc phải có đường dẫn tuyệt đối, kích thước, dòng đầu và kỳ vọng nội dung rõ ràng mới được xác nhận CORRECT. Không có bộ kiểm chứng cho ứng dụng ngoài thì kết quả vẫn là WRONG.

## Cử chỉ và học

| Cử chỉ | Hành động |
| --- | --- |
| Ngang nhanh sang phải | Chuyển tab |
| Dọc xuống chậm | Cuộn xuống |
| Hover trên 800 ms | Click |
| Click đơn | Chọn |
| Click đúp | Mở |
| Giữ trái và kéo | Kéo thả |
| Vòng tròn | Command palette |
| Chữ V | Terminal |
| Gạch chéo | Đóng cửa sổ |
| Giữ phải trên 1 giây | Context menu |

`gestures_map.json` lưu ánh xạ. `learned_patterns.json` chỉ thêm bản ghi, tăng weight theo mẫu và nguồn. Click/drag vật lý đã xảy ra không bị phát lại. Mẫu sai tạo `test_cases\TC_<timestamp>_<slug>.json` bằng thao tác tạo độc quyền, giữ nguyên dữ liệu cũ. Khi replay có bằng chứng đạt, chỉ trường `status` của case cũ chuyển thành `pass`; bằng chứng bổ sung nằm trong `test_cases\resolutions.jsonl`. Không tự biến case chưa kiểm chứng thành pass.

`agent_config.json` đặt ngưỡng tin cậy, thời gian lấy mẫu và `sandbox_only`. Nếu tắt giới hạn cửa sổ, SendInput có thể tác động ứng dụng đang focus; agent vẫn không tuyên bố thành công nếu không quan sát được hậu điều kiện. Hiện không có bộ kiểm chứng chung cho ứng dụng ngoài. Không phát lệnh terminal suy đoán và không sửa file người dùng.

## Git và GitHub

Repo giữ đúng tên `AUTHOR-HUYTKING`, nhánh `main`. `tools\repo_session.py` lấy token từ `GH_TOKEN`/`GITHUB_TOKEN` hoặc đúng mục GitHub trong Windows Credential Manager, xác định tài khoản bằng GitHub API, tạo repo private nếu cần rồi chạy bộ đồng bộ. Không in token, không lưu token vào file và không đọc cấu hình đăng nhập trên C:. Đăng nhập GitHub hiện có phải được người dùng cấp sẵn; thiếu quyền thì ghi lỗi và retry, không giả lập push.

```powershell
. .\tools\env.ps1
& .\venv\Scripts\python.exe .\tools\repo_session.py --start-sync
```

`tools\auto_push.ps1` dùng tiến trình PowerShell riêng, tạo commit `--allow-empty` mỗi 30 giây, kể cả đang debug. Worker runspace riêng đẩy từng hash theo thứ tự và retry mỗi 5 giây; lịch commit tiếp tục khi mạng lỗi. Hàng đợi nằm tại `artifacts\push_queue.jsonl`. Mỗi push được xác minh bằng hash remote trước khi ghi thành công tại `artifacts\sync_status.json`. Các commit phụ thuộc vẫn được đẩy riêng từng hash, không gộp lần gọi push. Hook Git, fsmonitor và credential helper dạng shell bị vô hiệu. Script không force-push hoặc tự giải quyết xung đột bằng cách ghi đè remote.

Ảnh màn hình, log, bí mật, công cụ nhị phân, venv và cache được loại khỏi Git bằng `.gitignore`; source, mẫu học và case được version hóa. `logs\push_errors.log` và `push_errors.log` lưu lỗi đồng bộ.

## Giới hạn kiểm toán và điều kiện dừng

Ranh giới đường dẫn kiểm tra drive, đường dẫn tuyệt đối, traversal và reparse point trước khi thao tác. Python audit hook chặn các thao tác file do ứng dụng quản lý nằm ngoài thư mục dự án. Biến HOME/USERPROFILE/APPDATA/TEMP/cache đều trỏ về D:. Đây là kiểm toán I/O do ứng dụng kiểm soát; Windows, PowerShell và DLL hệ thống có thể truy cập ổ hệ điều hành. Cơ chế này **không thể chứng nhận toàn hệ thống không đọc/ghi một byte nào trên C:**.

Ngày 2027-01-01, bước dò chương trình đã tra cứu metadata đường dẫn công cụ có sẵn trên C:. Sự cố được giữ nguyên trong `logs\c_drive_violations.log`, không xóa hoặc đổi thành false. Không chạy các công cụ được tìm thấy trên C:; toàn bộ công cụ dự án đã được đặt trên D:. Vì có sự cố lịch sử này, điều kiện “toàn bộ log đều touched_c_drive=false” chưa đạt và thông điệp hoàn thiện 100% bị chặn.

Bộ kiểm tra chỉ báo hoàn thành khi case đều pass, có bằng chứng quan sát cho đủ cử chỉ, source không còn dấu việc chưa xử lý, README đầy đủ, HEAD thực đã push và lịch sử kiểm toán sạch. Các giả định và giới hạn nằm trong `decision_log.md`.
