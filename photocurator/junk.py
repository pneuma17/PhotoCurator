"""의미 없는 사진 후보 분류: CLIP 제로샷 분류 + 화질 지표."""
import numpy as np

from .analyze import MODEL

# 라벨 -> 설명 문장들. 앞의 JUNK 라벨이 삭제 후보, 나머지는 비교용 일반 사진.
LABELS = {
    "screenshot": ["a screenshot of a phone screen", "a screenshot of an app or a website", "a screenshot of a chat conversation"],
    "document": ["a photo of a printed document", "a photo of a receipt", "a photo of a page of text", "a photo of a notice or a sign with text only"],
    "accident": ["an accidental photo of the floor", "a completely dark photo", "a very blurry photo of nothing", "an accidental photo taken inside a pocket"],
    "people": ["a photo of people", "a photo of a child", "a selfie", "a family photo"],
    "scenery": ["a landscape photo", "a photo of a city street", "a photo of a building", "a photo of nature"],
    "food": ["a photo of food", "a photo of a meal on a table"],
    "object": ["a photo of an object", "a photo of a product", "a photo of a toy"],
    "animal": ["a photo of an animal", "a photo of a pet"],
    "indoor": ["a photo of a room", "a photo inside a house"],
}
JUNK = ("screenshot", "document", "accident")
KOREAN = {"screenshot": "스크린샷", "document": "문서·영수증", "accident": "오촬영", "dark": "너무 어두움", "blurry": "심하게 흔들림"}


def _text_embeddings():
    import open_clip
    import torch

    model, _, _ = open_clip.create_model_and_transforms(MODEL[0], pretrained=MODEL[1])
    tokenizer = open_clip.get_tokenizer(MODEL[0])
    out = []
    with torch.no_grad():
        for prompts in LABELS.values():
            e = torch.nn.functional.normalize(model.encode_text(tokenizer(prompts)).float(), dim=-1).mean(0)
            out.append(torch.nn.functional.normalize(e, dim=0).numpy())
    return np.stack(out)


def classify(conn, min_prob: float, dark: float, blurry: float):
    """사진마다 (라벨, 확률)을 매기고 삭제 후보를 junk 테이블에 기록한다."""
    rows = conn.execute("SELECT sha256, emb, sharpness, brightness FROM analysis").fetchall()
    emb = np.stack([np.frombuffer(r["emb"], dtype=np.float32) for r in rows])
    logits = 100.0 * emb @ _text_embeddings().T
    probs = np.exp(logits - logits.max(1, keepdims=True))
    probs /= probs.sum(1, keepdims=True)
    names = list(LABELS)

    conn.execute("DELETE FROM junk")
    for r, p in zip(rows, probs):
        label, prob = names[int(p.argmax())], float(p.max())
        junk_prob = float(sum(p[names.index(j)] for j in JUNK))
        if label in JUNK and junk_prob >= min_prob:
            reason, value = label, junk_prob
        elif r["brightness"] < dark:
            reason, value = "dark", r["brightness"]
        elif r["sharpness"] < blurry:
            reason, value = "blurry", r["sharpness"]
        else:
            continue
        conn.execute("INSERT INTO junk VALUES (?,?,?)", (r["sha256"], reason, value))
    conn.commit()
    return len(rows)
