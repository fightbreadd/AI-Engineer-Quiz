"""Search and discovery.

Three complementary modes over one catalog:

  * keyword  - FTS5 full-text across title, description, tags, metadata
  * filter   - faceted structured filters (media type, tag, status, dates)
  * semantic - embedding cosine ranking ("natural language" / more-like-this)

Facet counts are returned alongside results so the UI can render a live,
drill-down sidebar.
"""
from __future__ import annotations

from typing import Optional

from . import ai
from .db import get_conn

SORTS = {
    "newest": "a.created_at DESC, a.id DESC",
    "oldest": "a.created_at ASC, a.id ASC",
    "name": "a.title ASC, a.id ASC",
    "largest": "a.size DESC, a.id DESC",
}


def _fts_query(q: str) -> str:
    """Turn user text into a safe FTS5 prefix query."""
    terms = [t for t in "".join(c if c.isalnum() or c.isspace() else " " for c in q).split() if t]
    return " ".join(f'"{t}"*' for t in terms)


def _tag_names(tags: Optional[list[str]]) -> list[str]:
    return list(dict.fromkeys(tag.strip().lower() for tag in tags or [] if tag.strip()))


def _query_parts(filters: dict) -> tuple[str, str, list, str]:
    where = ["a.status = ?"]
    params: list = [filters["status"]]
    join = ""

    fts_query = _fts_query(filters["q"])
    if fts_query:
        join += " JOIN asset_fts ON asset_fts.rowid = a.id"
        where.append("asset_fts MATCH ?")
        params.append(fts_query)
    if filters["media_type"]:
        where.append("a.media_type = ?")
        params.append(filters["media_type"])
    if filters["collection_id"] is not None:
        join += " JOIN collection_assets ca ON ca.asset_id = a.id"
        where.append("ca.collection_id = ?")
        params.append(filters["collection_id"])

    include_tags = _tag_names([*filters["include_tags"], *([filters["tag"]] if filters["tag"] else [])])
    exclude_tags = _tag_names(filters["exclude_tags"])
    for name in include_tags:
        where.append(
            "EXISTS (SELECT 1 FROM asset_tags at_in JOIN tags t_in ON t_in.id = at_in.tag_id "
            "WHERE at_in.asset_id = a.id AND t_in.name = ?)"
        )
        params.append(name)
    if exclude_tags:
        placeholders = ",".join("?" for _ in exclude_tags)
        where.append(
            "NOT EXISTS (SELECT 1 FROM asset_tags at_out JOIN tags t_out ON t_out.id = at_out.tag_id "
            f"WHERE at_out.asset_id = a.id AND t_out.name IN ({placeholders}))"
        )
        params.extend(exclude_tags)

    order = SORTS.get(filters["sort"], SORTS["newest"])
    return join, " AND ".join(where), params, order


def _asset_rows(filters: dict, *, limit: Optional[int] = None, offset: int = 0,
                export: bool = False):
    join, where_sql, params, order = _query_parts(filters)
    export_columns = ""
    if export:
        export_columns = """, (SELECT GROUP_CONCAT(name, '|') FROM (
            SELECT t_export.name AS name FROM tags t_export
            JOIN asset_tags at_export ON at_export.tag_id = t_export.id
            WHERE at_export.asset_id = a.id ORDER BY t_export.name
        )) AS export_tags"""
    pagination = ""
    if limit is not None:
        pagination = " LIMIT ? OFFSET ?"
        params = [*params, limit, offset]
    return get_conn().execute(
        f"""SELECT a.*{export_columns} FROM assets a{join} WHERE {where_sql}
            ORDER BY {order}{pagination}""",
        params,
    ).fetchall()


def _filters(q="", media_type=None, tag=None, collection_id=None, status="active", sort="newest",
             include_tags=None, exclude_tags=None) -> dict:
    return {
        "q": q, "media_type": media_type, "tag": tag, "collection_id": collection_id,
        "status": status, "sort": sort, "include_tags": include_tags or [],
        "exclude_tags": exclude_tags or [],
    }


