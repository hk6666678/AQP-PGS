"""Regression guards for hot-path SQL statement counts and RAG tokenization caching.

Baselines (demo archive, 30 students, 405 knowledge chunks), measured with
.scratch/bench_hotpaths.py:
  - _extract_cohort: 1942 statements before -> 309 after (bulk prefetch + memos)
  - 30x stage_portrait loop: 1910 statements before -> 307 after
  - retrieve_rag_context warm pass: 2030 tokenizations before -> 1 per query after
The budgets below keep per-student point reads (a handful of indexed lookups per
record) while failing loudly on any reintroduced per-student full loops.
"""

import aqp.knowledge_base as kb
from aqp.knowledge_base import retrieve_rag_context
from aqp.stage_scoring import stage_portrait
from aqp.store import connection
from aqp.triclass_model import _extract_cohort
from pytest import MonkeyPatch
from test_boundary_conditions import demo_db  # noqa: F401

FIXED_BUDGET = 40
PER_STUDENT_BUDGET = 12


def _statement_budget(student_count: int) -> int:
    return FIXED_BUDGET + PER_STUDENT_BUDGET * student_count


def test_cohort_extraction_avoids_n_plus_one(demo_db):  # noqa: F811
    database, admin, student_ids = demo_db
    statements: list[str] = []
    with connection(database) as db:
        db.set_trace_callback(statements.append)
        cohort = _extract_cohort(db, admin)
        db.set_trace_callback(None)
    assert len(cohort) >= 6
    assert len(statements) <= _statement_budget(len(student_ids)), len(statements)


def test_peer_portrait_loop_avoids_n_plus_one(demo_db):  # noqa: F811
    database, admin, student_ids = demo_db
    statements: list[str] = []
    portraits = []
    with connection(database) as db:
        db.set_trace_callback(statements.append)
        for sid in student_ids:
            try:
                portrait = stage_portrait(db, admin, sid)
            except PermissionError:
                continue
            if portrait:
                portraits.append(portrait)
        db.set_trace_callback(None)
    assert len(portraits) == len(student_ids)
    assert len(statements) <= _statement_budget(len(student_ids)), len(statements)


def test_rag_retrieval_tokenizes_each_chunk_once(demo_db, monkeypatch: MonkeyPatch):  # noqa: F811
    database, _, _ = demo_db
    counter = {"calls": 0}
    original = kb._tokenize

    def counting(text: str) -> set[str]:
        counter["calls"] += 1
        return original(text)

    monkeypatch.setattr(kb, "_tokenize", counting)
    kb._TOKEN_CACHE.clear()
    queries = ["博士论文盲审创新性与答辩结论标准", "拔尖人才评价 权重", "预警阈值 培养节点 判定"]
    with connection(database) as db:
        chunk_count = int(db.execute("SELECT COUNT(*) FROM knowledge_chunks").fetchone()[0])
        assert chunk_count >= 1
        for query in queries:
            assert isinstance(retrieve_rag_context(db, query, top_k=5), list)
        cold_calls = counter["calls"]
        counter["calls"] = 0
        for query in queries:
            retrieve_rag_context(db, query, top_k=5)
        warm_calls = counter["calls"]
    assert cold_calls == chunk_count + len(queries)
    assert warm_calls == len(queries)


def test_sync_of_bound_accounts_uses_two_indexed_scans(demo_db):
    from aqp.account_sync import sync_person_accounts

    database, _, _ = demo_db
    with connection(database) as db:
        sync_person_accounts(db)
        sql = []
        db.set_trace_callback(sql.append)
        result = sync_person_accounts(db)
        assert result == {"students_created": 0, "mentors_created": 0, "conflicts": []}
        assert len(sql) <= 2
