from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import ROOT, Settings, load_business
from app.knowledge import KnowledgeBase, tokenize
from app.main import create_app
from app.responder import Reply, Responder

BUSINESS_DIR = ROOT / "business"


@pytest.fixture(scope="module")
def kb() -> KnowledgeBase:
    return KnowledgeBase.from_dir(BUSINESS_DIR / "knowledge", load_business(BUSINESS_DIR).get("search_stopwords"))


@pytest.fixture
def offline(kb) -> Responder:
    return Responder(load_business(BUSINESS_DIR), kb, api_key=None, model="")


def make_client(tmp_path: Path, responder=None, **overrides) -> TestClient:
    settings = Settings(business_dir=BUSINESS_DIR, db_path=tmp_path / "test.db", gemini_api_key=None,
                        gemini_model="", admin_password="s3cret", **overrides)
    return TestClient(create_app(settings, responder))


# --- retrieval ---------------------------------------------------------------

@pytest.mark.parametrize("question, heading", [
    ("How much is a membership?", "Membership plans and prices"),
    ("Can I try it for free?", "Free 7-day pass"),
    ("What classes do you run?", "Group classes we offer"),
    ("What are your hours?", "Opening hours"),
    ("how do I cancel", "Cancelling a membership"),
    ("can I pause my membership", "Freezing a membership"),
    ("where are you located", "Address and directions"),
    ("is there parking", "Parking"),
    ("open on christmas?", "Holiday hours"),
    ("What classes do you run?", "Group classes we offer"),
    ("What are the class times on Tuesday?", "Weekly class schedule and times"),
    ("Do you offer corporate memberships?", "Corporate memberships"),
    ("can I pause my membership instead", "Freezing a membership"),
    ("how much is a day pass", "Drop-in day pass and class packs"),
])
def test_retrieval_finds_the_right_section(kb, question, heading):
    assert kb.search(question, k=1)[0].chunk.heading == heading


def test_business_name_words_are_ignored_in_search(kb):
    assert kb.search("northline gym", k=1) == []


def test_stemming_matches_plurals_and_verb_forms():
    assert tokenize("classes cancelling memberships") == tokenize("class cancel membership")


# --- offline responder -------------------------------------------------------

def test_offline_answers_from_the_knowledge(offline):
    r = offline.reply("Do you have a sauna?", [])
    assert r.answered and "sauna" in r.answer.lower() and r.mode == "offline"


@pytest.mark.parametrize("question", ["are dogs allowed", "do you sell protein powder online", "what's the weather"])
def test_offline_admits_gaps_instead_of_guessing(offline, question):
    assert offline.reply(question, []).answered is False


@pytest.mark.parametrize("message", ["I want to sign up", "I'd like to claim the free 7-day pass",
                                     "I want to sign up for All-In Monthly"])
def test_offline_spots_sign_up_intent(offline, message):
    reply = offline.reply(message, [])
    assert reply.lead_intent is True and reply.answered is True


def test_website_buttons_get_answers(offline):
    """Every data-ask button on the demo site must get a real answer, even offline."""
    import re
    html = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
    business = load_business(BUSINESS_DIR)
    asks = set(re.findall(r'data-ask="([^"]+)"', html)) | set(business["quick_replies"])
    unanswered = [q.replace("&#39;", "'") for q in asks if not offline.reply(q.replace("&#39;", "'"), []).answered]
    assert unanswered == []


def test_gemini_failure_falls_back_to_offline(kb):
    class Broken:
        class models:
            @staticmethod
            def generate_content(**_):
                raise RuntimeError("429 quota exceeded")

    r = Responder(load_business(BUSINESS_DIR), kb, api_key=None, model="x")
    r.client = Broken()
    reply = r.reply("Do you have a sauna?", [])
    assert reply.mode == "offline" and reply.answered


# --- API ---------------------------------------------------------------------

