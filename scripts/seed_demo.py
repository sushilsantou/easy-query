"""Fill the database with sample visitor conversations and leads, so the owner dashboard
looks lived-in when you demo it to a client.

    python scripts/seed_demo.py            # add the sample data
    python scripts/seed_demo.py --reset    # delete the database first

Replies are produced by the real assistant in offline mode, so the transcripts match
what the app actually answers. All names, emails and phone numbers are fictional.
"""

from __future__ import annotations

import argparse
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings, load_business  # noqa: E402
from app.db import Database  # noqa: E402
from app.knowledge import KnowledgeBase  # noqa: E402
from app.responder import Responder  # noqa: E402

# (questions in one visit, lead to leave or None)
VISITS = [
    (["How much is a membership?", "Is there a student discount?"],
     dict(name="Priya Raman", email="priya.r@example.com", phone=None, interest="Membership sign-up",
          note="uOttawa student, wants All-In", status="contacted")),
    (["Can I try it for free?", "I want to book the free pass"],
     dict(name="Marcus Dubois", email=None, phone="(613) 555-0187", interest="Free 7-day pass",
          note="Prefers evenings", status="new")),
    (["Do you have a sauna?", "is there parking"], None),
    (["What classes do you run?", "yoga on saturday"], None),
    (["personal trainer price", "I'm interested in personal training after knee physio"],
     dict(name="Hannah Lee", email="hannah.lee@example.com", phone="(613) 555-0123", interest="Personal training",
          note="Cleared by physio in November", status="won")),
    (["do you have a swimming pool"], None),
    (["What are your hours?", "open on christmas?"], None),
    (["are dogs allowed"], None),
    (["how do I cancel", "can I pause my membership instead"], None),
    (["Do you offer corporate memberships?"],
     dict(name="Daniel Okafor", email="d.okafor@example.com", phone=None, interest="Membership sign-up",
          note="Team of 12 at a design studio nearby", status="new")),
    (["do you sell protein powder online"], None),
    (["how much is a day pass", "do you have showers"], None),
]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reset", action="store_true", help="delete the existing database first")
    args = parser.parse_args()

    settings = Settings.from_env()
    if args.reset and settings.db_path.exists():
        settings.db_path.unlink()
    business = load_business(settings.business_dir)
    kb = KnowledgeBase.from_dir(settings.business_dir / "knowledge", business.get("search_stopwords"))
    responder = Responder(business, kb, None, "")
    db = Database(settings.db_path)

    rng = random.Random(7)
    now = datetime.now(timezone.utc)
    for i, (questions, lead) in enumerate(VISITS):
        t = now - timedelta(days=6 * (len(VISITS) - i) / len(VISITS), minutes=rng.randint(0, 600))
        stamp = lambda: t.isoformat(timespec="seconds")  # noqa: E731
        cid = db.ensure_conversation(None, at=stamp())
        for q in questions:
            history = db.history(cid)
            db.add_message(cid, "user", q, at=stamp())
            t += timedelta(seconds=rng.randint(3, 9))
            reply = responder.reply(q, history)
            db.add_message(cid, "assistant", reply.answer, answered=reply.answered, mode="offline", at=stamp())
            t += timedelta(seconds=rng.randint(20, 90))
        if lead:
            db.add_lead(conversation_id=cid, at=stamp(), **lead)

    print(f"Seeded {len(VISITS)} conversations into {settings.db_path}")
    print("Stats:", db.stats())


if __name__ == "__main__":
    main()
