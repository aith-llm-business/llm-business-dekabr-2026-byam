"""Reproduce the checkpoint quality measurement on fixed golden cases."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sklearn
from src.context_builder import ContextBuilder, read_json, ROOT
from src.rules import normalized_terms

def ids(section):
    return [r["id"] for r in section["items"]]

def hit_at_k(expected, actual):
    return int(bool(set(expected) & set(actual))) if expected else None

def metric(values):
    applicable=[v for v in values if v is not None]
    return {"passed":sum(applicable),"total":len(applicable),"value":round(sum(applicable)/len(applicable),6) if applicable else None}

def invariants(context,q,builder):
    # Behavioral checks not based on subjective relevance judgments.
    sections=[context[k] for k in ("archetype","palette","eye_color","appearance_detail")]
    sections += [a["superpowers"] for a in context["archetype"]["items"]]
    all_items=[r for s in sections for r in s["items"]]
    compatible=all(a["id"] in p["compatible_archetypes"] for a in context["archetype"]["items"] for p in a["superpowers"]["items"])
    avoid=normalized_terms(builder.norm,q.get("avoid_colors"))
    palette_safe=all(not avoid & {word for c in p["colors"] for word in builder.norm.normalize_colors(c["name"]).split()} for p in context["palette"]["items"])
    eyes_safe=all(not avoid & set(builder.norm.normalize_colors(" ".join([r["name"], *r["tags"]])).split()) for r in context["eye_color"]["items"])
    slots=[r["slot"] for r in context["appearance_detail"]["items"]]
    status_ok=all((s["status"]=="ok") == bool(s["items"]) for s in sections+[context["zodiac"]])
    top_k=all(len(s["items"])<=context["top_k"] and len(ids(s))==len(set(ids(s))) for s in sections)
    rank_ok=all([r["score"] for r in s["items"]]==sorted([r["score"] for r in s["items"]],reverse=True) for s in sections)
    scores_ok=all(0<r["score"]<=1 for r in all_items)
    return {"power_compatibility":compatible,"palette_avoidance":palette_safe,"eye_avoidance":eyes_safe,
            "unique_detail_slots":len(slots)==len(set(slots)),"status_items_consistent":status_ok,"top_k_limit":top_k,
            "score_order":rank_ok,"positive_scores":scores_ok}

def measure(builder,cases):
    catalog={r["id"]:r["name"] for r in builder.knowledge_base}
    rows=[]
    for c in cases:
        q,e=c["questionnaire"],c["expected"]
        ctx=builder.build(q)
        a,p,z=(ctx[k] for k in ("archetype","palette","zodiac"))
        found_a,found_p,found_z=ids(a),ids(p),ids(z)
        ah=hit_at_k(e["relevant_archetype_ids"],found_a)
        ph=hit_at_k(e["relevant_palette_ids"],found_p)
        status_checks={k:ctx[k]["status"]==e[f"{k}_status"] for k in ("archetype","palette","zodiac")}
        z_ok=status_checks["zodiac"] and found_z==([e["zodiac_id"]] if e["zodiac_id"] else [])
        rules=invariants(ctx,q,builder)
        passed=all(status_checks.values()) and ah!=0 and ph!=0 and z_ok and all(rules.values())
        errors=[]
        if ah==0: errors.append("Эталонный архетип отсутствует в Top 3.")
        if ph==0: errors.append("Эталонная палитра отсутствует в Top 3.")
        for k,ok in status_checks.items():
            if not ok: errors.append(f"{k}: статус {ctx[k]['status']} вместо {e[f'{k}_status']}.")
        if not z_ok: errors.append("Результат определения знака отличается от эталона.")
        errors += [f"Нарушено правило: {k}" for k,v in rules.items() if not v]
        rows.append({"id":c["id"],"case_type":c["case_type"],"questionnaire":q,"expected":e,
                     "actual":{"archetype_status":a["status"],"archetype_ids":found_a,
                               "archetype_names":[catalog[r] for r in found_a],
                               "palette_status":p["status"],"palette_ids":found_p,"palette_names":[catalog[r] for r in found_p],
                               "zodiac_status":z["status"],"zodiac_ids":found_z,
                               "queries":ctx["queries"],"archetype_scores":[r["score"] for r in a["items"]],
                               "palette_scores":[r["score"] for r in p["items"]]},
                     "archetype_hit_at_3":ah,"palette_hit_at_3":ph,"zodiac_correct":z_ok,
                     "status_checks":status_checks,"invariants":rules,"passed":passed,"errors":errors})
    with_no_arch=[r for r in rows if not r["expected"]["relevant_archetype_ids"]]
    with_no_pal=[r for r in rows if not r["expected"]["relevant_palette_ids"]]
    metrics={
        "archetype_hit_rate_at_3":metric([r["archetype_hit_at_3"] for r in rows]),
        "palette_hit_rate_at_3":metric([r["palette_hit_at_3"] for r in rows]),
        "archetype_absence_correct":metric([int(r["status_checks"]["archetype"] and not r["actual"]["archetype_ids"]) for r in with_no_arch]),
        "palette_absence_correct":metric([int(r["status_checks"]["palette"] and not r["actual"]["palette_ids"]) for r in with_no_pal]),
        "zodiac_correct":metric([int(r["zodiac_correct"]) for r in rows]),
        "compatibility_and_structure":metric([int(all(r["invariants"].values())) for r in rows]),
        "all_case_expectations":metric([int(r["passed"]) for r in rows])
    }
    groups={}
    for kind in sorted(set(r["case_type"] for r in rows)):
        group=[r for r in rows if r["case_type"]==kind]
        groups[kind]={"archetype_hit_rate_at_3":metric([r["archetype_hit_at_3"] for r in group]),
                      "all_case_expectations":metric([int(r["passed"]) for r in group])}
    return {"method":"TF-IDF + cosine similarity + deterministic rules","top_k":builder.top_k,
            "scikit_learn_version":sklearn.__version__,"case_count":len(cases),"case_types":dict(Counter(c["case_type"] for c in cases)),
            "metrics":metrics,"by_case_type":groups,"cases":rows}

def md_report(result):
    labels={"archetype_hit_rate_at_3":"Hit Rate@3 — архетипы (основная метрика)",
            "palette_hit_rate_at_3":"Hit Rate@3 — палитры (дополнительная)",
            "archetype_absence_correct":"Корректное отсутствие архетипа",
            "palette_absence_correct":"Корректное отсутствие палитры",
            "zodiac_correct":"Корректность знака / статуса",
            "compatibility_and_structure":"Совместимость и структурные инварианты",
            "all_case_expectations":"Доля полностью пройденных случаев"}
    lines=["# Фактические результаты проверки", "",
           f"Запуск: `python evaluate.py`. Набор: {result['case_count']} синтетических анкет; scikit-learn {result['scikit_learn_version']}.","",
           "## Итоговые метрики","","| Метрика | Числитель / знаменатель | Результат |","|---|---:|---:|"]
    for k,m in result["metrics"].items():
        value=f"{m['value']*100:.1f}%" if m["value"] is not None else "н/д"
        lines.append(f"| {labels[k]} | {m['passed']} / {m['total']} | {value} |")
    lines += ["","## Результаты по каждому случаю","",
              "«—» в Hit@3 означает, что эталонной записи нет и запрос оценивается по статусу и отсутствию результата.","",
              "| ID | Тип | Найденные архетипы (ID) | Hit@3 арх. | Найденные палитры (ID) | Hit@3 пал. | Все проверки |",
              "|---|---|---|---:|---|---:|---|"]
    def fmt(x):return "—" if x is None else str(x)
    for r in result["cases"]:
        a=r["actual"]
        lines.append(f"| {r['id']} | {r['case_type']} | {', '.join(a['archetype_ids']) or a['archetype_status']} | {fmt(r['archetype_hit_at_3'])} | {', '.join(a['palette_ids']) or a['palette_status']} | {fmt(r['palette_hit_at_3'])} | {'PASS' if r['passed'] else 'FAIL'} |")
    lines += ["","## Обнаруженные ошибки",""]
    failures=[r for r in result["cases"] if not r["passed"]]
    if not failures:lines.append("На данном малом синтетическом наборе ошибок по зафиксированным эталонам не обнаружено. Это не гарантирует качество на новых запросах.")
    for r in failures:
        e,a=r["expected"],r["actual"]
        lines += [f"### {r['id']}","",f"- Эталон: архетипы {e['relevant_archetype_ids']}, палитры {e['relevant_palette_ids']}.",
                  f"- Фактические ID: архетипы {a['archetype_ids']}, палитры {a['palette_ids']}.",
                  f"- Поисковый запрос архетипа: `{a['queries']['archetype']}`.",
                  *[f"- {err}" for err in r["errors"]],""]
    lines += ["","## Интерпретация","",
              "Hit Rate@3 проверяет наличие хотя бы одного заранее размеченного релевантного ID в Top 3. Он не гарантирует релевантность остальных кандидатов и не проверяет качество генерации LLM.",
              "Для пустых, неизвестных и противоречивых запросов применены отдельные проверки статуса и отсутствия записей. Правила совместимости проверены для фактически возвращённых суперсил; это проверка структурной корректности, а не семантической релевантности суперсил.",
              "Набор малый, искусственный и создан в рамках того же проекта; результат нельзя переносить на реальных клиентов без отдельной выборки. TF-IDF не понимает смысл, контекст отрицаний и неявные синонимы; возможны пропуски на перефразировках. Для дальнейшего улучшения собрать независимые анкеты, добавить нормализацию морфологии и при необходимости сравнить с эмбеддингами на отдельной от настройки выборке.",
              ""]
    return "\n".join(lines)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--cases",type=Path,default=ROOT/"tests/test_cases.json")
    parser.add_argument("--output",type=Path,default=ROOT/"results/evaluation.json")
    args=parser.parse_args()
    cases=read_json(args.cases)
    builder=ContextBuilder(top_k=3)
    print(f"Анкет: {len(cases)}; платных вызовов LLM/API: 0.")
    result=measure(builder,cases)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    args.output.with_name("evaluation_summary.md").write_text(md_report(result),encoding="utf-8")
    for key,m in result["metrics"].items():
        print(f"{key}: {m['passed']}/{m['total']} ({m['value']:.2%})" if m["value"] is not None else f"{key}: n/a")
    for r in result["cases"]:
        print(r["id"],"PASS" if r["passed"] else "FAIL",r["actual"]["archetype_ids"],r["actual"]["palette_ids"],r["errors"])
if __name__=="__main__":
    main()
