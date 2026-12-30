# 火眼金壶 · 项目实施方案

**火眼金壶**是一套基于 YOLO26 与 Django 的智能烟火检测系统。用户可在草地灭火首页登录，进入工作台后使用 **摄像头识别物体** 或 **上传图片或视频检测烟火**，也可查看「我的记录」和「账号设置」。超级管理员从 Django 管理后台管理用户、记录和火灾模型。

七步均已实现。第 5 步使用虚拟摄像头验收。第 6 步启用 [本机管理后台](http://127.0.0.1:8000/admin/)，图片和视频默认使用 `best.pt`、30% 置信度阈值。第 7 步的智能问候默认关闭，可在[账号设置](http://127.0.0.1:8000/dashboard/settings/)开启。

## 模型怎么用

| 功能 | 权重文件 | 用户看到的结果 |
| --- | --- | --- |
| 摄像头通用检测 | `models/yolo26m.pt` | 实时画框，显示模型提供的物体类别和置信度 |
| 图片、视频烟火检测 | 默认 `output/weights/best.pt`，可切换为 `output/weights/last.pt` | 标出烟雾（`0 smoke`）和火焰（`1 fire`），每个框单独显示置信度 |

三份文件都已在本地。`best` 是训练期间验证表现最好的权重，`last` 是最后一轮保存的权重。后台只需记住新任务用哪一份，无需重新训练。摄像头始终用通用模型。

## 分步实施

### 第 1 步　邮箱验证码注册

- [x] 复用 `accounts.User.email`，新注册邮箱去掉首尾空格、统一小写，并增加数据库唯一约束和验证时间 `email_verified_at`。不提供旧账号补绑入口。
- [x] 在草地首页的注册面板增加邮箱和「发送验证码」。填写用户名、邮箱、验证码和两次密码后，在同一事务内核销验证码、创建账号。注册后自动登录并进入工作台。
- [x] 生成 6 位随机数字，绑定注册用途、邮箱和浏览器会话。服务端只缓存带密钥的摘要，5 分钟有效，60 秒后可重发，重发成功后旧码失效。连续错 5 次作废，同一 IP 每个 10 分钟时间段最多请求 10 封。
- [x] 使用 [Django MAILERS](https://docs.djangoproject.com/en/6.1/topics/email/) 和 [QQ 邮箱加密 SMTP](https://indonesia.tencentcloud.com/zh/document/product/1266/71700)。`yolo13` 环境用 `python-dotenv` 读取项目根目录 `.env` 中的 `QQMAIL` 和 `QQMAIL_SMTP`，分别填写完整地址和授权码。修改后重启 Django。缺少配置时保留登录功能，发送接口提示失败。

**验收**　正确验证码能注册并自动登录。错码、过期、跨浏览器提交、重复注册或发送失败都不会创建多余账号。旧账号无需邮箱仍能登录。

**本地运行**　验证码摘要和限流计数使用单进程缓存，重启服务后要重新获取验证码。多进程部署前应改用共享缓存。验证会话复用 MySQL 的 `django_session` 表，无需扩大网站账号的权限。

### 第 2 步　邮箱登录与找回密码

- [x] 在登录面板选择「用户名登录」或「邮箱登录」，即使用户名中包含 `@` 也能区分。邮箱登录要求地址已验证。两种方式都支持记住登录 14 天，共用每个 IP 每 5 分钟 5 次失败的限制。
- [x] 点击「忘记密码？」进入 `/password-reset/`。沿用 [Django 密码重置流程](https://docs.djangoproject.com/en/6.1/topics/auth/default/#django.contrib.auth.views.PasswordResetView)，只向已启用、密码可用且邮箱已验证的账号发送一次性链接，有效期 30 分钟。提交新密码时复查账号状态和链接，成功后用新密码重新登录。
- [x] 同一邮箱 60 秒内最多申请一次，同一 IP 每个 10 分钟时间段最多申请 10 次。发信在后台执行。无论邮箱是否存在，页面都提示「如果该邮箱符合条件，你将收到重置邮件」，减少[通过找回密码猜测注册信息](https://cheatsheetseries.owasp.org/cheatsheets/Forgot_Password_Cheat_Sheet.html)的风险。

**本地测试**　用经过邮箱验证的新账号操作。邮件链接默认指向 `http://127.0.0.1:8000`，需在运行 Django 的电脑上打开。换端口时，在 `.env` 中设置完整的 `YOLOSYS_SITE_URL` 并重启 Django。远程部署需配置可信的 HTTPS 站点及对应的 Django 允许主机。重置链接的站点地址取自配置，不随请求头改变。

**验收**　两种登录方式指向同一个账号。重置后旧密码、旧会话和用过的链接失效。未验证或被封禁的账号收不到重置邮件。没有验证邮箱的旧账号仍使用用户名登录。

### 第 3 步　工作台、图片检测和个人记录

- [x] 新建 `detection` 应用。登录、注册和首页「进入系统」都指向 `/dashboard/`，保留 `/streamTest` 作为登录后可用的测试页。
- [x] 工作台支持点击选择或拖放单张 JPG、PNG。服务器检查实际格式、图片完整性、10 MB 大小和 1600 万像素上限。原始文件名仅供显示。
- [x] 默认与[七张照片的测试脚本](临时测试/PhotoTest.py)使用相同的 `best.pt`、`imgsz=640`、`conf=0.30`。首次检测加载模型，后续复用，单机 CPU 串行推理。根据 [YOLO 检测结果](https://docs.ultralytics.com/modes/predict/#boxes)在标框图和明细中对应显示编号、类别和置信度。无目标和处理失败分开显示。
- [x] `DetectionRecord` 保存用户、任务类型、起止时间、状态、权重文件名及 SHA-256、阈值、结果摘要、私有文件位置和逐框数据。框坐标以像素为单位，从左上角到右下角。「我的记录」位于 `/dashboard/records/`，按时间倒序，每页 8 条，支持类型和状态筛选。
- [x] 记录归属取自登录会话。列表、详情、文件预览和下载均[逐次检查权限](https://cheatsheetseries.owasp.org/cheatsheets/Insecure_Direct_Object_Reference_Prevention_Cheat_Sheet.html)。图片结果为重新编码的标框 JPEG，随机命名，存放在[静态目录之外](https://cheatsheetseries.owasp.org/cheatsheets/File_Upload_Cheat_Sheet.html)的 `private/results/`，已排除 Git 跟踪。

**验收**　7 张样图均与脚本输出一致。`1.jpg` 实为 WebP，测试时在内存中无损转成 PNG，原文件未动。浏览器上传这张图前需先另存为 PNG。已验证无目标图、损坏图片、账号隔离及退出后的访问限制。

**本地运行**　图片与短视频共用第 4 步的检测进程。检测过程不调用邮箱或 DeepSeek。

### 第 4 步　短视频检测

- [x] 支持 MP4，最大 50 MB、60 秒、1920 × 1080，支持竖屏。服务器检查容器、时长、分辨率并试解码首帧。
- [x] 图片与视频按提交时间排队，每个账号最多同时有 3 个排队或处理中的任务。网页每 2 秒查询进度，离开后可在「我的记录」查看结果。进程重启后，超过 3 分钟未更新的处理中任务会标记为「已中断」，用户可在标记后 1 小时内重新排队。
- [x] 按[播放时间](https://pyav.org/docs/stable/api/time.html)每秒抽检 3 帧，输出 H.264 静音标框视频。点击命中时间可[跳转播放位置](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Range_requests)，并查看每个框的类别和置信度。抽帧可能漏过短暂目标，同一火焰连续出现会产生多个命中时间点。
- [x] 上传原件暂存于 `private/results/.jobs/`，任务完成、失败或超过重试期限后删除。标注文件保留 7 天，含检测明细的记录保留 30 天。检测进程在任务间隔约每分钟清理一次，提交时预留 256 MB 可用空间。
- [x] 使用网站账号 `yolosys_app` 在本机 MySQL 验证任务进度更新和中断重试。模拟任务完成后第 8 天，标注文件已清理，明细仍可查。模拟第 32 天，过期记录已删除。

**本地运行**　在 `yolo13` 环境中运行 `python manage.py runserver`，会自动启动一个检测进程。此环境已安装 `av==19.1.0`、`filelock` 和 `psutil`。使用其他方式启动 Django 时，另开终端执行 `python manage.py detection_worker`。单机只需一个检测进程。

**数据库**　已应用 `detection.0002_video_queue`。网站和检测进程使用 `app.ini`。本机已完成下列授权，无需重复执行。新增的删除权限仅限检测记录表，不涉及用户表。

```sql
GRANT UPDATE (progress, updated_at, attempt), DELETE
ON yolosys.detection_detectionrecord TO 'yolosys_app'@'127.0.0.1';
```

**验收**　用 `临时测试/photo/2.jpg` 生成两秒测试片，先显示一秒纯色，再显示一秒照片。`best.pt` 抽检 6 帧，后 3 帧检出火焰。通过 Edge 在本机网站连续提交视频和图片，确认后台依次完成、记录自动刷新、按命中时间跳转、视频可下载、退出后私有地址失效。另有自动化测试覆盖超限、损坏、中断、重试、账号隔离和过期清理。

### 第 5 步　摄像头通用物体检测

- [x] 登录后选择「摄像头」进入 `/dashboard/camera/`。点击「开启摄像头」才通过 [getUserMedia](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia) 请求视频权限。页面说明画面会发送给本项目服务器，不请求麦克风。拒绝授权或找不到设备时显示原因，不生成记录。
- [x] 浏览器本地预览，每秒最多发送 2 张 JPEG，长边不超过 640 像素。上一帧返回后才发送下一帧。服务端使用 `models/yolo26m.pt`、`imgsz=512`、`conf=0.30` 识别 80 类常见物体，返回[相对坐标](https://docs.ultralytics.com/modes/predict/#boxes)、中文类别和置信度。画面上的编号与右侧列表对应。
- [x] 摄像头和上传检测共用跨进程锁，CPU 同时只执行一个推理任务。占用期间保留预览、提示等待并跳过当前帧，空闲后自动恢复。每个账号同时最多开启一次摄像头识别。
- [x] 点击停止、切到后台、离开页面、退出登录或[设备断开、权限撤销](https://developer.mozilla.org/en-US/docs/Web/API/MediaStreamTrack/ended_event)时释放摄像头。离开页面时通过 [sendBeacon](https://developer.mozilla.org/en-US/docs/Web/API/Navigator/sendBeacon) 通知服务端。超过 30 秒未收到画面，后台清理或下次查询时按最后收到画面的时间结算。
- [x] 一次开启只生成一条个人记录，保留 30 天。复用 `DetectionRecord` 的起止时间、模型版本和 `boxes` 字段，后者仅存类别和各类最高置信度。摄像头画面、逐帧坐标和录像不落盘。无需改表或追加 MySQL 权限。

**本地运行**　在 `yolo13` 环境执行 `python manage.py runserver`，访问 [本机工作台](http://127.0.0.1:8000/dashboard/)。首次使用需等待模型加载。其他设备访问时使用 HTTPS，并配置相应的 Django 允许主机。

**验收**　Edge 虚拟摄像头播放本机 Ultralytics 自带的公交车样图，真实模型检出 4 个人和 1 辆公交车，历史摘要保留 2 类。已验证拒绝授权、上传任务占用 CPU 时预览和自动恢复、设备断开、离开页面、退出登录、重复停止和超时清理。MySQL 读写使用网站账号验证，测试事务已回滚。未开启实体摄像头，硬件指示灯未实测。

### 第 6 步　超级管理员后台

- [x] 使用单独的 `admin` 账号登录 [Django 管理后台](http://127.0.0.1:8000/admin/)，也可从工作台右上角进入。服务端要求账号已启用，具有员工和超级管理员权限。后台与首页共用登录失败次数限制，修改操作使用带 CSRF 保护的 POST 请求。
- [x] **查看记录**　从「用户管理」点击「查看记录」，或在「检测记录」按用户、北京时间日期、类型和状态筛选。点击文件名查看检测详情，图片和视频沿用原保留期限。摄像头仅提供摘要。普通用户仍只能访问自己的记录。
- [x] **封禁与解封**　在「用户管理」选择普通用户，填写原因并确认。更新 `is_active` 和 `session_version`，旧会话在下一次请求时失效，解封后须重新登录。封禁会结束摄像头识别，取消未完成的上传任务，已完成的记录保留。超级管理员账号受保护。操作日志保存时间、管理员、对象和原因。
- [x] **切换模型**　在「火灾模型」选择 `best.pt` 或 `last.pt`，点击「验证并应用」。先试加载并核对检测任务和两类标签，成功后在同一事务中保存配置和操作日志。失败保留原选择。每个任务在提交时固定权重文件名和 SHA-256，切换只影响后续新上传。若手动替换了权重文件，需在后台重新验证，旧任务检测到文件版本不符时会停止并提示重新提交。
- [x] **调整置信度阈值**　在[火灾模型](http://127.0.0.1:8000/admin/detection/firemodel/)选择 23%～35% 的整数百分比（默认 30%），点击「验证并应用」。两个火灾模型共用此设置。单独调整阈值无需重新加载模型。工作台显示当前设置，图片和视频按提交时的阈值处理，重试与历史记录沿用原值。摄像头维持 30%。操作日志记录新旧阈值。

**数据库**　已应用 `accounts.0003_session_version`、`detection.0003_fire_model` 和 `detection.0004_fire_threshold`。全局选择保存在 `detection_firemodel`，其中 `threshold_percent` 的取值由数据库约束限制为 23 到 35。操作日志复用 [Django 的 LogEntry](https://docs.djangoproject.com/en/6.1/ref/contrib/admin/#logentry-objects)。本机已完成以下授权，无需重复执行。

```sql
GRANT UPDATE (is_active, session_version) ON yolosys.accounts_user TO 'yolosys_app'@'127.0.0.1';
GRANT SELECT, UPDATE (code, sha256, threshold_percent) ON yolosys.detection_firemodel TO 'yolosys_app'@'127.0.0.1';
GRANT SELECT, INSERT ON yolosys.django_admin_log TO 'yolosys_app'@'127.0.0.1';
GRANT SELECT ON yolosys.django_content_type TO 'yolosys_app'@'127.0.0.1';
```

**验收**　用临时管理员和两个普通账号复测权限。两个已登录的会话均在封禁后失效，包括解封后才再次访问的会话。用真实权重处理同一张样图，切换前提交的 A 使用 `best.pt`，切换后提交的 B 使用 `last.pt`，均检出一处火焰。独立进程能读取切换结果，运行中和中断后重试的任务保持原模型，摄像头仍用 `yolo26m.pt`。本机 MySQL 验收事务已回滚。

### 第 7 步　DeepSeek 每日首次登录问候

- [x] 在工作台右上角「账号设置」开启或关闭智能问候。仅已验证邮箱可开启，默认关闭，从次日起生效，不影响验证码和找回密码邮件。
- [x] 使用 Django 的登录成功信号，按北京时间（`Asia/Shanghai`）登记首次登录，保留项目 UTC 时间设置。注册自动登录也会登记，刷新和沿用已有会话不会触发。每个用户每天只有一条记录，未订阅时记为跳过。
- [x] 登录事务提交后由独立线程调用 [DeepSeek Flash](https://api-docs.deepseek.com/quick_start/pricing/)。仅提供星期、时段和距上次问候的天数，请模型尽量避开凌晨、深夜及连续多日问候。按 [JSON 格式](https://api-docs.deepseek.com/guides/json_mode/)返回决定和短句。用户名、邮箱、验证码和检测内容均不提供给模型。
- [x] 仅接受八十字以内的单行中文问候，拒绝链接和 HTML。发信前复查账号、订阅、邮箱和日期。模型拒绝、配置缺失、响应异常、超时或投递未确认时记录状态，当天不重试。表中不保存问候正文。

**本地运行**　沿用 `.env` 中的 `DEEPSEEK_API_KEY`、`QQMAIL` 和 `QQMAIL_SMTP`。无需另启服务。问候任务在网站进程中执行，进程中断后当天不补发。

**数据库**　已应用 `accounts.0004_daily_greeting`。下列权限在本机已配置。

```sql
GRANT UPDATE (greeting_enabled) ON yolosys.accounts_user TO 'yolosys_app'@'127.0.0.1';
GRANT SELECT, INSERT, UPDATE (status) ON yolosys.accounts_dailygreeting TO 'yolosys_app'@'127.0.0.1';
```

**验收**　使用模拟接口和内存邮箱检查了订阅次日生效、北京时间跨日、重复登录、同意发送、拒绝发送、含链接的正文和超时。未调用真实 DeepSeek 接口或投递邮件。

## 每一步都要检查

- **数据库权限**　当前 `yolosys_app` 在用户表上仅可更新密码、最后登录时间、启用状态、会话版本和智能问候开关。旧账号不保留备份。迁移时临时使用 `migrate.ini`，运行时使用 `app.ini`。按步骤补齐所需字段、业务表和后台日志表权限，用运行账号复测，避免给网站账号直接授予整库管理权。
- **配置与回归**　SMTP 授权码、DeepSeek 密钥和用户文件不进 Git。每步都复测原有登录、退出、记住登录、草地交互和访问限制。普通用户只能看到本人的数据，退出后旧地址不能继续读取私有结果。
- **结果说明**　置信度针对单个检测框。页面避免将分数解释为发生火灾的概率，也不把「未检测到」解释为现场安全。所有容量、帧率和保留期限均为首版建议值，实测后调整。
