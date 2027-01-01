"""Study-sprint accountability check-ins for the room.

Adopted original slice from a Dec 26 study-challenge study: the creator
funnel is comment-a-keyword -> waitlist -> product. The room version is
the honest inverse: partners see proof, not promises. A check-in carries
day, topic, and the proof note; the room replies with evidence questions,
never hype, and a missed day resumes instead of resetting.

Pure core: builds and validates check-in messages. Sending stays with
the room's existing adapters; nothing here sends, fetches, or stores.
"""

TOPICS = (
    "persuasion", "ai-tools", "nervous-system", "money",
    "stoicism", "communication", "values",
)

# Evidence questions per topic: what a partner asks instead of "great job".
PROOF_QUESTIONS = {
    "persuasion": "Which shortcut did you label, and what did the evidence-only rewrite say?",
    "ai-tools": "Which claim in the reply did you verify yourself, and how?",
    "nervous-system": "What was the trigger, your first body signal, and what settled you?",
    "money": "What were the two calculator results, and your one-line in/out?",
    "stoicism": "What sat in the 'up to me' column, and what did you do about it?",
    "communication": "Say your one honest sentence. Did you rehearse it aloud?",
    "values": "Kept, missed, adjustment — what are the three lines?",
}


def checkin(day, total, topic, proof_note):
    """Build one validated check-in message for the room."""
    if not isinstance(day, int) or not isinstance(total, int):
        raise ValueError("day and total must be integers")
    if total not in (10, 15):
        raise ValueError("sprint total must be 10 or 15")
    if not 1 <= day <= total:
        raise ValueError("day outside the sprint")
    if topic is not None and topic not in TOPICS:
        raise ValueError(f"unknown topic: {topic}")
    note = (proof_note or "").strip()
    if not note:
        raise ValueError("a check-in needs a proof note, not a promise")
    if len(note) > 1000:
        raise ValueError("proof note too long; keep it to the evidence")
    label = topic or "integrate/review/prove"
    question = PROOF_QUESTIONS.get(topic, "What evidence from the sprint changed your mind?")
    return {
        "kind": "study-checkin",
        "day": day,
        "total": total,
        "topic": label,
        "text": f"Study Sprint day {day}/{total} ({label}) proven: {note}",
        "partner_question": question,
    }


def weekly_proof(checkins):
    """Summarise a week of check-ins as evidence, with gaps named."""
    done = sorted({c["day"] for c in checkins if c.get("kind") == "study-checkin"})
    topics = sorted({c["topic"] for c in checkins if c.get("kind") == "study-checkin"})
    return {
        "days_proven": done,
        "count": len(done),
        "topics": topics,
        "line": (
            f"{len(done)} day(s) proven ({', '.join(map(str, done)) or 'none yet'}); "
            f"topics touched: {', '.join(topics) or 'none'}. "
            "A missed day resumes where it left off — it never resets the sprint."
        ),
    }
