"""Journal importance knowledge base and live paper citation fetcher (OpenAlex / Crossref)."""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Annotated, Any

logger = logging.getLogger(__name__)

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aqp.accounts import require_admin
from aqp.import_wizard import read_import_table, read_limited
from aqp.research_outputs import current_participant
from aqp.store import audit, connection


class JournalPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=200)
    issn: str = Field(default="", max_length=40)
    discipline: str = Field(default="管理科学与工程 / 交叉学科", max_length=120)
    cas_quartile: str = Field(default="", max_length=40)
    ccf_rank: str = Field(default="", max_length=40)
    impact_factor: float | None = Field(default=None, ge=0, le=500)
    importance_points: float = Field(default=50, ge=0, le=200)
    catalogue: str = Field(default="", max_length=160)
    version_label: str = Field(default="2025版", max_length=60)
    effective_from: str = Field(default="2025-01-01", max_length=20)
    effective_to: str = Field(default="", max_length=20)
    source_url: str = Field(default="", max_length=300)


def _fetch_citation_external(title: str, doi: str | None = None) -> dict[str, Any]:
    def _norm_title(text: str) -> str:
        return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", text.lower())

    def _norm_doi(text: str) -> str:
        return text.strip().lower().removeprefix("https://doi.org/").removeprefix("http://doi.org/")

    expected_title = _norm_title(title)
    expected_doi = _norm_doi(doi) if doi else ""
    headers = {"User-Agent": "AQP-PGS/1.0 (mailto:research@tongji.edu.cn)"}
    # 1. Try OpenAlex (free, no key, fast)
    try:
        if doi:
            clean_doi = doi.strip().replace("https://doi.org/", "").replace("http://doi.org/", "")
            url = f"https://api.openalex.org/works/https://doi.org/{urllib.parse.quote(clean_doi)}"
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return {
                    "cited_by_count": int(data.get("cited_by_count", 0)),
                    "source": "OpenAlex (DOI)",
                    "matched_title": str(data.get("title") or title),
                    "external_id": str(data.get("id") or ""),
                }
        url = (
            "https://api.openalex.org/works?per-page=3&search="
            + urllib.parse.quote(title.strip())
        )
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            results = data.get("results") or []
            for top in results:
                cand_title = str(top.get("title") or "")
                cand_doi = _norm_doi(str(top.get("doi") or ""))
                if expected_doi and cand_doi and cand_doi != expected_doi:
                    continue
                if expected_title and _norm_title(cand_title) == expected_title:
                    return {
                        "cited_by_count": int(top.get("cited_by_count", 0)),
                        "source": "OpenAlex (Title)",
                        "matched_title": cand_title or title,
                        "external_id": str(top.get("id") or ""),
                    }
    except (urllib.error.URLError, OSError, TimeoutError, ValueError, KeyError) as exc:
        logger.debug("OpenAlex citation lookup failed: %s", exc)

    # 2. Fallback to Crossref
    try:
        url = (
            "https://api.crossref.org/works?rows=3&query.title="
            + urllib.parse.quote(title.strip())
        )
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            items = (data.get("message") or {}).get("items") or []
            for top in items:
                cand_title = str((top.get("title") or [""])[0])
                cand_doi = _norm_doi(str(top.get("DOI") or ""))
                if expected_doi and cand_doi and cand_doi != expected_doi:
                    continue
                if expected_title and _norm_title(cand_title) == expected_title:
                    return {
                        "cited_by_count": int(top.get("is-referenced-by-count", 0)),
                        "source": "Crossref (Title)",
                        "matched_title": cand_title or title,
                        "external_id": str(top.get("DOI") or ""),
                    }
    except (urllib.error.URLError, OSError, TimeoutError, ValueError, KeyError) as exc:
        logger.debug("OpenAlex citation lookup failed: %s", exc)

    raise HTTPException(502, "未能从 OpenAlex / Crossref 检索到该论文的引用数据，请检查网络或论文标题/DOI")


def journal_catalogue(db: sqlite3.Connection, q: str = "") -> dict[str, Any]:
    like = f"%{q.strip()}%"
    rows = db.execute(
        """SELECT id, name, issn, discipline, cas_quartile, ccf_rank,
                  impact_factor, importance_points, catalogue,
                  version_label, effective_from, effective_to, source_url, updated_at
           FROM journal_knowledge
           WHERE (? = '' OR name LIKE ? OR issn LIKE ? OR catalogue LIKE ? OR discipline LIKE ?)
           ORDER BY importance_points DESC, name ASC""",
        (q.strip(), like, like, like, like),
    ).fetchall()
    return {"items": [dict(r) for r in rows], "total": len(rows)}


