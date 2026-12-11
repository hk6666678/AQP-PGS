"""Lightweight evaluation knowledge base and RAG retrieval engine (SQLite + pure Python)."""
from __future__ import annotations

import io
import re
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any
from zipfile import BadZipFile, ZipFile

from docx import Document
from docx.oxml.exceptions import InvalidXmlError
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from lxml.etree import XMLSyntaxError

from aqp.accounts import require_admin
from aqp.store import audit, connection


def _tokenize(text: str) -> set[str]:
    lowered = text.lower()
    tokens: set[str] = set()
    # English/numeric words (preserve whitespace boundaries)
    for w in re.findall(r"[a-z0-9_]+", lowered):
        if len(w) >= 2:
            tokens.add(w)
    # Chinese character bigrams + trigrams (collapse whitespace inside CJK text)
    cleaned = re.sub(r"\s+", "", lowered)
    zh_runs = re.findall(r"[\u4e00-\u9fff]+", cleaned)
    for run in zh_runs:
        if len(run) == 1:
            tokens.add(run)
        for i in range(len(run) - 1):
            tokens.add(run[i : i + 2])
        for i in range(len(run) - 2):
            tokens.add(run[i : i + 3])
    return tokens


# Chunks are immutable after insert (no update API), so tokens can be reused across
# requests; the content in the key guards against any out-of-band row reuse.
_TOKEN_CACHE: dict[tuple[int, str, str], set[str]] = {}
_TOKEN_CACHE_LIMIT = 20000


def _chunk_tokens(chunk_id: int, content: str, doc_title: str) -> set[str]:
    key = (chunk_id, content, doc_title)
    tokens = _TOKEN_CACHE.get(key)
    if tokens is None:
        tokens = _tokenize(f"{content} {doc_title}")
        if len(_TOKEN_CACHE) >= _TOKEN_CACHE_LIMIT:
            _TOKEN_CACHE.clear()
        _TOKEN_CACHE[key] = tokens
    return tokens


def _chunk_text(text: str, max_len: int = 380) -> list[str]:
    paras = [p.strip() for p in re.split(r"\n{2,}|\r\n\r\n", text) if p.strip()]
    chunks: list[str] = []
    buf = ""
    for p in paras:
        if len(buf) + len(p) + 1 <= max_len:
            buf = f"{buf}\n{p}".strip() if buf else p
        else:
            if buf:
                chunks.append(buf)
            if len(p) <= max_len:
                buf = p
            else:
                for start in range(0, len(p), max_len - 40):
                    part = p[start : start + max_len].strip()
                    if part:
                        chunks.append(part)
                buf = ""
    if buf:
        chunks.append(buf)
    return chunks or ([text.strip()] if text.strip() else [])


def retrieve_rag_context(db: sqlite3.Connection, query: str, top_k: int = 4) -> list[dict[str, Any]]:
    q_tokens = _tokenize(query[:2000])
    if not q_tokens:
        return []
    rows = db.execute(
        """SELECT c.id, c.doc_id, c.chunk_index, c.content, d.title AS doc_title, d.category, d.source,
                  d.version_label, d.effective_from, d.effective_to
           FROM knowledge_chunks c
           JOIN knowledge_documents d ON d.id = c.doc_id"""
    ).fetchall()
    scored: list[dict[str, Any]] = []
    for r in rows:
        c_tokens = _chunk_tokens(int(r["id"]), str(r["content"]), str(r["doc_title"]))
        overlap = len(q_tokens & c_tokens)
        if overlap == 0:
            continue
        score = overlap / (len(q_tokens) ** 0.5 * max(len(c_tokens), 1) ** 0.25)
        scored.append(
            {
                "chunk_id": int(r["id"]),
                "doc_id": int(r["doc_id"]),
                "doc_title": str(r["doc_title"]),
                "category": str(r["category"]),
                "source": str(r["source"]),
                "version_label": str(r["version_label"]),
                "effective_from": str(r["effective_from"]),
                "effective_to": str(r["effective_to"]),
                "chunk_index": int(r["chunk_index"]),
                "score": round(score, 3),
                "content": str(r["content"]),
            }
        )
    scored.sort(key=lambda item: float(item["score"]), reverse=True)
    return scored[: max(1, min(top_k, 10))]


def _extract_upload_text(filename: str, raw: bytes) -> str:
    lower = (filename or "").lower()
    if lower.endswith(".docx"):
        try:
            with ZipFile(io.BytesIO(raw)) as archive:
                entries = archive.infolist()
                if len(entries) > 256 or sum(info.file_size for info in entries) > 20_000_000:
                    raise HTTPException(400, "docx 解压后内容过大")
            doc = Document(io.BytesIO(raw))
        except (BadZipFile, KeyError, ValueError, OSError, RuntimeError, InvalidXmlError, XMLSyntaxError):
            raise HTTPException(400, "无法解析上传的 .docx 文件，请确认文件未损坏")
        return "\n\n".join(p.text.strip() for p in doc.paragraphs if p.text.strip())
    return raw.decode("utf-8-sig", errors="replace")


