"""Reads a customer message and says what they want. Runs the fine-tuned model on CPU via ONNX."""

import json
import re
from datetime import datetime
from pathlib import Path

from .extract import IST, when


class Brain:
    def __init__(self, path):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        p = Path(path)
        self.np = np
        meta = json.loads((p / "nocap.json").read_text())
        self.labels, self.threshold, self.name = meta["labels"], meta["threshold"], meta["base"]
        self.unk = meta["unk_id"]
        self.tok = Tokenizer.from_file(str(p / "tokenizer.json"))
        self.tok.enable_truncation(64)
        o = ort.SessionOptions()
        o.intra_op_num_threads = 2
        self.s = ort.InferenceSession(str(p / "model.onnx"), o, providers=["CPUExecutionProvider"])
        self.inputs = [i.name for i in self.s.get_inputs()]

    def read(self, texts):
        """One message at a time: int8 scales are set per run, so in a batch the neighbours could change an answer."""
        return [self.one(t) for t in texts]

    def one(self, text):
        np = self.np
        e = self.tok.encode(text[:600])
        # A script the model never learned (Tamil, Bengali…) is mostly unknown pieces: say "not sure" instead of guessing
        if sum(t == self.unk for t in e.ids) > 0.3 * max(1, len(e.ids) - 2):
            return None, 0.0
        f = dict(input_ids=e.ids, attention_mask=e.attention_mask, token_type_ids=e.type_ids)
        z = self.s.run(None, {n: np.array([f[n]], dtype=np.int64) for n in self.inputs})[0][0]
        z = np.exp(z - z.max())
        z /= z.sum()
        return self.labels[int(z.argmax())], round(float(z.max()), 4)


_W = r"(?<!\w)(?:{})(?!\w)"
_RULES = [
    (label, re.compile("|".join(_W.format(p) for p in pats), re.I))
    for label, pats in [  # first match wins
        (
            "not_interested",
            [
                r"not interested|no longer interested|wrong number|galat number|unsubscribe|don'?t message|message mat|nahi chahiye|nhi chahiye|nahi lena|rehne do|zarurat nahi|नहीं चाहिए|नहीं लेना"
            ],
        ),
        (
            "problem",
            [
                r"kharab|phat[ai]\w*|फट\w*|(?:abhi|ab) tak nahi (?:aaya|aayi|mila|mili|pahuch\w*)|(?:not|never) (?:received|arrived|delivered)|(?:size|fitting) (?:chhota|chota|bada|galat|tight|loose)\w*|wapas|late (?:ho|kar)\w*|kam (?:hai|nikl\w*|aaya)|not happy|beka+r|ghatiya|rude|अभी तक नहीं|छोटा है|damaged?|defective|broken|toot \w+|toota|refund|return|exchange|wrong|galat|complaint|not working|cancel|खराब|गलत|वापस|टूट\w*"
            ],
        ),
        (
            "later",
            [
                r"baad me|baad mein|soch ke|puch ke|think about|let you know|get back|will confirm|abhi nahi|next (?:week|month)|agle (?:hafte|mahine)|बाद में|सोच कर"
            ],
        ),
        (
            "payment",
            [
                r"payment (?:done|kar di\w*|ho gay[ai]|sent)|paid|paise? (?:bhej|daal) di\w+|payment ki(?:ya|a|ye)|transfer(?:red)?(?: kar di\w*)?|utr|(?:gpay|phonepe|paytm|upi) (?:kar di\w*|done)|पेमेंट (?:कर|हो)\s?\w+|पैसे भेज दि\w+"
            ],
        ),
        (
            "status",
            [
                r"kab (?:tak )?(?:aa?yega|milega|aaoge)|track\w*|dispatch\w*|kahan (?:tak )?pahuch\w*|where is my|ready (?:hai|ho gaya)|कब (?:तक )?(?:आएगा|मिलेगा)"
            ],
        ),
        (
            "price",
            [
                r"price|rate|cost|kitne (?:ka|ki|ke)|kitna (?:hai|lagega|hoga)|daam|charges?|fees?|discount|quotation|how much|कितने (?:का|की|के)|दाम|रेट|कीमत"
            ],
        ),
        (
            "order",
            [
                r"pack kar\w*|bhej (?:do|dena|dijiye)|book (?:kar\w*|me)|order (?:kar\w*|likh)|i(?:'ll| will) take|confirm (?:my|order|hai)|final (?:kar\w*|hai)|go ahead|भेज (?:दो|दीजिए)|ऑर्डर (?:कर\w*|करना)"
            ],
        ),
        ("enquiry", [r"available|milega|milta hai|do you (?:have|sell|do)|timings?|catalogue|location|मिलेगा"]),
        (
            "chat",
            [r"hi+|hello|hey|namaste|thanks?(?: you)?|ok(?:ay)?|good (?:morning|evening|night)|नमस्ते|धन्यवाद|ठीक है"],
        ),
    ]
]


class Rules:
    """Keyword rules. They keep the CRM useful if the model files are missing, and are the bar the model has to beat."""

    threshold, name = 0.8, "rules"

    def read(self, texts):
        return [self.one(t) for t in texts]

    def one(self, t):
        hit = next((label for label, rx in _RULES if rx.search(t)), None)
        # "salary aane ke baad lunga", "month end pe": a promise with a date we can read, and nothing more specific
        if (
            hit in (None, "chat", "enquiry")
            and re.search(r"(?<!\w)(?:ke baad|baad|after|month end|mahine ke end|के बाद)(?!\w)", t, re.I)
            and when(t, datetime.now(IST))
        ):
            hit = "later"
        return (hit, 0.9) if hit else (None, 0.0)


def load(path):
    try:
        if (Path(path) / "model.onnx").exists():
            return Brain(path)
    except Exception as e:
        print("The model could not be loaded, using keyword rules instead:", e, flush=True)
    return Rules()