def citation_papers(
    db: sqlite3.Connection, actor_id: int, roles: list[str], *,
    student_id: int | None = None, require_analysis: bool = False,
) -> dict[str, Any]:
    is_platform_admin = "platform_admin" in roles
    rows = db.execute(
        """SELECT o.id, o.business_key, o.payload,
                  (SELECT count FROM research_citations c WHERE c.output_id=o.id ORDER BY c.snapshot_date DESC, c.version DESC LIMIT 1) AS citation_count,
                  (SELECT source_department FROM research_citations c WHERE c.output_id=o.id ORDER BY c.snapshot_date DESC, c.version DESC LIMIT 1) AS citation_source,
                  (SELECT snapshot_date FROM research_citations c WHERE c.output_id=o.id ORDER BY c.snapshot_date DESC, c.version DESC LIMIT 1) AS citation_date
           FROM research_outputs o WHERE o.active=1 ORDER BY o.id DESC"""
    ).fetchall()
    items = []
    for r in rows:
        p = json.loads(r["payload"]) if isinstance(r["payload"], str) else {}
        participants = p.get("participants") or []
        if (require_analysis or student_id is not None or not is_platform_admin) and not any(
            (access := current_participant(db, actor_id, "research_papers", "view", participant))[0]
            and (student_id is None or (access[1] is not None and access[1]["id"] == student_id))
            and (not require_analysis or current_participant(db, actor_id, "research_papers", "analyze", participant)[0])
            for participant in participants
        ):
            continue
        items.append(
            {
                "id": int(r["id"]),
                "business_key": r["business_key"],
                "title": p.get("title") or p.get("题名") or r["business_key"],
                "journal": p.get("journal") or p.get("期刊") or "",
                "year": p.get("year") or p.get("年度") or "",
                "doi": p.get("doi") or p.get("DOI") or "",
                "citation_count": r["citation_count"],
                "citation_source": r["citation_source"],
                "citation_date": r["citation_date"],
            }
        )
    return {"items": items, "total": len(items)}