def search(
    *,
    q: str = "",
    media_type: Optional[str] = None,
    tag: Optional[str] = None,
    collection_id: Optional[int] = None,
    status: str = "active",
    sort: str = "newest",
    mode: str = "keyword",
    include_tags: Optional[list[str]] = None,
    exclude_tags: Optional[list[str]] = None,
    limit: int = 60,
    offset: int = 0,
) -> dict:
    conn = get_conn()

    # Semantic mode ranks the candidate pool by embedding similarity.
    if mode == "semantic" and q.strip():
        return _semantic_search(q, media_type, status, limit, offset)

    filters = _filters(q, media_type, tag, collection_id, status, sort, include_tags, exclude_tags)
    join, where_sql, params, _ = _query_parts(filters)
    total = conn.execute(
        f"SELECT COUNT(*) AS c FROM assets a{join} WHERE {where_sql}", params
    ).fetchone()["c"]
    rows = _asset_rows(filters, limit=limit, offset=offset)

    return {
        "total": total,
        "items": [_card(dict(r)) for r in rows],
        "facets": _facets(status),
        "mode": mode,
        "page": offset // limit + 1,
        "page_size": limit,
    }


def export_assets(**kwargs) -> list[dict]:
    filters = _filters(**kwargs)
    filters["status"] = "active"
    fields = ("uuid", "title", "description", "filename", "media_type", "created_at")
    return [
        {**{field: row[field] for field in fields}, "tags": row["export_tags"] or ""}
        for row in _asset_rows(filters, export=True)
    ]


def _semantic_search(q, media_type, status, limit, offset) -> dict:
    conn = get_conn()
    qvec = ai.embed(q)
    where = ["status = ?", "embedding IS NOT NULL"]
    params: list = [status]
    if media_type:
        where.append("media_type = ?")
        params.append(media_type)
    rows = conn.execute(
        f"SELECT * FROM assets WHERE {' AND '.join(where)}", params
    ).fetchall()
    scored = []
    for r in rows:
        score = ai.cosine(qvec, ai.unpack_embedding(r["embedding"]))
        scored.append((score, r))
    scored.sort(key=lambda x: x[0], reverse=True)
    page = scored[offset:offset + limit]
    items = []
    for score, r in page:
        card = _card(dict(r))
        card["score"] = round(score, 4)
        items.append(card)
    return {"total": len(scored), "items": items, "facets": _facets(status), "mode": "semantic"}


def more_like(asset_id: int, limit: int = 12) -> list[dict]:
    conn = get_conn()
    base = conn.execute("SELECT embedding FROM assets WHERE id = ?", (asset_id,)).fetchone()
    if not base or not base["embedding"]:
        return []
    bvec = ai.unpack_embedding(base["embedding"])
    rows = conn.execute(
        "SELECT * FROM assets WHERE id != ? AND status = 'active' AND embedding IS NOT NULL",
        (asset_id,),
    ).fetchall()
    scored = [(ai.cosine(bvec, ai.unpack_embedding(r["embedding"])), r) for r in rows]
    scored.sort(key=lambda x: x[0], reverse=True)
    out = []
    for score, r in scored[:limit]:
        card = _card(dict(r))
        card["score"] = round(score, 4)
        out.append(card)
    return out


def _facets(status: str) -> dict:
    conn = get_conn()
    media = conn.execute(
        "SELECT media_type, COUNT(*) c FROM assets WHERE status = ? GROUP BY media_type ORDER BY c DESC",
        (status,),
    ).fetchall()
    tags = conn.execute(
        """SELECT t.name, COUNT(*) c FROM tags t
           JOIN asset_tags at ON at.tag_id = t.id
           JOIN assets a ON a.id = at.asset_id AND a.status = ?
           GROUP BY t.name ORDER BY c DESC LIMIT 25""",
        (status,),
    ).fetchall()
    return {
        "media_types": [{"value": r["media_type"], "count": r["c"]} for r in media],
        "tags": [{"value": r["name"], "count": r["c"]} for r in tags],
    }


def _card(a: dict) -> dict:
    """Compact asset representation for grid/list views."""
    return {
        "id": a["id"],
        "uuid": a["uuid"],
        "title": a["title"],
        "filename": a["filename"],
        "media_type": a["media_type"],
        "mime_type": a["mime_type"],
        "ext": a["ext"],
        "size": a["size"],
        "width": a["width"],
        "height": a["height"],
        "alt_text": a["alt_text"],
        "status": a["status"],
        "created_at": a["created_at"],
    }
