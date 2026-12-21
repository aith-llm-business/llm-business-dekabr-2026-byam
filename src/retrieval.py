"""Category-specific sparse TF-IDF retrieval with cosine similarity."""
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

class Retriever:
    def __init__(self, knowledge_base, normalizer):
        self.records = {}
        self.indexes = {}
        self.normalizer = normalizer
        for record in knowledge_base:
            self.records.setdefault(record["type"], []).append(record)
        for category, records in self.records.items():
            if category == "zodiac":
                continue
            normalize = normalizer.normalize_colors if category in {"palette", "eye_color"} else normalizer.normalize
            documents = [
                normalize(" ".join([r["name"], r["description"], *r["tags"], *r["tags"]]))
                for r in records
            ]
            vectorizer = TfidfVectorizer(ngram_range=(1, 2), token_pattern=r"(?u)\b\w+\b", lowercase=False)
            matrix = vectorizer.fit_transform(documents)
            self.indexes[category] = vectorizer, matrix

    def search(self, category, query, k=3, allowed_ids=None, unique_slots=False):
        if not query.strip() or k <= 0:
            return []
        vectorizer, matrix = self.indexes[category]
        qv = vectorizer.transform([query])
        if qv.nnz == 0:
            return []
        scores = cosine_similarity(qv, matrix).ravel()
        records = self.records[category]
        order = sorted(range(len(records)), key=lambda i: (-float(scores[i]), records[i]["id"]))
        found, used_slots = [], set()
        for i in order:
            r = records[i]
            score = float(scores[i])
            if score <= 0 or (allowed_ids is not None and r["id"] not in allowed_ids):
                continue
            slot = r.get("slot")
            if unique_slots and slot in used_slots:
                continue
            found.append({**r, "score": round(score, 6)})
            if unique_slots:
                used_slots.add(slot)
            if len(found) == k:
                break
        return found
