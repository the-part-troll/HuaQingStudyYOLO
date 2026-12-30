# 火眼金壶

基于 Django、MySQL 和 YOLO26 的目标检测系统。登录前，把鼠标移到像素草地的火苗上，还能用小水壶灭火。

| 检测方式 | 功能 | 模型权重 |
| --- | --- | --- |
| 上传 JPG、PNG 或 MP4 | 检测烟雾和火焰，显示目标框、类别和置信度 | `output/weights/best.pt` 或 `last.pt` |
| 开启摄像头 | 实时识别常见物体，仅保存识别摘要 | `models/yolo26m.pt` |

用户可通过邮箱注册、找回密码、查看个人检测记录，也可订阅 DeepSeek 智能问候。管理员可查看全部记录、封禁或解封账号、切换烟火模型，并将置信度阈值设为 23%～35%。

## 本地运行

开发环境为 Python 3.13、Django 6.1 和 MySQL 8.4。模型权重未纳入 Git，需按上表放置。

1. 创建 MySQL 数据库 `yolosys`，在 `%LOCALAPPDATA%\YOLOSYS\app.ini` 的 `[client]` 段配置连接信息。
2. 在项目根目录的 `.env` 中配置发信邮箱 `QQMAIL` 和 SMTP 授权码 `QQMAIL_SMTP`。智能问候另需 `DEEPSEEK_API_KEY`，默认关闭。
3. 在项目根目录执行以下命令。已有 `yolo13` 环境且已完成迁移时，只需激活环境并执行最后一行。

```powershell
python -m pip install Django==6.1.4 mysqlclient ultralytics av Pillow filelock psutil python-dotenv requests
python manage.py migrate
python manage.py runserver
```

打开[首页](http://127.0.0.1:8000/)或[管理后台](http://127.0.0.1:8000/admin/)。开发服务器会自动启动检测进程。

## 模型训练与评估

在 Kaggle 上用 [训练笔记本](train_fire_kaggle.ipynb) 和 D-Fire 数据集微调模型，用 [ModeTest.py](ModeTest.py) 在本地评估独立测试集。