def register_journal_knowledge(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    @app.get("/api/journal-knowledge")
    def list_journals(request: Request, q: str = "") -> dict[str, Any]:
        with connection(path) as db:
            current(db, request)
            return journal_catalogue(db, q)

    @app.post("/api/journal-knowledge")
    def upsert_journal(body: JournalPayload, request: Request) -> dict[str, Any]:
        now = int(time.time())
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
            db.execute("BEGIN IMMEDIATE")
            existing = db.execute("SELECT * FROM journal_knowledge WHERE name=?", (body.name,)).fetchone()
            if existing and all(existing[key] == value for key, value in body.model_dump().items()):
                raise HTTPException(409, "该期刊及字段内容已存在，重复录入已跳过")
            db.execute(
                """INSERT INTO journal_knowledge
                   (name, issn, discipline, cas_quartile, ccf_rank, impact_factor, importance_points, catalogue,
                    version_label, effective_from, effective_to, source_url, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(name) DO UPDATE SET
                     issn=excluded.issn,
                     discipline=excluded.discipline,
                     cas_quartile=excluded.cas_quartile,
                     ccf_rank=excluded.ccf_rank,
                     impact_factor=excluded.impact_factor,
                     importance_points=excluded.importance_points,
                     catalogue=excluded.catalogue,
                     version_label=excluded.version_label,
                     effective_from=excluded.effective_from,
                     effective_to=excluded.effective_to,
                     source_url=excluded.source_url,
                     updated_at=excluded.updated_at""",
                (
                    body.name,
                    body.issn,
                    body.discipline,
                    body.cas_quartile,
                    body.ccf_rank,
                    body.impact_factor,
                    body.importance_points,
                    body.catalogue,
                    body.version_label,
                    body.effective_from,
                    body.effective_to,
                    body.source_url,
                    now,
                ),
            )
            row = db.execute("SELECT * FROM journal_knowledge WHERE name=?", (body.name,)).fetchone()
            audit(db, actor["id"], "journal_knowledge.upsert", str(row["id"]))
            db.commit()
            return {**dict(row), "updated": existing is not None}

    @app.delete("/api/journal-knowledge/{journal_id}", status_code=204)
    def delete_journal(journal_id: int, request: Request) -> None:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            require_admin(actor)
            db.execute("DELETE FROM journal_knowledge WHERE id=?", (journal_id,))
            audit(db, actor["id"], "journal_knowledge.delete", str(journal_id))
            db.commit()

    @app.post("/api/journal-knowledge/import")
    async def import_journals(request: Request, file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            require_admin(actor)
        raw = await read_limited(file)
        columns = {"期刊名称": ("期刊名称", "期刊", "name")}
        rows = read_import_table(file.filename or "", raw, columns)

        upserted = 0
        duplicates = 0
        errors = []
        now = int(time.time())
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            require_admin(actor)
            for number, r in rows:
                name = next((r[key] for key in columns["期刊名称"] if r.get(key)), "")
                imp = r.get("影响因子") or r.get("impact_factor")
                points = r.get("重要度分值") or r.get("分值") or r.get("importance_points") or 50
                try:
                    body = JournalPayload(name=name, impact_factor=imp, importance_points=points)
                except ValidationError as exc:
                    labels = {"name": "期刊名称须为 1–200 字", "impact_factor": "影响因子须为 0–500",
                              "importance_points": "重要度分值须为 0–200"}
                    errors.append({"row": number, "message": "；".join(labels[e["loc"][0]] for e in exc.errors())})
                    continue
                cursor = db.execute(
                    """INSERT INTO journal_knowledge
                       (name, issn, discipline, cas_quartile, ccf_rank, impact_factor, importance_points, catalogue, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(name) DO NOTHING""",
                    (body.name, r.get("ISSN") or r.get("issn") or "",
                     r.get("学科") or r.get("discipline") or body.discipline,
                     r.get("中科院分区") or r.get("cas_quartile") or "",
                     r.get("CCF分级") or r.get("ccf_rank") or "",
                     body.impact_factor, body.importance_points,
                     r.get("目录级别") or r.get("catalogue") or "", now),
                )
                upserted += cursor.rowcount
                duplicates += 1 - cursor.rowcount
            if upserted:
                audit(db, actor["id"], "journal_knowledge.import", "journal_knowledge", details={"upserted": upserted})
            db.commit()
        return {"total": len(rows), "upserted": upserted, "duplicates": duplicates, "errors": errors}

    @app.get("/api/journal-knowledge/citations/papers")
    def list_papers_for_citations(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            return citation_papers(db, actor["id"], json.loads(actor["roles"]))

    @app.post("/api/journal-knowledge/citations/fetch/{output_id}")
    def fetch_paper_citation(output_id: int, request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
            row = db.execute(
                "SELECT id, business_key, payload FROM research_outputs WHERE id=? AND active=1",
                (output_id,),
            ).fetchone()
            if row is None:
                raise HTTPException(404, "未找到该科研论文记录")
            p = json.loads(row["payload"]) if isinstance(row["payload"], str) else {}
            title = str(p.get("title") or p.get("题名") or row["business_key"])
            doi = str(p.get("doi") or p.get("DOI") or "") or None

        fetched = _fetch_citation_external(title, doi)
        today = date.today().isoformat()
        now = int(time.time())
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            require_admin(actor)
            ver_row = db.execute(
                "SELECT COALESCE(MAX(version), 0) FROM research_citations WHERE output_id=? AND snapshot_date=?",
                (output_id, today),
            ).fetchone()
            next_ver = int(ver_row[0]) + 1
            db.execute(
                """INSERT INTO research_citations
                   (output_id, snapshot_date, version, count, source_department, actor_id, reason, created_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (
                    output_id,
                    today,
                    next_ver,
                    int(fetched["cited_by_count"]),
                    str(fetched["source"]),
                    actor["id"],
                    f"自动检索匹配：{fetched['matched_title'][:120]}",
                    now,
                ),
            )
            audit(db, actor["id"], "journal_knowledge.fetch_citation", str(output_id), details={"count": fetched["cited_by_count"]})
            db.commit()
        return {
            "output_id": output_id,
            "title": title,
            "citation_date": today,
            **fetched,
        }
