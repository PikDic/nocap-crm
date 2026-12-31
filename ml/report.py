"""Score keyword rules, TF-IDF and the shipped model on the same messages. Writes docs/model-report.md."""

import argparse, csv, sys, warnings
from pathlib import Path
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline, make_union
from build_data import LABELS
from train import handwritten, real, train_rows

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore")
from app.brain import Brain, Rules
from app.crm import settle

ap = argparse.ArgumentParser()
ap.add_argument("--before", type=Path, help="folder of an older model, to compare with")
a = ap.parse_args()


def tfidf(rows):
    rows = [(l, t) for l, t in rows if l != "unclear"]
    m = make_pipeline(
        make_union(
            TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True),
            TfidfVectorizer(ngram_range=(1, 2), token_pattern=r"\S+"),
        ),
        LogisticRegression(C=10, max_iter=2000),
    ).fit([t for _, t in rows], [l for l, _ in rows])
    return lambda x: [(m.classes_[p.argmax()], float(p.max())) for p in m.predict_proba(x)]


def whole(b):
    return lambda x: [settle(t, *p, b.threshold) for t, p in zip(x, b.read(x))]


new = Brain(ROOT / "model")
METHODS = {"Always “enquiry”": (lambda x: [("enquiry", 1.0)] * len(x), 0), "Keyword rules": (Rules().read, 0.8)}
if a.before:
    old = Brain(a.before)
    METHODS["Model before"] = (whole(old), old.threshold)
METHODS["TF-IDF, same training data"] = (tfidf(train_rows()), None)
METHODS["Model now"] = (whole(new), new.threshold)

fresh, first = real("fresh"), real("test")
with open(ROOT / "ml/data/hint3/test.tsv") as f:
    hindi = [r for r, line in zip(first, f) if line.split("\t")[2] == "hinglish"]
hand = [(l, t, []) for l, t in handwritten()[1]]
SETS = {
    "**Real, never tuned on**": fresh,
    "Real, first set": first,
    "– of those, Hindi or Hinglish": hindi,
    "Hand-written": hand,
}


def right(rows, answers):
    ok = [p in (l, *also) for (l, _, also), (p, _) in zip(rows, answers) if l != "unclear"]
    return sum(ok), len(ok)


def acts(rows, answers, t):
    ok = [p in (l, *also) for (l, _, also), (p, c) in zip(rows, answers) if l != "unclear" and p and c >= t]
    return len(ok), len(ok) - sum(ok)


A = {m: {s: f([r[1] for r in rows]) for s, rows in SETS.items()} for m, (f, _) in METHODS.items()}
out = [
    "# Model report\n",
    f"`{new.name}`, fine-tuned, int8 ONNX: the exact file the app loads, with the safeguards in `app/rules.py`.\n",
    "| Messages it got right | " + " | ".join(METHODS) + " |",
    "|---|" + "---|" * len(METHODS),
]
for s, rows in SETS.items():
    r = [right(rows, A[m][s]) for m in METHODS]
    out.append(f"| {s} ({r[0][1]}) | " + " | ".join(f"{k / n:.0%}" for k, n in r) + " |")
out += [
    "",
    "- **Real, never tuned on**: first messages from real people to the chatbots of two Indian shops (HINT3). Drawn and labelled after the training data was fixed. The safeguards were adjusted once after the first scoring, on other messages. Nearly all English as Indians write it. Two of them, “hi sir” and “return order”, also came up in the generated training data.",
    "- **Real, first set**: same source. The author had read these before writing `data/wider.txt`, so part of the gain here, above all on the Hindi and Hinglish ones, may come from that.",
    "- One AI model gave the real messages their labels, before it saw any classifier's answer. No second person has checked them.",
    "- **Hand-written**: Hinglish, English and Hindi, by the author of the templates.",
    "- Messages that nobody could place from the text alone are left out of the table. A second fair label also counts as right.",
    "- More than half of these real messages are questions about a product, so “always enquiry” is the bar to beat. Only one says that a payment was made, and none says “later” or “not interested”. For those kinds there are only hand-written tests.",
    "",
    "## Acting by itself",
    "",
    "The app changes something only when the model is sure enough. On the real messages never tuned on:",
    "",
]
for m, (_, t) in METHODS.items():
    if m.startswith("Model"):
        n, bad = acts(fresh, A[m]["**Real, never tuned on**"], t)
        un = [c for (l, *_), (p, c) in zip(fresh, A[m]["**Real, never tuned on**"]) if l == "unclear"]
        out.append(
            f"- {m} (sure from {t}): acted on {n} of {right(fresh, A[m]['**Real, never tuned on**'])[1]} clear messages, {bad} of them wrong. It also acted on {sum(c >= t for c in un)} of {len(un)} unclear ones. Counting those as wrong too, {bad + sum(c >= t for c in un)} of {n + sum(c >= t for c in un)} actions were wrong."
        )
out += ["", "## What it got wrong on the messages never tuned on", ""]
for (l, t, also), (p, c) in zip(fresh, A["Model now"]["**Real, never tuned on**"]):
    if l != "unclear" and p not in (l, *also):
        out.append(f"- “{t}”: {l}, read as {p or 'not sure'} ({c:.2f}{', acted on' if c >= new.threshold else ''})")
read = lambda f: list(
    csv.reader((ROOT / "ml/data" / f).read_text().splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
)
rows = read("eval_safeguards.tsv")
p = whole(new)([t for _, t in rows])
part = lambda k: [(t, x) for (l, t), (x, _) in zip(rows, p) if l == k]
missed = lambda k: "; ".join(t for t, x in part(k) if x != k) or "none"
out += [
    "",
    "## False payments and missed complaints (30 messages)",
    "",
    f"- Real payments noticed: {sum(x == 'payment' for _, x in part('payment'))} of {len(part('payment'))}. Missed: {missed('payment')}",
    f"- Wrongly marked as paid: {sum(x == 'payment' for _, x in part('not_payment'))} of {len(part('not_payment'))}.",
    f"- Complaints flagged: {sum(x == 'problem' for _, x in part('problem'))} of {len(part('problem'))}. Missed: {missed('problem')}",
]
(ROOT / "docs/model-report.md").write_text("\n".join(out) + "\n")
print("\n".join(out))
