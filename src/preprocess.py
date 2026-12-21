"""Deterministic Russian text normalization. No LLM is called."""
import re
from functools import lru_cache
from typing import Any

from pymorphy3 import MorphAnalyzer

TOKEN_RE = re.compile(r"[а-яa-z0-9]+")
STOP = set("и в во на с со к по за для от до у о об из а но или не ни это как что то такой такая который которая будет очень просто любит люблю хочется хочу нужно чтобы самый себе себя своем свою своих его ее их он она они я мы ты вы может можно быть есть тоже обычно никогда всегда даже уже еще всё все весь чем наделен персонаж монстрик монстрика".replace("ё","е").split())

def tokens(value: str) -> list[str]:
    return TOKEN_RE.findall(value.lower().replace("ё", "е"))

def as_text(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(v for v in value if isinstance(v, str))
    return ""

class Normalizer:
    def __init__(self, synonyms: dict[str, list[str]]):
        self.morph = MorphAnalyzer()
        self.mapping = {}
        for canonical, variations in synonyms.items():
            dest = tuple(tokens(canonical))
            for term in [canonical, *variations]:
                key = tuple(tokens(term))
                if key:
                    previous = self.mapping.get(key)
                    if previous is not None and previous != dest:
                        raise ValueError(f"Ambiguous synonym: {term}")
                    self.mapping[key] = dest
        self.max_len = max((len(k) for k in self.mapping), default=1)

    def normalize(self, text: str) -> str:
        items = tokens(text)
        result = []
        i = 0
        while i < len(items):
            for size in range(min(self.max_len, len(items)-i), 0, -1):
                key = tuple(items[i:i+size])
                if key in self.mapping:
                    result.extend(self.mapping[key])
                    i += size
                    break
            else:
                result.append(items[i]); i += 1
        return " ".join(t for t in result if t not in STOP)

    @lru_cache(maxsize=2048)
    def color_lemma(self, word: str) -> str:
        return self.morph.parse(word)[0].normal_form

    def normalize_colors(self, text: str) -> str:
        return self.normalize(" ".join(self.color_lemma(word) for word in self.normalize(text).split()))

    def make_queries(self, questionnaire: dict) -> dict[str, str]:
        trait_fields = ["personality", "interests", "wishes"]
        general = " ".join(as_text(questionnaire.get(f)) for f in trait_fields)
        colors = as_text(questionnaire.get("favorite_colors"))
        eyes = as_text(questionnaire.get("eye_color"))
        details = " ".join([general, as_text(questionnaire.get("appearance_wishes"))])
        # Do not infer personality from recipient's name, gender, birthday or zodiac.
        return {
            "archetype": self.normalize(general),
            "superpower": self.normalize(general),
            "palette": self.normalize_colors(colors),
            "eye_color": self.normalize_colors(eyes or colors),
            "appearance_detail": self.normalize(details)
        }
