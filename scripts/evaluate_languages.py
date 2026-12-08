"""Run from the project root (server running for live tests)."""
import json
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.language import (
    answer_language, detect_language, normalize_question,
    finalize_language, script_counts,
)
from backend.memory import resolve_question

URL = "http://127.0.0.1:8000/ask"
SHOP = "karnataka_shops_1961.pdf"
EN = "Explain Section 7 of the Karnataka Shops Act."
KN = "ಕರ್ನಾಟಕ ಅಂಗಡಿಗಳು ಮತ್ತು ವಾಣಿಜ್ಯ ಸಂಸ್ಥೆಗಳ ಕಾಯ್ದೆಯ ಸೆಕ್ಷನ್ 7 ಅನ್ನು ವಿವರಿಸಿ."
HI = "कर्नाटक दुकान और वाणिज्यिक प्रतिष्ठान अधिनियम की धारा 7 समझाइए।"
FOLLOW = "ಓವರ್‌ಟೈಮ್ ಬಗ್ಗೆ ಏನು?"


_last_request_finished = None


def ask(question, **fields):
    global _last_request_finished
    # Pace live tests so they do not deliberately burst the shared API quota.
    if _last_request_finished is not None:
        pause = 15 - (time.monotonic() - _last_request_finished)
        if pause > 0:
            time.sleep(pause)
    payload = json.dumps({"question": question, **fields}).encode("utf-8")
    req = Request(URL, data=payload, method="POST",
                  headers={"Content-Type": "application/json"})
    try:
        with urlopen(req, timeout=180) as response:
            return json.load(response)
    except HTTPError as exc:
        try:
            detail = json.load(exc).get("detail", exc.reason)
        except (ValueError, AttributeError):
            detail = exc.reason
        raise HTTPError(exc.url, exc.code, str(detail), exc.headers, None) from exc
    finally:
        _last_request_finished = time.monotonic()


def cited_shop(result, language):
    sources = result.get("sources", [])
    answer = result.get("answer", "")
    cited = {int(number) for number in re.findall(r"\[(\d+)\]", answer)}
    return (result.get("language") == language and bool(sources)
            and all(s["filename"] == SHOP for s in sources)
            and any(s["page"] == 13 for s in sources)
            and cited == {s["citation"] for s in sources}
            and (language == "en" or script_counts(answer)[language] >= 10))


def main():
    checks = []

    def check(name, condition):
        checks.append(bool(condition))
        print(f"{'PASS' if condition else 'FAIL'} | {name}", flush=True)

    check("Detect English", detect_language(EN) == "en")
    check("Detect Kannada", detect_language(KN) == "kn")
    check("Detect Hindi", detect_language(HI) == "hi")
    check("Mixed script and English law name", detect_language("Karnataka Rent Act ವಿವರಿಸಿ") == "kn")
    check("Explicit answer language overrides auto", answer_language(KN, "hi") == "hi")
    check("Auto response follows question", answer_language(HI) == "hi")
    check("English bypasses translation",
          normalize_question(EN, lambda _: None) == EN)
    check("Kannada routes to English retrieval",
          normalize_question(KN, lambda _: EN) == EN)
    check("Hindi routes to English retrieval",
          normalize_question(HI, lambda _: EN) == EN)
    try:
        normalize_question(KN, lambda _: KN)
        check("Invalid translation rejected", False)
    except ValueError:
        check("Invalid translation rejected", True)
    check("Translated follow-up inherits Act",
          "Karnataka Shops Act" in resolve_question(
              normalize_question(FOLLOW, lambda _: "What about overtime?"), [EN]))
    fallback, sources = finalize_language("INSUFFICIENT", [], "hi")
    check("Local-language abstention without citations",
          detect_language(fallback) == "hi" and not sources)
    fallback, sources = finalize_language("English answer [1]", [{"citation": 1}], "kn")
    check("Wrong-language response fails closed",
          detect_language(fallback) == "kn" and not sources)

    if "--offline" not in sys.argv:
        cases = [
            ("English compatibility", lambda: cited_shop(ask(EN), "en")),
            ("Kannada automatic output", lambda: cited_shop(ask(KN), "kn")),
            ("Hindi automatic output", lambda: cited_shop(ask(HI), "hi")),
            ("English question, Kannada answer", lambda: cited_shop(ask(EN, language="kn"), "kn")),
            ("Hindi question, English answer", lambda: cited_shop(ask(HI, language="en"), "en")),
        ]
        for name, test in cases:
            try:
                check(name, test())
            except Exception as exc:
                check(f"{name}: {type(exc).__name__}: {exc}", False)
        try:
            result = ask(FOLLOW, history=[EN])
            check("Kannada follow-up keeps English legal topic",
                  result.get("language") == "kn"
                  and "Karnataka Shops Act" in result.get("resolved_question", "")
                  and cited_shop(result, "kn"))
        except Exception as exc:
            check(f"Kannada follow-up: {exc}", False)
        try:
            result = ask("भारतीय संविधान के अनुच्छेद 21 की व्याख्या करें।")
            check("Unavailable law abstains in Hindi", result.get("language") == "hi"
                  and detect_language(result.get("answer", "")) == "hi"
                  and not result.get("sources"))
        except Exception as exc:
            check(f"Hindi abstention: {exc}", False)
        try:
            ask(EN, language="invalid")
            check("Reject unsupported language code", False)
        except HTTPError as exc:
            check("Reject unsupported language code", exc.code == 422)
        except Exception as exc:
            check(f"Language validation: {exc}", False)

    print(f"\nLanguage evaluation: {sum(checks)}/{len(checks)} checks passed")
    print("Review translated claims against original PDFs; script and citation checks do not prove legal accuracy.")
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
