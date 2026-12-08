"""Evaluate Stage 8. Use --offline to test SQLite without the server."""
import http.cookiejar
import json
from pathlib import Path
import sys
import tempfile
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import chat_store

URL = "http://127.0.0.1:8000"
SEED = "What are daily and weekly hours of work under the Karnataka Shops Act?"
FOLLOW_UP = "What about overtime?"
SOURCE = [{"filename": "karnataka_shops_1961.pdf", "page": 13,
           "citation": 1, "document": "Karnataka Shops Act", "score": .8}]


def call(client, path, method="GET", payload=None, expected=200):
    req = Request(URL + path, method=method,
                  data=json.dumps(payload).encode() if payload is not None else None,
                  headers={"Content-Type": "application/json"})
    try:
        with client.open(req, timeout=100) as response:
            assert response.status == expected, response.status
            return json.load(response)
    except HTTPError as exc:
        if exc.code != expected:
            raise
        return json.loads(exc.read())


def main():
    results = []

    def check(name, condition):
        results.append(bool(condition))
        print(f"{'PASS' if condition else 'FAIL'} | {name}", flush=True)

    original = chat_store.DB_PATH
    with tempfile.TemporaryDirectory() as directory:
        chat_store.DB_PATH = Path(directory) / "test.sqlite3"
        try:
            a = chat_store.owner_from_token(chat_store.new_owner_token())
            b = chat_store.owner_from_token(chat_store.new_owner_token())
            check("Distinct browser identities", a != b and a and b)
            chat = chat_store.save_turn(a, None, SEED, SEED, "Synthetic answer [1]", SOURCE)
            check("SQLite persists across connections",
                  chat_store.get_chat(a, chat)["turns"][0]["sources"] == SOURCE)
            check("Another browser cannot read saved chat",
                  chat_store.get_chat(b, chat) is None and not chat_store.list_chats(b))
            chat_store.save_turn(a, chat, FOLLOW_UP, FOLLOW_UP + " under Shops Act",
                                 "Synthetic follow-up [1]", SOURCE)
            check("Conversation history restored", len(chat_store.get_chat(a, chat)["history"]) == 2)
            chat_store.save_turn(a, chat, "Unsupported question", "Unsupported question",
                                 "Insufficient context", [])
            check("Abstention resets remembered topic", chat_store.get_chat(a, chat)["history"] == [])
            check("Deletion respects ownership", not chat_store.delete_chat(b, chat))
            check("Delete saved conversation", chat_store.delete_chat(a, chat)
                  and chat_store.get_chat(a, chat) is None and not chat_store.list_chats(a))
        finally:
            chat_store.DB_PATH = original

    if "--offline" not in sys.argv:
        client = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
        other = build_opener(HTTPCookieProcessor(http.cookiejar.CookieJar()))
        created = None
        try:
            initial = call(client, "/chats")
            check("Saving is off by default", not initial["enabled"] and initial["chats"] == [])
            check("Saving requires opt-in",
                  "detail" in call(client, "/ask", "POST",
                                   {"question": SEED, "save_chat": True}, 403))
            call(client, "/chats/preferences", "POST", {"enabled": True})
            first = call(client, "/ask", "POST", {"question": SEED, "save_chat": True})
            created = first.get("chat_id")
            check("API creates saved chat", bool(created) and bool(first.get("sources")))
            if created:
                path = "/chats/" + created
                restored = call(client, path)
                check("API restores question, answer and citations",
                      len(restored["turns"]) == 1 and restored["turns"][0]["sources"] == first["sources"]
                      and restored["turns"][0]["answer"] == first["answer"])
                check("Other browser cannot access the chat",
                      "detail" in call(other, path, expected=404)
                      and "detail" in call(other, path, "DELETE", expected=404))
                follow = call(client, "/ask", "POST", {
                    "question": FOLLOW_UP, "save_chat": True, "chat_id": created})
                check("Reopened chat continues with stored context",
                      follow.get("chat_id") == created
                      and follow.get("resolved_question") != FOLLOW_UP
                      and bool(follow.get("sources"))
                      and len(call(client, path)["turns"]) == 2)
                call(client, "/chats/preferences", "POST", {"enabled": False})
                check("Pause stops new saves but preserves existing chat",
                      not call(client, "/chats")["enabled"]
                      and "detail" in call(client, "/ask", "POST",
                                         {"question": SEED, "save_chat": True}, 403)
                      and bool(call(client, path)["turns"]))
                call(client, path, "DELETE")
                check("API deletion removes saved chat", "detail" in call(client, path, expected=404))
                created = None
        except Exception as exc:
            check(f"API error: {type(exc).__name__}: {exc}", False)
        finally:
            if created:
                try:
                    call(client, "/chats/" + created, "DELETE")
                except Exception:
                    print("Could not clean up the synthetic test conversation.")

    print(f"\nHistory evaluation: {sum(results)}/{len(results)} checks passed")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
