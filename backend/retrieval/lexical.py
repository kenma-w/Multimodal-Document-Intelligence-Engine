from collections import Counter
import math
import re


STOP_WORDS = set("a an and are as at be by can do does for from how in is it of on or that the this to was were what when where which who with would".split())

def terms(text: str) -> list[str]:
    text = re.sub(r"\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b", lambda m: m[0].replace(",", ""), text)
    return [word.casefold() for word in re.findall(r"\w+(?:[-./]\w+)*", text)
            if word.casefold() not in STOP_WORDS or word.isupper()]


def make_lexical(chunks: list[dict]) -> dict:
    counts = [dict(Counter(terms(chunk["embedding_text"]))) for chunk in chunks]
    freq = Counter(word for count in counts for word in count)
    lengths = [sum(count.values()) for count in counts]
    return {"counts": counts, "doc_freq": dict(freq), "lengths": lengths,
            "avg_len": sum(lengths) / max(1, len(lengths))}


def bm25(query: str, lexical: dict) -> dict[int, float]:
    scores = {}
    count = len(lexical["counts"])
    for index, (tf, length) in enumerate(zip(lexical["counts"], lexical["lengths"])):
        score = 0
        for word in set(terms(query)):
            if word not in tf:
                continue
            df = lexical["doc_freq"][word]
            idf = math.log(1 + (count - df + 0.5) / (df + 0.5))
            denominator = tf[word] + 1.2 * (0.25 + 0.75 * length / max(1, lexical["avg_len"]))
            score += idf * tf[word] * 2.2 / denominator
        if score > 0:
            scores[index] = score
    return scores
