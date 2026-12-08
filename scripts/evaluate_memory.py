"""Run from the Nyaya-AI root: python scripts/evaluate_memory.py"""
import json
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.memory import resolve_question

URL = "http://127.0.0.1:8000/ask"
SHOP = "karnataka_shops_1961.pdf"
LAND = "karnataka_land_reforms_1961.pdf"
SEED = "What are daily and weekly hours of work under the Karnataka Shops Act?"
FOLLOW_UP = "What about overtime?"
SWITCH = "Explain Section 24 of the Karnataka Land Reforms Act."


def ask(question, history=None):
    payload = {"question": question}
    if history is not None:
        payload["history"] = history
    request = Request(URL, data=json.dumps(payload).encode("utf-8"),
                      headers={"Content-Type": "application/json"},
                      method="POST")
    with urlopen(request, timeout=100) as response:
        return json.load(response)


def cited_from(result, filename, page):
    sources = result.get("sources", [])
    cited = set(int(n) for n in re.findall(r"\[(\d+)\]", result.get("answer", "")))
    return (
        bool(sources)
        and all(s.get("filename") == filename for s in sources)
        and any(s.get("page") == page for s in sources)
        and cited == {s.get("citation") for s in sources}
    )


def main():
    results = []

    def check(name, condition):
        results.append(bool(condition))
        print(f"{'PASS' if condition else 'FAIL'} | {name}", flush=True)

    check("No history leaves the question unchanged",
          resolve_question(FOLLOW_UP, []) == FOLLOW_UP)
    check("Follow-up inherits the current law",
          "Karnataka Shops Act" in resolve_question(FOLLOW_UP, [SEED]))
    section = resolve_question("Explain Section 8.", [
        "Explain Section 7 of the Karnataka Shops Act."
    ])
    check("New section inherits Act, not old section",
          "Karnataka Shops Act" in section and "Section 7" not in section)
    check("Explicit topic switch ignores prior law",
          resolve_question(SWITCH, [SEED]) == SWITCH)
    missing = "Explain Article 21 of the Indian Constitution."
    check("Explicit unsupported law does not inherit old context",
          resolve_question(missing, [SEED]) == missing)
    unrelated = "How do I cook vegetable biryani?"
    check("Independent question does not inherit the previous topic",
          resolve_question(unrelated, [SEED]) == unrelated)
    check("Resolved query remains within the 5000-character limit",
          len(resolve_question("What about " + "a" * 4988, [SEED])) <= 5000)

    if "--offline" not in sys.argv:
        try:
            first = ask(SEED)
            check("Initial API question works without history",
                  first.get("resolved_question") == SEED and cited_from(first, SHOP, 13))

            history = [first.get("resolved_question", SEED)] if first.get("sources") else []
            follow = ask(FOLLOW_UP, history)
            check("API follow-up retrieves fresh relevant evidence",
                  follow.get("resolved_question", "") != FOLLOW_UP
                  and cited_from(follow, SHOP, 13))
            print("Follow-up resolved as:", follow.get("resolved_question"))
            print("Follow-up answer:", follow.get("answer", "")[:400])

            switched = ask(SWITCH, history)
            check("API topic switch uses new law",
                  switched.get("resolved_question") == SWITCH
                  and cited_from(switched, LAND, 40))

            unsupported = ask(missing, history)
            check("Unsupported law still abstains with old history",
                  unsupported.get("resolved_question") == missing
                  and not unsupported.get("sources")
                  and "could not find sufficient information"
                      in unsupported.get("answer", "").lower())

            fresh = ask(FOLLOW_UP, [])
            check("Fresh conversation does not receive earlier topic",
                  fresh.get("resolved_question") == FOLLOW_UP)
        except Exception as exc:
            check(f"API evaluation error: {type(exc).__name__}: {exc}", False)

    print(f"\nMemory evaluation: {sum(results)}/{len(results)} checks passed")
    print("These checks test context routing and citations, not legal correctness.")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