def test_chat_keeps_one_conversation_and_logs_gaps(tmp_path):
    client = make_client(tmp_path)
    first = client.post("/api/chat", json={"message": "Is there parking?"}).json()
    cid = first["conversation_id"]
    second = client.post("/api/chat", json={"message": "are dogs allowed", "conversation_id": cid}).json()
    assert second["conversation_id"] == cid and second["answered"] is False

    headers = {"X-Admin-Key": "s3cret"}
    overview = client.get("/api/admin/overview", headers=headers).json()
    assert overview["stats"]["conversations"] == 1
    assert overview["stats"]["questions"] == 2
    assert overview["stats"]["answer_rate"] == 50
    assert [q["question"] for q in overview["unanswered"]] == ["are dogs allowed"]

    client.post("/api/chat", json={"message": "Are dogs allowed?"})
    gaps = client.get("/api/admin/overview", headers=headers).json()["unanswered"]
    assert len(gaps) == 1 and gaps[0]["times"] == 2  # repeats are grouped, case and "?" ignored
    transcript = client.get(f"/api/admin/conversations/{cid}", headers=headers).json()
    assert [m["role"] for m in transcript["messages"]] == ["user", "assistant", "user", "assistant"]


def test_history_is_passed_to_the_responder(tmp_path):
    seen = []

    class Spy:
        mode = "ai"

        def reply(self, message, history):
            seen.append([m["text"] for m in history])
            return Reply("ok", True, False)

    client = make_client(tmp_path, responder=Spy())
    cid = client.post("/api/chat", json={"message": "one"}).json()["conversation_id"]
    client.post("/api/chat", json={"message": "two", "conversation_id": cid})
    assert seen == [[], ["one", "ok"]]


def test_chat_rejects_empty_and_huge_messages(tmp_path):
    client = make_client(tmp_path)
    assert client.post("/api/chat", json={"message": "   "}).status_code == 422
    assert client.post("/api/chat", json={"message": "x" * 501}).status_code == 422


def test_chat_is_rate_limited(tmp_path):
    client = make_client(tmp_path, chat_rate_per_min=2)
    codes = [client.post("/api/chat", json={"message": "hi"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_lead_needs_a_way_to_reach_the_visitor(tmp_path):
    client = make_client(tmp_path)
    assert client.post("/api/leads", json={"name": "Sam"}).status_code == 422
    assert client.post("/api/leads", json={"name": "Sam", "email": "not-an-email"}).status_code == 422
    res = client.post("/api/leads", json={"name": "Sam Lee", "phone": "613 555 0100", "interest": "Free 7-day pass"})
    assert res.status_code == 201 and "Sam" in res.json()["message"]


def test_admin_requires_password_and_updates_lead_status(tmp_path):
    client = make_client(tmp_path)
    lead_id = client.post("/api/leads", json={"name": "Sam", "email": "sam@example.com"}).json()["id"]
    assert client.get("/api/admin/overview").status_code == 401
    assert client.get("/api/admin/overview", headers={"X-Admin-Key": "wrong"}).status_code == 401

    headers = {"X-Admin-Key": "s3cret"}
    assert client.patch(f"/api/admin/leads/{lead_id}", json={"status": "won"}, headers=headers).status_code == 200
    assert client.patch(f"/api/admin/leads/{lead_id}", json={"status": "bogus"}, headers=headers).status_code == 422
    assert client.patch("/api/admin/leads/999", json={"status": "won"}, headers=headers).status_code == 404
    leads = client.get("/api/admin/overview", headers=headers).json()["leads"]
    assert leads[0]["status"] == "won"


def test_public_config_hides_secrets(tmp_path):
    cfg = make_client(tmp_path).get("/api/config").json()
    assert cfg["name"] == "Northline Fitness" and cfg["mode"] == "offline"
    assert cfg["demo_admin"] is False  # the test password isn't the demo default
    assert "s3cret" not in str(cfg)


def test_pages_are_served(tmp_path):
    client = make_client(tmp_path)
    for path in ["/", "/admin", "/favicon.ico", "/static/widget.js", "/static/site.css", "/static/admin.js"]:
        assert client.get(path).status_code == 200, path
