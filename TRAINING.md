# 火眼金壶 · 在 Kaggle 上训练 YOLO26m 烟火检测模型

本项目用 [D-Fire](https://github.com/gaia-solutions-on-demand/DFireDataset) 的原始矩形框微调 `yolo26m.pt`。检测结果包含类别、置信度和框的位置。类别顺序固定为 `0 = smoke`（烟雾）、`1 = fire`（火焰）。

## 第一次训练

1. 在 [Kaggle](https://www.kaggle.com/code) 新建 Notebook，导入 [train_fire_kaggle.ipynb](train_fire_kaggle.ipynb)。
2. 在 **Add Input** 添加你已上传的 **DFireYOLO**。如果从该数据集页面创建 Notebook，右侧 Input 中已有它就可以直接继续。只挂载一份 D-Fire 数据集。
3. 在 **Settings** 开启 Internet，在 **Accelerator** 中选择 GPU。有 **T4 × 2** 时优先选双卡，只有一张 GPU 也能运行。
4. 可以把本地 `models/yolo26m.pt` 作为 Input 添加。省略这一步时，Notebook 会自动下载同版[官方权重](https://github.com/ultralytics/assets/releases/tag/v8.4.0)。两种方式都会校验文件与项目中的原始权重一致。
5. 保持 `MODE = "train"`、`CHECKPOINT = None`，从头运行。需要后台运行并保存输出时，使用 **Save Version → Save & Run All**。该操作会从头执行代码，避免与交互式训练重复启动。

## 数据和参数

Notebook 优先读取 `D-Fire/clean.yaml` 和同目录下的 `train.txt`、`val.txt`、`test.txt`，直接使用已筛选的原图和标签。若只挂载[公开版 D-Fire](https://www.kaggle.com/datasets/sayedgamal99/smoke-fire-detection-yolo)，则并行检查图片和标注，显示进度并生成临时清单。两种方式都保留空标签背景图，无需复制整套数据。

| 划分 | 原始图片 | 通过检查 | 用途 |
| --- | ---: | ---: | --- |
| train | 14,122 | 13,875 | 更新模型参数 |
| val | 3,099 | 3,039 | 每轮验证、选择最佳权重 |
| test | 4,306 | 4,232 | 选定模型后评估一次 |

| 参数 | 默认值 | 作用 |
| --- | --- | --- |
| `EPOCHS` / `patience` | 80 / 15 | 最多训练 80 轮，验证指标连续 15 轮未提高时早停 |
| `IMGSZ` | 640 | 训练和评估使用相同的输入尺寸 |
| `PER_GPU` | 8 | 每张卡的批量，双卡总批量 16。显存不足先降至 4 |
| `optimizer` / `lr0` | AdamW / 0.001 | 全模型微调，前 3 轮预热，按余弦曲线调整学习率 |
| `amp` | True | 使用自动混合精度降低显存占用 |
| `save_period` | 5 | 每轮更新 `last.pt`，每隔 5 轮额外保存检查点 |

## 中断后继续

若在“准备 D-Fire”步骤遇到 `KeyboardInterrupt`，这次运行尚未开始训练。保持 `MODE = "train"`，确认 Kaggle 里的代码已更新，再运行数据准备、加载权重和训练单元。内核重启后需要从头运行。训练开始时，Ultralytics 仍会扫描标签，日志中的 `Scanning` 表示正在检查数据。

输出目录是 `/kaggle/working/dfire26m_detect/`。留意会话剩余时间，提前保存或下载训练输出。跨会话时，将之前保存的输出添加为 Input，同时保留 D-Fire。建议保留 `weights/` 和 `results.csv` 的相对位置。

将参数单元改成下面的设置，从头运行。跨会话时，将 `CHECKPOINT` 换成 Kaggle 文件面板中复制的实际路径。同一会话内保留 `None` 即可使用当前输出目录中的 `last.pt`。

```python
MODE = "resume"
CHECKPOINT = "/kaggle/input/上次输出/dfire26m_detect/weights/last.pt"
```

续训需要带优化器状态的检查点。正常结束或早停后，`last.pt` 可能已移除优化器状态。详见 [Ultralytics 续训说明](https://docs.ultralytics.com/modes/train/)。

## 最终测试和 Django 使用

先看 `results.csv` 和验证集预测图，分别检查烟雾、火焰的误报和漏检。选定模型后，使用以下设置从头运行，跳过训练，仅评估测试集。跨会话时，将 `CHECKPOINT` 改为对应 `best.pt` 的实际路径。

```python
MODE = "test"
CHECKPOINT = None
```

记录两类的精确率、召回率、mAP50 和 mAP50-95。后者同时考查多种框重合度要求下的检测表现。测试结果保存在 `/kaggle/working/dfire_test/`。

从 Output 下载 `dfire26m_detect/weights/best.pt`，在本地另存为 `models/dfire26m.pt`，保留预训练文件。下面的 Django 示例在模块加载时初始化一次模型，随后按图片路径预测。

```python
from django.conf import settings
from ultralytics import YOLO

model = YOLO(settings.BASE_DIR / "models" / "dfire26m.pt")


def detect(image_path):
    result = model.predict(image_path, device="cpu", conf=0.25, verbose=False)[0]
    return result.boxes.data.tolist()  # 每行依次为 x1、y1、x2、y2、置信度、类别编号
```
