"""用本地 CPU 在 D-Fire 独立测试集上评估 best.pt。"""

import csv
from pathlib import Path

from ultralytics import YOLO

ROOT = Path(__file__).resolve().parent
WEIGHTS = ROOT / "output" / "weights" / "best.pt"
DATA = ROOT / "dataset" / "D-Fire" / "clean.yaml"


def main():
    model = YOLO(WEIGHTS)
    metrics = model.val(
        data=str(DATA),
        split="test",  # 使用 clean.yaml 中的 test.txt，不使用训练时的验证集
        imgsz=640,
        device="cpu",
        batch=4,
        workers=0,
        conf=0.001,  # 保留低分预测，供评估时计算完整的 PR 曲线
        plots=True,
        project=str(ROOT / "runs"),
        name="dfire_test",
    )

    # 将总体和各类别的指标保存在评估图旁边。
    report = metrics.save_dir / "metrics.csv"
    with report.open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.writer(file)
        writer.writerow(["class", "precision", "recall", "mAP50", "mAP50-95"])
        writer.writerow(["all", *metrics.mean_results()])
        for i, class_id in enumerate(metrics.ap_class_index):
            writer.writerow([metrics.names[class_id], *metrics.class_result(i)])
    print("测试结果保存到", report)


if __name__ == "__main__":
    main()
