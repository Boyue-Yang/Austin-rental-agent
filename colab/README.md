# 在 Colab 上训练 DeBERTa

这个文件夹有两样东西：

- `make_colab_bundle.sh`：在 Mac 上运行，把训练要用的代码和数据打成一个 zip。
- `train_deberta_colab.ipynb`：在 Colab 里打开，从上往下运行。

## 步骤

1. 等 Haiku 把训练池标完，确认 `data/processed/labels/llm_train_v1.jsonl` 已经生成。
2. 在 Mac 终端里，进入 `Austin_housing` 文件夹，运行：
   ```
   bash colab/make_colab_bundle.sh
   ```
   会生成 `colab/austin_colab_bundle.zip`。zip 里只有 `src/`、`requirements.txt` 和训练数据，不含 `.env` 和数据库。
3. 在 Google Drive 的 My Drive 里建一个文件夹 `austin_rental`，把 zip 拖进去。
4. 打开 colab.research.google.com，选 **上传**，上传 `train_deberta_colab.ipynb`。
5. 菜单 **代码执行程序 → 更改运行时类型**，选 GPU（有 Pro 就选 L4，没有就选 T4）。
6. 从上往下逐个运行。第 4 步是试跑，第 5 步是正式训练。

模型会直接存进 Drive 的 `austin_rental/models/review_classifier_v1/`。训练完下载 `review_classifier_v1.zip`，解压到 Mac 项目的 `models/review_classifier_v1/`。之后在 Mac 上跑 test 评估（`evaluate.py --final`）和 48k 条预测。

想在标注完成前先试试 Colab 能不能跑，可以用 `bash colab/make_colab_bundle.sh --fake-only` 打包，只跑第 1–4 步。
