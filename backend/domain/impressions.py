"""Assign physical dies and verify current edition impression slips."""
from pydantic import BaseModel

from core.errors import DomainError
from domain.editions import working_edition
from domain.terms import Chapter, Reference


class DieInput(BaseModel):
    serial: Reference
    chapter: Chapter
    custodian: str


class StampInput(BaseModel):
    chapter: Chapter
    serial: Reference
    slip_ref: Reference


def register_die(conn, body):
    owner = conn.execute("SELECT role FROM users WHERE username=%s AND active", (body.custodian,)).fetchone()
    if owner is None or owner["role"] not in {"operator", "admin"}:
        raise DomainError(409, "A stamp custodian must be an active filing officer")
    return conn.execute(
        "INSERT INTO stamp_dies (serial,chapter,custodian) VALUES (%s,%s,%s) RETURNING *",
        (body.serial, body.chapter.value, body.custodian),
    ).fetchone()


def die(conn, serial, *, lock=False):
    sql = "SELECT * FROM stamp_dies WHERE serial=%s"
    row = conn.execute(sql + (" FOR UPDATE" if lock else ""), (serial,)).fetchone()
    if row is None:
        raise DomainError(404, "Physical stamp die not registered")
    return row


def retire(conn, serial):
    die(conn, serial, lock=True)
    row = conn.execute(
        "UPDATE stamp_dies SET retired_at=now() WHERE serial=%s AND retired_at IS NULL RETURNING *",
        (serial,),
    ).fetchone()
    if row is None:
        raise DomainError(409, "Physical stamp die already retired")
    return row


def impress(conn, code, edition, body, actor):
    working_edition(conn, code, edition)
    details = die(conn, body.serial, lock=True)
    if details["retired_at"] or details["chapter"] != body.chapter.value:
        raise DomainError(409, "The physical stamp serial is retired or belongs to another chapter")
    if details["custodian"] != actor:
        raise DomainError(403, "Only the assigned physical stamp custodian may confirm this impression")
    existing = conn.execute(
        "SELECT carried_from_edition FROM stamp_impressions "
        "WHERE notice_code=%s AND edition=%s AND chapter=%s",
        (code, edition, body.chapter.value),
    ).fetchone()
    if existing and existing["carried_from_edition"] is None:
        raise DomainError(409, "Chapter already holds a verified impression slip for this edition")
    if existing:
        conn.execute(
            "DELETE FROM stamp_impressions WHERE notice_code=%s AND edition=%s AND chapter=%s",
            (code, edition, body.chapter.value),
        )
    return conn.execute(
        "INSERT INTO stamp_impressions (notice_code,edition,chapter,serial,slip_ref,impressed_by) "
        "VALUES (%s,%s,%s,%s,%s,%s) RETURNING *",
        (code, edition, body.chapter.value, body.serial, body.slip_ref, actor),
    ).fetchone()


def carry_forward(conn, code, edition):
    working_edition(conn, code, edition)
    if edition < 2:
        raise DomainError(409, "No earlier edition holds slips to carry forward")
    latest = conn.execute(
        "SELECT required FROM chapter_plans WHERE notice_code=%s AND edition=%s ORDER BY id DESC LIMIT 1",
        (code, edition),
    ).fetchone()
    if latest is None:
        raise DomainError(409, "Estimate the chapter plan before carrying slips forward")
    required = set(latest["required"])
    source = conn.execute(
        "SELECT * FROM stamp_impressions WHERE notice_code=%s AND edition=%s ORDER BY chapter",
        (code, edition - 1),
    ).fetchall()
    settled = {row["chapter"] for row in conn.execute(
        "SELECT chapter FROM stamp_impressions WHERE notice_code=%s AND edition=%s", (code, edition),
    ).fetchall()}
    carried = []
    for row in source:
        if row["chapter"] not in required or row["chapter"] in settled:
            continue
        carried.append(conn.execute(
            "INSERT INTO stamp_impressions "
            "(notice_code,edition,chapter,serial,slip_ref,impressed_by,carried_from_edition) "
            "VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING *",
            (code, edition, row["chapter"], row["serial"], row["slip_ref"],
             row["impressed_by"], edition - 1),
        ).fetchone())
    return {"carried": carried}
