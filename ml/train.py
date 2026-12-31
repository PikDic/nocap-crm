"""Fine-tune a Hugging Face encoder on ml/data/train.tsv and save the best epoch by dev score.

Two dev sets pick the epoch, the model and the confidence threshold: half of the hand-written messages and 110 real
ones. "unclear" rows teach the model to be unsure: their target is every label equally.
"""

import argparse, csv, json, random, time
from pathlib import Path
import numpy as np, torch
from sklearn.metrics import f1_score
from transformers import AutoModelForSequenceClassification, AutoTokenizer, get_linear_schedule_with_warmup
from build_data import LABELS

HERE = Path(__file__).parent


def handwritten():
    rows = [l.split("\t") for l in (HERE / "data/eval_handwritten.tsv").read_text().splitlines() if l]
    return rows[0::2], rows[1::2]


def real(name):
    """Real messages as (label, text, other fair labels). See data/hint3/README.md."""
    rows = [l.split("\t") for l in (HERE / f"data/hint3/{name}.tsv").read_text().splitlines()]
    return [(r[0], r[-1], r[1].split("|") if len(r) == 4 and r[1] else []) for r in rows]


def fair(rows, preds):
    """Share of clear messages that got a fair label."""
    ok = [p in (l, *also) for (l, _, also), p in zip(rows, preds) if l != "unclear"]
    return round(sum(ok) / len(ok), 4)


def train_rows():
    with open(HERE / "data/train.tsv", newline="") as f:
        return [(r["label"], r["text"]) for r in csv.DictReader(f, delimiter="\t")]


def score(y, p):
    return dict(
        accuracy=round(float(np.mean(np.array(y) == np.array(p))), 4),
        macro_f1=round(float(f1_score(y, p, average="macro")), 4),
    )


def predict(model, tok, texts):
    model.eval()
    out = []
    with torch.no_grad():
        for k in range(0, len(texts), 64):
            b = tok(texts[k : k + 64], padding=True, truncation=True, max_length=64, return_tensors="pt")
            out.append(torch.softmax(model(**b).logits, -1).numpy())
    return np.concatenate(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="intfloat/multilingual-e5-small")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--lr", type=float, default=5e-5)
    ap.add_argument("--bs", type=int, default=32)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    random.seed(a.seed)
    torch.manual_seed(a.seed)
    rows = train_rows()
    dev, _ = handwritten()
    shoppers = real("dev")
    n = len(LABELS)
    target = {l: torch.eye(n)[i] * 0.95 + 0.05 / n for i, l in enumerate(LABELS)}
    target["unclear"] = torch.full((n,), 1 / n)
    ix = {l: i for i, l in enumerate(LABELS)}
    tok = AutoTokenizer.from_pretrained(a.base)
    model = AutoModelForSequenceClassification.from_pretrained(
        a.base, num_labels=len(LABELS), id2label=dict(enumerate(LABELS)), label2id=ix
    )
    # Frozen word embeddings: updating 250k word vectors every step dominates CPU time
    model.base_model.embeddings.word_embeddings.weight.requires_grad = False
    head = [p for n, p in model.named_parameters() if "classifier" in n]
    body = [p for n, p in model.named_parameters() if "classifier" not in n and p.requires_grad]
    opt = torch.optim.AdamW([dict(params=body, lr=a.lr), dict(params=head, lr=a.lr * 10)], weight_decay=0.01)
    steps = a.epochs * (len(rows) // a.bs + 1)
    sch = get_linear_schedule_with_warmup(opt, steps // 10, steps)
    loss_fn = torch.nn.CrossEntropyLoss()
    best = -1
    for ep in range(a.epochs):
        model.train()
        t0 = time.time()
        random.shuffle(rows)
        tot = 0
        # batch by length inside shuffled chunks: much less padding on CPU
        chunks = [sorted(rows[k : k + a.bs * 20], key=lambda r: len(r[1])) for k in range(0, len(rows), a.bs * 20)]
        batches = [c[k : k + a.bs] for c in chunks for k in range(0, len(c), a.bs)]
        random.shuffle(batches)
        for b in batches:
            x = tok([t for _, t in b], padding=True, truncation=True, max_length=64, return_tensors="pt")
            loss = loss_fn(model(**x).logits, torch.stack([target[l] for l, _ in b]))
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
            sch.step()
            opt.zero_grad()
            tot += loss.item()
        r = {}
        guess = lambda s: [LABELS[k] for k in predict(model, tok, [x[1] for x in s]).argmax(-1)]
        r["dev"] = score([l for l, _ in dev], guess(dev))
        r["real_dev"] = fair(shoppers, guess(shoppers))
        r["both"] = round((r["dev"]["macro_f1"] + r["real_dev"]) / 2, 4)
        print(
            json.dumps(
                dict(base=a.base, epoch=ep + 1, loss=round(tot / len(batches), 3), secs=round(time.time() - t0), **r)
            ),
            flush=True,
        )
        if r["both"] > best:
            best = r["both"]
            model.save_pretrained(a.out)
            tok.save_pretrained(a.out)
            (a.out / "metrics.json").write_text(json.dumps(dict(base=a.base, epoch=ep + 1, **r)))
