"""Journal importance knowledge base and live paper citation fetcher (OpenAlex / Crossref)."""
from __future__ import annotations

import csv
import io
import json
import logging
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
from pydantic import BaseModel, ConfigDict, Field

from aqp.accounts import require_admin
from aqp.research_outputs import current_participant
from aqp.store import audit, connection
from aqp.tabular import excel_rows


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
            "https://api.openalex.org/works?per-page=1&search="
            + urllib.parse.quote(title.strip())
        )
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            results = data.get("results") or []
            if results:
                top = results[0]
                return {
                    "cited_by_count": int(top.get("cited_by_count", 0)),
                    "source": "OpenAlex (Title)",
                    "matched_title": str(top.get("title") or title),
                    "external_id": str(top.get("id") or ""),
                }
    except (urllib.error.URLError, OSError, TimeoutError, ValueError, KeyError) as exc:
        logger.debug("OpenAlex citation lookup failed: %s", exc)

    # 2. Fallback to Crossref
    try:
        url = (
            "https://api.crossref.org/works?rows=1&query.title="
            + urllib.parse.quote(title.strip())
        )
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            items = (data.get("message") or {}).get("items") or []
            if items:
                top = items[0]
                return {
                    "cited_by_count": int(top.get("is-referenced-by-count", 0)),
                    "source": "Crossref (Title)",
                    "matched_title": str((top.get("title") or [title])[0]),
                    "external_id": str(top.get("DOI") or ""),
                }
    except (urllib.error.URLError, OSError, TimeoutError, ValueError, KeyError) as exc:
        logger.debug("OpenAlex citation lookup failed: %s", exc)

    raise HTTPException(502, "未能从 OpenAlex / Crossref 检索到该论文的引用数据，请检查网络或论文标题/DOI")


def register_journal_knowledge(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    @app.get("/api/journal-knowledge")
    def list_journals(request: Request, q: str = "") -> dict[str, Any]:
        with connection(path) as db:
            current(db, request)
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

    @app.post("/api/journal-knowledge")
    def upsert_journal(body: JournalPayload, request: Request) -> dict[str, Any]:
        now = int(time.time())
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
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
            return dict(row)

    @app.delete("/api/journal-knowledge/{journal_id}", status_code=204)
    def delete_journal(journal_id: int, request: Request) -> None:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
            db.execute("DELETE FROM journal_knowledge WHERE id=?", (journal_id,))
            audit(db, actor["id"], "journal_knowledge.delete", str(journal_id))
            db.commit()

    @app.post("/api/journal-knowledge/import")
    async def import_journals(request: Request, file: Annotated[UploadFile, File()]) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
        raw = await file.read(10 * 1024 * 1024 + 1)
        if len(raw) > 10 * 1024 * 1024:
            raise HTTPException(413, "文件超过10MB")
        lower = (file.filename or "").lower()
        rows: list[dict[str, str]] = []
        if lower.endswith(".csv"):
            for r in csv.DictReader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))):
                rows.append({str(k).strip(): str(v or "").strip() for k, v in r.items() if k})
                if len(rows) > 20000:
                    raise HTTPException(422, "数据行数超过20000")
        elif lower.endswith(".xlsx"):
            with excel_rows(raw) as it:
                header = [str(c or "").strip() for c in next(it, [])]
                for vals in it:
                    rows.append({header[i]: str(vals[i] if i < len(vals) and vals[i] is not None else "").strip() for i in range(len(header)) if header[i]})
                    if len(rows) > 20000:
                        raise HTTPException(422, "数据行数超过20000")
        else:
            raise HTTPException(400, "仅支持 .xlsx 或 .csv 文件")

        upserted = 0
        now = int(time.time())
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            require_admin(actor)
            for r in rows:
                name = r.get("期刊名称") or r.get("期刊") or r.get("name") or ""
                if not name:
                    continue
                issn = r.get("ISSN") or r.get("issn") or ""
                disc = r.get("学科") or r.get("discipline") or "管理科学与工程 / 交叉学科"
                cas = r.get("中科院分区") or r.get("cas_quartile") or ""
                ccf = r.get("CCF分级") or r.get("ccf_rank") or ""
                cat = r.get("目录级别") or r.get("catalogue") or ""
                try:
                    imp = float(r.get("影响因子") or r.get("impact_factor") or "")
                except ValueError:
                    imp = None
                try:
                    pts = float(r.get("重要度分值") or r.get("分值") or r.get("importance_points") or 50)
                except ValueError:
                    pts = 50.0
                db.execute(
                    """INSERT INTO journal_knowledge
                       (name, issn, discipline, cas_quartile, ccf_rank, impact_factor, importance_points, catalogue, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(name) DO UPDATE SET
                         issn=excluded.issn, discipline=excluded.discipline,
                         cas_quartile=excluded.cas_quartile, ccf_rank=excluded.ccf_rank,
                         impact_factor=excluded.impact_factor, importance_points=excluded.importance_points,
                         catalogue=excluded.catalogue, updated_at=excluded.updated_at""",
                    (name, issn, disc, cas, ccf, imp, pts, cat, now),
                )
                upserted += 1
            audit(db, actor["id"], "journal_knowledge.import", "journal_knowledge", details={"upserted": upserted})
            db.commit()
        return {"total": len(rows), "upserted": upserted}

    @app.get("/api/journal-knowledge/citations/papers")
    def list_papers_for_citations(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            is_platform_admin = "platform_admin" in json.loads(actor["roles"])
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
                if not is_platform_admin and not any(
                    current_participant(db, actor["id"], "research_papers", "view", participant)[0]
                    for participant in p.get("participants") or []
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
