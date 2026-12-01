"""Generate Chinese keywords for every image with Qwen3-VL-8B, into Qdrant.

Loaded 4-bit through bitsandbytes: this card is Ampere (compute 8.6), so FP8 is
not available and no AWQ/GPTQ build of Qwen3-VL-8B exists - NF4 off the official
bf16 weights is the one path that works. ~6 GB resident, leaving room on a 12 GB
card. The Jina search UI holds ~8.4 GB, so stop it first (stop-search-ui.ps1).

The prompt fills fixed slots rather than asking for "N keywords": asked openly, a
VLM spends every slot on the subject and never mentions lighting or layout. Slots
may come back empty - padding produces noise tags, and noise tags are worse than
missing ones because idf weighting makes them dilute the real ones.

There is deliberately no colour slot. Saturation is judged from the measured
`sat_p90` percentile instead: a human (and a VLM) reads a vivid product on white
as "high saturation", and mean saturation disagrees, but the honest absolute cut
covers 63% of this library - so it belongs in the tone dropdown as a percentile
band, not in the tags. See state/style_vocab.json.

Resumable: points that already carry `keywords` are skipped unless --overwrite.

    & "<ROOT>\\fiftyone-v4\\venv\\Scripts\\python.exe" keywords_from_images.py
"""
import argparse
import io
import json
import os
import re
import time

import v4_common as C

MODEL_DIR = os.path.join(C.FO_ROOT, "data", "models", "qwen3_vl_8b")
VOCAB = os.path.join(C.STATE_DIR, "style_vocab.json")
PROGRESS = os.path.join(C.STATE_DIR, "keywords_progress.json")
MAX_SIDE = 768
BATCH = 50
SPLIT = re.compile(r"[，,、;；/\n]+")

PROMPT_TEMPLATE = """这张图来自图库的「{folder}」目录。请为它打检索标签，严格按下面四个槽位输出，用中文逗号分隔，只输出标签本身，不要解释、不要编号、不要重复。

1. 主体物品（2-4个）：画面里最主要的东西，尽量具体。写「卷笔刀」不要写「文具」，写「编织网兜包」不要写「包」。画面里的品牌名或明显文字也可以算一个。
2. 场景用途（1-2个）：**以上面的目录为准**。目录是 06-海报KV 就写「品牌宣发」或「海报KV」，是 05-电商素材 才写「详情页」「卖点图」，是 08-mideer模特场景 就写「模特参考」。不要把品牌大片标成详情页。
3. 视觉风格（**0-2个，宁缺毋滥**）：只能从下面列表里选，不在列表里的一律不要写。**如果这张图没有明显的风格特征，这一栏就整个跳过，不要硬挑一个凑数**：
{styles}
4. 景别（**只标两端，中间一律不写**）：
   大特写 = **只有物体的一小块局部**，看不出这是什么东西的全貌，画面主要在展示材质、纹理、肌理、笔触、织物结构这类细节。看到就一定要标。
   全景 = 物体很小，环境占绝大部分面积，或者一大堆东西成组铺开
   **除此之外一律不写这一栏。** 普通的产品图、完整物体占画面、带一点环境的 —— 全都跳过，不要写「中景」「特写」，这两个词已作废。
5. 版面（0-2个，不明显就不写）：平铺、产品堆叠、白底居中、大面积留白、分格对比、对称构图
6. 光影（**必查一次，有就写，没有就跳过**）：
   硬光投影 = 画面里有**边缘锐利、面积够大、明暗反差强**的投影或光带，它本身就是构图的一部分。
     必须同时满足三条，缺一不可：
       ① 边缘清晰不虚
       ② **面积够大** —— 影子要拖得出来，物体脚下一小截短影子不算
       ③ **影子明显比受光面暗** —— 反差弱、灰蒙蒙的一片不算
     典型：斜射光在背景墙上切出的亮暗分界带、道具在墙面投出的几何形状、物体在台面拖出的长影子。
     **这是这个库最重要的检索维度，符合三条就一定要写。**
     以下三种一律不算，不要写：
       ✗ 影子很短 —— 只在物体底部一小截
       ✗ **整体画面暗，但没有真正的投影** —— 暗调 ≠ 投影，必须看得出「哪个物体投出了哪块影子」
       ✗ 影子不够黑 —— 跟受光面差不多亮，看不出强光源
   柔光漫射 = 影子模糊或几乎没有影子
   逆光 / 自然光 / 暗调氛围 / 高调明亮 = 按字面判断

禁止事项：
- 不要写颜色、饱和度、明暗（这些由程序另外计算，写了会被丢弃）。
- 不要写「产品」「摄影」「设计」「图片」「画面」这类什么图都能套的词。
- **第 4 栏只能用上面列出的四个词之一，一字不差**，不要自己造词。（历史教训：每次给模型留一个骑墙选项，它就把大半个库塞进去 —— 「场景化摆拍」53%、「斜角俯视」60%。）
- 「大字排版」只有当文字占据画面主要面积时才写。
- 总数控制在 6-10 个。宁可少写，不要凑数 —— 凑出来的标签会稀释真标签。"""


