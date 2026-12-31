# 火眼金壶
![img.png](img.png)
火眼金壶基于 Django、MySQL 和 YOLO26，支持上传图片和短视频检测烟雾与火焰，也能通过摄像头识别常见物体。在像素草地首页，把鼠标移到火苗上，小水壶就会自动喷水灭火。

## 检测工作台

| 检测方式 | 输入要求 | 检测结果 |
| --- | --- | --- |
| 图片 | JPG、PNG，最大 10 MB、1600 万像素 | 标出烟雾和火焰的位置，逐框显示类别和置信度，可下载标框图 |
| 短视频 | MP4，最大 50 MB、60 秒、1080p | 每秒抽检 3 帧，点击命中时间跳转回看，可下载静音标框视频 |
| 摄像头 | 浏览器授权后开启 | 实时识别 80 类常见物体，仅保存类别和各类最高置信度等摘要，不保存画面 |

上传后可离开页面，稍后在「我的记录」按类型或状态筛选任务。标框文件保留 7 天，检测记录保留 30 天。视频抽帧可能漏掉短暂目标，未检出烟火不能排除现场风险。

## 账号与管理

- **注册与登录**　邮箱验证码注册，支持用户名或邮箱登录、记住登录 14 天和邮件找回密码。普通用户只能查看自己的检测记录。
- **智能问候**　在「账号设置」中自愿开启。从次日起，每天首次登录时由 DeepSeek 判断是否发送问候邮件，按北京时间每天最多一封。
- **超级管理员**　可按用户、日期、类型和状态筛选全部记录，封禁或解封普通账号。封禁会使旧会话失效，并取消未完成的检测。
- **检测设置**　管理员可切换 `best.pt` 和 `last.pt`，将烟火检测置信度阈值设为 23%～35%（默认 30%）。调整只影响新上传的任务。账号管理和检测设置的变更均记入操作日志。

## Docker 一键启动

安装支持 Linux 容器的 Docker Desktop，或安装 Docker Engine 和 Compose。Windows 用户可双击 `start.bat`，也可在项目根目录执行下面的命令。

```sh
docker compose up -d --build --wait
```

打开 [火眼金壶](http://localhost:8080/) 或 [管理后台](http://localhost:8080/admin/)。首次构建会下载 CPU 版 PyTorch 等依赖，并自动初始化 MySQL、执行迁移和启动检测进程。

- **首次登录**　Docker 版使用独立的空数据库。Windows 启动脚本会提示创建管理员，也可以运行 `docker compose exec web python manage.py createsuperuser` 手动创建。管理员能直接从首页登录，无需邮件验证码。
- **可选配置**　参考 [.env.example](.env.example) 在根目录填写 `.env`。注册和找回密码需要 `QQMAIL`、`QQMAIL_SMTP`，智能问候另需 `DEEPSEEK_API_KEY`。端口可用 `YOLOSYS_PORT` 调整。修改后重新运行启动命令。
- **停止与重启**　`docker compose down` 停止服务，`docker compose up -d` 再次启动。账号、密钥和检测文件保存在 Docker 数据卷中，`down -v` 会删除这些数据。

默认只允许本机访问。远程使用摄像头时需配置 HTTPS，并将 `YOLOSYS_SITE_URL` 设为实际站点根地址。

## 本地开发

开发环境为 Python 3.13、Django 6.1 和 MySQL 8.4。仓库已包含摄像头模型 `models/yolo26m.pt` 和 `output/weights/` 下的两份烟火检测权重，无需另行下载。

1. 创建 MySQL 数据库 `yolosys`，在 `%LOCALAPPDATA%\YOLOSYS\app.ini` 的 `[client]` 段配置连接信息。
2. 在项目根目录的 `.env` 中配置发信邮箱 `QQMAIL` 和 SMTP 授权码 `QQMAIL_SMTP`。智能问候另需 `DEEPSEEK_API_KEY`，默认关闭。
3. 在项目根目录执行以下命令。已有 `yolo13` 环境且已完成迁移时，只需激活环境并执行最后一行。

```powershell
python -m pip install Django==6.1.4 mysqlclient ultralytics av Pillow filelock psutil python-dotenv requests
python manage.py migrate
python manage.py runserver
```

打开[首页](http://127.0.0.1:8000/)或[管理后台](http://127.0.0.1:8000/admin/)。开发服务器会自动启动检测进程。
