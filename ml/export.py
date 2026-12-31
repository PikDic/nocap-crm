"""PyTorch checkpoint to int8 ONNX for the app, with the confidence threshold chosen on dev.

Prints the scores of the exact files that ship, not of the PyTorch model.
"""

import argparse, json, sys
from pathlib import Path
import numpy as np, torch
from onnxruntime.quantization import QuantType, quantize_dynamic
from transformers import AutoModelForSequenceClassification, AutoTokenizer
from train import fair, handwritten, real, score

sys.path.insert(0, str(Path(__file__).parent.parent))
from app.brain import Brain

ap = argparse.ArgumentParser()
ap.add_argument("ckpt", type=Path)
ap.add_argument("out", type=Path)
a = ap.parse_args()
a.out.mkdir(parents=True, exist_ok=True)
m = AutoModelForSequenceClassification.from_pretrained(a.ckpt).eval()
tok = AutoTokenizer.from_pretrained(a.ckpt)


def trim(m, tok):
    """Keep only word pieces written in Latin, Devanagari, digits, punctuation or emoji.

    The base model knows about 100 languages; the pieces for the others are most of its size.
    """
    import unicodedata
    from tokenizers import Tokenizer

    j = json.loads(tok.backend_tokenizer.to_str())
    if j["model"]["type"] != "Unigram":
        return tok.backend_tokenizer, None

    def ours(p):
        return all(
            not c.isalpha() or unicodedata.name(c, "").split(" ")[0] in ("LATIN", "DEVANAGARI", "FULLWIDTH", "MODIFIER")
            for c in p
        )

    special = {t["id"] for t in j["added_tokens"]}
    old = j["model"]["vocab"]
    keep = [i for i, (p, _) in enumerate(old) if i in special or ours(p)]
    new = {o: n for n, o in enumerate(keep)}
    j["model"]["vocab"] = [old[i] for i in keep]
    j["model"]["unk_id"] = new[j["model"]["unk_id"]]
    j["added_tokens"] = [dict(t, id=new[t["id"]]) for t in j["added_tokens"] if t["id"] in new]
    for t in (j.get("post_processor") or {}).get("special_tokens", {}).values():
        t["ids"] = [new[i] for i in t["ids"]]
    for k in ("sep", "cls"):
        if k in (j.get("post_processor") or {}):
            j["post_processor"][k][1] = new[j["post_processor"][k][1]]
    e = m.base_model.embeddings.word_embeddings
    w = torch.nn.Embedding(len(keep), e.embedding_dim, padding_idx=new[tok.pad_token_id])
    w.weight.data = e.weight.data[keep].clone()
    m.base_model.embeddings.word_embeddings = w
    print(f"vocabulary {len(old)} -> {len(keep)}")
    return Tokenizer.from_str(json.dumps(j)), new


labels = [m.config.id2label[i] for i in range(m.config.num_labels)]


class W(torch.nn.Module):
    def __init__(s):
        super().__init__()
        s.m = m

    def forward(s, input_ids, attention_mask):
        return s.m(input_ids=input_ids, attention_mask=attention_mask).logits


small, new = trim(m, tok)
pad, unk = (new[tok.pad_token_id], new[tok.unk_token_id]) if new else (tok.pad_token_id, tok.unk_token_id)
x = dict(input_ids=torch.tensor([[5, 6, 7, 8]] * 2), attention_mask=torch.ones(2, 4, dtype=torch.long))
full = a.out / "full.onnx"
torch.onnx.export(
    W(),
    (x["input_ids"], x["attention_mask"]),
    str(full),
    input_names=["input_ids", "attention_mask"],
    output_names=["logits"],
    dynamic_axes={k: {0: "b", 1: "t"} for k in ("input_ids", "attention_mask")},
    opset_version=17,
    dynamo=False,
)
quantize_dynamic(str(full), str(a.out / "model.onnx"), weight_type=QuantType.QInt8, per_channel=True, reduce_range=True)
full.unlink()
small.save(str(a.out / "tokenizer.json"))
base = json.loads((a.ckpt / "metrics.json").read_text())["base"]
meta = dict(labels=labels, threshold=0.0, base=base, pad_id=pad, unk_id=unk, pad_token=tok.pad_token)
(a.out / "nocap.json").write_text(json.dumps(meta))
b = Brain(a.out)
dev, _ = handwritten()
both = [(l, t, []) for l, t in dev] + real("dev")
answers = b.read([r[1] for r in both])
res = {}


def at(rows, answers, t):
    """Acting on a message whose meaning is unclear counts as wrong."""
    k = [p in (l, *also) for (l, _, also), (p, c) in zip(rows, answers) if c >= t]
    return dict(moved=round(len(k) / len(rows), 3), right_when_moved=round(float(np.mean(k)), 4))


# lowest threshold at which at least 92% of the automatic moves on dev are right
t = next((t for t in np.arange(0.5, 0.96, 0.01) if at(both, answers, t)["right_when_moved"] >= 0.92), 0.9)
meta["threshold"] = round(float(t), 2)
res["dev"] = dict(
    score([y for y, _ in dev], [p for p, _ in answers[: len(dev)]]),
    real=fair(real("dev"), [p for p, _ in answers[len(dev) :]]),
    **at(both, answers, t),
)
meta["scores"] = res
(a.out / "nocap.json").write_text(json.dumps(meta, indent=1))
print(json.dumps(meta, indent=1))
print(round((a.out / "model.onnx").stat().st_size / 1e6), "MB")
