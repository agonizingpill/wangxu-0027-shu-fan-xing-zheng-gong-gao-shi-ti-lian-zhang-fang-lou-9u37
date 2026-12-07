"""Persist route suggestions against the exact edition that was analyzed."""
from psycopg.types.json import Jsonb

from core.errors import DomainError
from core.jobs import enqueue
from domain.chain_model import infer
from domain.editions import current_edition, exact_edition, working_edition
from domain.precedents import snapshot
from domain.terms import Chapter


def request_plan(conn, code, edition):
    working_edition(conn, code, edition)
    return enqueue(conn, "infer_chapters", {"code": code, "edition": edition})


def plan(conn, code, edition, plan_id):
    row = conn.execute(
        "SELECT * FROM chapter_plans WHERE notice_code=%s AND edition=%s AND id=%s", (code, edition, plan_id),
    ).fetchone()
    if row is None:
        raise DomainError(404, "Chapter plan not found for this notice edition")
    return row


def estimate(conn, code, edition):
    current = working_edition(conn, code, edition)
    rows, digest = snapshot(conn)
    scores, neighbors = infer(current["topics"], rows)
    required = sorted({Chapter.REGISTRY.value, *current["mandatory_chapters"],
                       *(chapter for chapter, score in scores.items() if score >= .55)})
    return conn.execute(
        "INSERT INTO chapter_plans (notice_code,edition,required,neighbors,training_digest,scores) "
        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (code, edition, required, Jsonb(neighbors), digest, Jsonb(scores)),
    ).fetchone()


def basis(conn, code, edition):
    requested = exact_edition(conn, code, edition)
    active = current_edition(conn, code)
    latest = conn.execute(
        "SELECT * FROM chapter_plans WHERE notice_code=%s AND edition=%s ORDER BY id DESC LIMIT 1",
        (code, edition),
    ).fetchone()
    slips = {row["chapter"]: row for row in conn.execute(
        "SELECT chapter,serial,slip_ref,impressed_by,carried_from_edition,recorded_at "
        "FROM stamp_impressions WHERE notice_code=%s AND edition=%s ORDER BY chapter",
        (code, edition),
    ).fetchall()}
    chapters = []
    for chapter in (latest["required"] if latest else []):
        if chapter in requested["mandatory_chapters"]:
            origin, score = "explicit", None
        elif chapter == Chapter.REGISTRY.value:
            origin, score = "system", None
        else:
            origin, score = "inferred", latest["scores"].get(chapter)
        chapters.append({
            "chapter": chapter,
            "basis": origin,
            "score": score,
            "impression": slips.get(chapter),
        })
    missing = [item["chapter"] for item in chapters if item["impression"] is None]
    attested = conn.execute(
        "SELECT 1 FROM rehearsal_dispatches WHERE notice_code=%s AND edition=%s", (code, edition),
    ).fetchone() is not None
    return {
        "notice_code": code,
        "edition": edition,
        "current": bool(active) and active["edition"] == edition,
        "plan_id": latest["id"] if latest else None,
        "chapters": chapters,
        "missing": missing,
        "ready": latest is not None and not missing,
        "attested": attested,
    }