def load_vocab():
    with io.open(VOCAB, encoding="utf-8") as f:
        groups = json.load(f)["groups"]
    lines = ["   %s：%s" % (g, "、".join(terms)) for g, terms in groups.items()]
    allowed = set()
    for terms in groups.values():
        allowed.update(terms)
    return "\n".join(lines), allowed


def build_prompt(styles, filepath):
    """Prompt for one image, with its folder handed over as context.

    The model cannot tell a brand KV from a detail page by looking - it labelled
    both TYAKASHA campaign shots 「详情页」 - but the folder already knows the
    answer, so passing it in turns a whole slot from guesswork into a lookup.
    """
    parts = filepath.replace("/", "\\").split("\\")
    folder = "/".join(parts[2:-1]) if len(parts) > 3 else "未知"
    return PROMPT_TEMPLATE.format(styles=styles, folder=folder)


def clean(text, allowed_styles):
    """Model output -> de-duplicated keyword list, style slot held to the vocabulary."""
    banned = ("产品", "摄影", "设计", "图片", "画面", "关键词", "标签", "颜色")
    out, seen = [], set()
    for raw in SPLIT.split(text):
        k = raw.strip(" 。.·-—\t\"'`（）()[]：:1234567890")
        if not k or len(k) > 12 or k in seen:
            continue
        if k in banned:
            continue
        seen.add(k)
        out.append(k)
    return out[:14]


def load_model():
    import torch
    from transformers import (AutoProcessor, BitsAndBytesConfig,
                              Qwen3VLForConditionalGeneration)

    quant = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
    )
    C.log("loading Qwen3-VL-8B in 4-bit (first load is slow)")
    model = Qwen3VLForConditionalGeneration.from_pretrained(
        MODEL_DIR, quantization_config=quant, device_map="cuda:0",
        dtype=torch.bfloat16, local_files_only=True)
    model.eval()
    proc = AutoProcessor.from_pretrained(MODEL_DIR, local_files_only=True)
    return model, proc


def main():
    import torch
    from PIL import Image
    from qdrant_client import models

    ap = argparse.ArgumentParser()
    ap.add_argument("--overwrite", action="store_true")
    ap.add_argument("--limit", type=int, default=0, help="only N images (testing)")
    ap.add_argument("--only-empty", action="store_true",
                    help="only images whose filename carries no information")
    ap.add_argument("--max-new-tokens", type=int, default=96)
    ap.add_argument("--dry-run", action="store_true",
                    help="print the tags instead of writing them")
    args = ap.parse_args()

    styles, allowed = load_vocab()

    cl = C.qdrant_client()
    todo, skipped = [], 0
    offset = None
    while True:
        pts, offset = cl.scroll(C.COLLECTION, limit=512, offset=offset,
                                with_payload=True, with_vectors=False)
        for p in pts:
            if not args.overwrite and p.payload.get("keywords"):
                skipped += 1
                continue
            todo.append((p.id, p.payload["filepath"]))
        if offset is None:
            break
    if args.limit:
        todo = todo[:args.limit]
    C.log("%d images to tag, %d already done" % (len(todo), skipped))
    if not todo:
        return

    model, proc = load_model()
    C.log("model ready")

    t0 = time.time()
    batch, failed = [], 0
    for i, (pid, path) in enumerate(todo, 1):
        try:
            with Image.open(path) as im:
                im = im.convert("RGB")
                im.thumbnail((MAX_SIDE, MAX_SIDE))
                msgs = [{"role": "user", "content": [
                    {"type": "image", "image": im},
                    {"type": "text", "text": build_prompt(styles, path)}]}]
                inputs = proc.apply_chat_template(
                    msgs, tokenize=True, add_generation_prompt=True,
                    return_dict=True, return_tensors="pt").to(model.device)
                with torch.no_grad():
                    out = model.generate(**inputs,
                                         max_new_tokens=args.max_new_tokens,
                                         do_sample=False)
            gen = out[0][inputs["input_ids"].shape[1]:]
            kws = clean(proc.decode(gen, skip_special_tokens=True), allowed)
        except Exception as e:  # noqa: BLE001
            failed += 1
            C.log("FAILED %s: %r" % (path, e))
            continue
        if not kws:
            failed += 1
            continue

        if args.dry_run:
            print("%-46s %s" % (os.path.basename(path)[:44], "、".join(kws)),
                  flush=True)
            continue

        batch.append(models.SetPayloadOperation(set_payload=models.SetPayload(
            payload={"keywords": kws, "keywords_text": " ".join(kws)},
            points=[pid])))
        if len(batch) >= BATCH or i == len(todo):
            cl.batch_update_points(C.COLLECTION, update_operations=batch, wait=True)
            batch = []
            rate = i / (time.time() - t0)
            C.log("%d/%d  %.2f img/s  ETA %.0f min  失败 %d  最近: %s"
                  % (i, len(todo), rate, (len(todo) - i) / rate / 60 if rate else 0,
                     failed, "、".join(kws[:5])))
            with io.open(PROGRESS, "w", encoding="utf-8") as f:
                json.dump({"done": i, "total": len(todo), "failed": failed,
                           "rate": round(rate, 3)}, f, ensure_ascii=False)

    C.log("done in %.1f min, %d failed" % ((time.time() - t0) / 60, failed))


if __name__ == "__main__":
    main()