def register_knowledge_base(
    app: FastAPI,
    path: Path,
    current: Callable[[sqlite3.Connection, Request], tuple[sqlite3.Row, str]],
) -> None:
    @app.get("/api/knowledge/documents")
    def list_documents(request: Request) -> dict[str, Any]:
        with connection(path) as db:
            current(db, request)
            docs = [
                dict(r)
                for r in db.execute(
                    "SELECT id, title, category, source, file_name, chunk_count, version_label, effective_from, effective_to, superseded_by, created_at FROM knowledge_documents ORDER BY id DESC"
                )
            ]
            total_chunks = int(db.execute("SELECT COUNT(*) FROM knowledge_chunks").fetchone()[0])
            return {"items": docs, "total_documents": len(docs), "total_chunks": total_chunks}

    @app.post("/api/knowledge/documents", status_code=201)
    async def create_document(
        request: Request,
        title: str = Form(...),
        category: str = Form("评审标准"),
        source: str = Form("学院 / 研究生院文档"),
        version_label: str = Form("v1.0"),
        effective_from: str = Form("2025-01-01"),
        effective_to: str = Form(""),
        content: str = Form(""),
        file: Annotated[UploadFile | None, File()] = None,
    ) -> dict[str, Any]:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
        file_name = ""
        text = content.strip()
        if file is not None and file.filename:
            file_name = file.filename
            raw = await file.read(2_000_001)
            if len(raw) > 2_000_000:
                raise HTTPException(400, "上传文件过大（上限 2 MB）")
            text = _extract_upload_text(file_name, raw).strip()
        clean_title = title.strip()
        if not clean_title:
            raise HTTPException(400, "知识文档标题不能为空")
        if len(clean_title) > 200:
            raise HTTPException(400, "知识文档标题过长（上限 200 字）")
        if len(category.strip()) > 100 or len(source.strip()) > 100:
            raise HTTPException(400, "分类或来源过长（上限 100 字）")
        if not text:
            if file_name:
                raise HTTPException(400, "上传的知识文档没有可入库的正文")
            raise HTTPException(400, "请粘贴知识文档正文或上传 .txt / .md / .docx 文件")
        if len(text) > 200_000:
            raise HTTPException(400, "知识文档正文过长（上限 20 万字符）")
        chunks = _chunk_text(text)
        if not chunks:
            raise HTTPException(400, "知识文档没有可入库的正文")
        now = int(time.time())
        with connection(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor, _ = current(db, request)
            require_admin(actor)
            candidates = db.execute(
                "SELECT id FROM knowledge_documents WHERE chunk_count=?",
                (len(chunks),),
            )
            for candidate in candidates:
                existing = db.execute(
                    "SELECT content FROM knowledge_chunks WHERE doc_id=? ORDER BY chunk_index",
                    (candidate["id"],),
                )
                if [row["content"] for row in existing] == chunks:
                    raise HTTPException(409, "相同正文的知识文档已入库，重复导入已跳过")
            try:
                cur = db.execute(
                    """INSERT INTO knowledge_documents
                       (title, category, source, file_name, chunk_count, version_label, effective_from, effective_to, created_by, created_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (
                        clean_title,
                        category.strip(),
                        source.strip(),
                        file_name,
                        len(chunks),
                        version_label.strip() or "v1.0",
                        effective_from.strip() or "2025-01-01",
                        effective_to.strip(),
                        actor["id"],
                        now,
                    ),
                )
            except sqlite3.IntegrityError:
                raise HTTPException(409, "同名知识文档已存在，请更换标题或先删除旧文档")
            doc_id = int(cur.lastrowid)
            for idx, ch in enumerate(chunks):
                db.execute(
                    "INSERT INTO knowledge_chunks (doc_id, chunk_index, content, created_at) VALUES (?,?,?,?)",
                    (doc_id, idx, ch, now),
                )
            audit(db, actor["id"], "knowledge.create", str(doc_id), details={"chunks": len(chunks)})
            db.commit()
            return {"id": doc_id, "title": clean_title, "chunk_count": len(chunks)}

    @app.delete("/api/knowledge/documents/{doc_id}", status_code=204)
    def delete_document(doc_id: int, request: Request) -> None:
        with connection(path) as db:
            actor, _ = current(db, request)
            require_admin(actor)
            db.execute("DELETE FROM knowledge_chunks WHERE doc_id=?", (doc_id,))
            db.execute("DELETE FROM knowledge_documents WHERE id=?", (doc_id,))
            audit(db, actor["id"], "knowledge.delete", str(doc_id))
            db.commit()

    @app.get("/api/knowledge/search")
    def search_knowledge(request: Request, q: str = "", top_k: int = 5) -> dict[str, Any]:
        with connection(path) as db:
            current(db, request)
            hits = retrieve_rag_context(db, q, top_k=top_k)
            return {"query": q, "items": hits, "total": len(hits)}
