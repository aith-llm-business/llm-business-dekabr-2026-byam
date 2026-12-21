"""Public component: questionnaire JSON (dict) -> structured grounding context."""
import json
from pathlib import Path
from .preprocess import Normalizer, as_text
from .retrieval import Retriever
from .rules import section, select_zodiac, compatible_power_ids, normalized_terms, palette_filter, eye_filter

ROOT = Path(__file__).resolve().parents[1]
def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

class ContextBuilder:
    def __init__(self, data_dir=ROOT/"data", top_k=3):
        if not isinstance(top_k,int) or top_k < 1:
            raise ValueError("top_k must be a positive integer")
        if isinstance(data_dir,str):
            data_dir=Path(data_dir)
        self.top_k=top_k
        self.knowledge_base=read_json(data_dir/"knowledge_base.json")
        self.vocab=set(read_json(data_dir/"tag_vocabulary.json")["canonical_tags"])
        synonyms=read_json(data_dir/"synonyms.json")
        if not set(synonyms)<=self.vocab:
            raise ValueError("Synonym canonical key is missing in tag vocabulary")
        ids=[r["id"] for r in self.knowledge_base]
        if len(ids)!=len(set(ids)):
            raise ValueError("Duplicate record IDs")
        if any(not set(r["tags"])<=self.vocab for r in self.knowledge_base):
            raise ValueError("A catalog tag is missing from vocabulary")
        self.norm=Normalizer(synonyms)
        self.retriever=Retriever(self.knowledge_base,self.norm)

    def retrieve_section(self, category, query, allowed_ids=None, unique_slots=False):
        if not query:
            return section("insufficient_data",reason="Нет данных для поиска в данной категории.")
        items=self.retriever.search(category,query,self.top_k,allowed_ids,unique_slots)
        return section("ok",items) if items else section("no_match",reason="Нет релевантных допустимых записей.")

    def build(self, questionnaire):
        if not isinstance(questionnaire,dict):
            raise ValueError("Анкета должна быть JSON-объектом.")
        # Validate declared text/list fields, allowing null as a missing value.
        for f in ["recipient_name","personality","interests","favorite_colors","avoid_colors","occasion","wishes","eye_color","appearance_wishes"]:
            val=questionnaire.get(f)
            if val is not None and not (isinstance(val,str) or isinstance(val,list) and all(isinstance(v,str) for v in val)):
                raise ValueError(f"Недопустимый формат поля: {f}")
        queries=self.norm.make_queries(questionnaire)
        records=self.retriever.records
        arch=self.retrieve_section("archetype",queries["archetype"])
        for a in arch["items"]:
            ids=compatible_power_ids(a["id"],records["superpower"])
            a["superpowers"]=self.retrieve_section("superpower",queries["superpower"],ids)
        avoid=normalized_terms(self.norm,questionnaire.get("avoid_colors"))
        sections={}
        for cat, rule in (("palette",palette_filter),("eye_color",eye_filter)):
            query=queries[cat]
            if not query:
                sections[cat]=section("insufficient_data",reason="Не указаны цветовые предпочтения.")
                continue
            status,allowed=rule(records[cat],query,avoid,self.norm)
            sections[cat]=section("conflict",reason="Цвет одновременно входит в предпочтительные и исключённые.") if status=="conflict" else self.retrieve_section(cat,query,allowed)
        details=self.retrieve_section("appearance_detail",queries["appearance_detail"],unique_slots=True)
        zodiac=select_zodiac(questionnaire,records["zodiac"])
        return {
            "schema_version": "1.0",
            "method": "tfidf_cosine_hybrid_rules",
            "top_k": self.top_k,
            "recipient_name": as_text(questionnaire.get("recipient_name")),
            "occasion": as_text(questionnaire.get("occasion")),
            "queries": queries,
            "archetype": arch,
            "palette": sections["palette"],
            "eye_color": sections["eye_color"],
            "appearance_detail": details,
            "zodiac": zodiac
        }
