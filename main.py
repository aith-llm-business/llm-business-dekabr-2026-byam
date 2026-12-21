import argparse
import json
import sys
from pathlib import Path
from src.context_builder import ContextBuilder, read_json, ROOT

def main():
    parser=argparse.ArgumentParser(description="Сборка контекста без вызова LLM.")
    parser.add_argument("--input",type=Path,default=ROOT/"examples/questionnaire_01.json")
    parser.add_argument("--output",type=Path,default=None)
    parser.add_argument("--top-k",type=int,default=3)
    args=parser.parse_args()
    try:
        context=ContextBuilder(top_k=args.top_k).build(read_json(args.input))
    except (ValueError,OSError) as exc:
        parser.exit(2,f"Ошибка: {exc}\n")
    rendered=json.dumps(context,ensure_ascii=False,indent=2)+"\n"
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(rendered,encoding="utf-8")
        print(f"Контекст записан: {args.output}")
    else:
        if hasattr(sys.stdout,"reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        print(rendered,end="")
if __name__=="__main__":
    main()
