"""Graph neighborhood queries over the links table."""

from __future__ import annotations

from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from sentinel.storage.database import Link, LinkKind, Target

MAX_GRAPH_DEPTH = 4


def assemble_graph(
    edges: list[tuple[str, str, str, str, str]],
) -> dict[str, Any]:
    """Pure assembly: edge tuples -> nodes/edges for UI rendering.

    Edge tuple: (src_type, src_ref, dst_type, dst_ref, kind).
    """
    nodes: dict[tuple[str, str], dict[str, Any]] = {}
    out_edges: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str, str]] = set()

    for src_type, src_ref, dst_type, dst_ref, kind in edges:
        for ntype, nref in ((src_type, src_ref), (dst_type, dst_ref)):
            nodes.setdefault((ntype, nref), {"id": f"{ntype}:{nref}", "type": ntype, "ref": nref})
        key = (src_type, src_ref, dst_type, dst_ref, kind)
        if key in seen:
            continue
        seen.add(key)
        out_edges.append(
            {
                "source": f"{src_type}:{src_ref}",
                "target": f"{dst_type}:{dst_ref}",
                "kind": kind,
            }
        )
    return {"nodes": list(nodes.values()), "edges": out_edges}


async def graph_neighborhood(
    session: AsyncSession,
    seed_ref: str,
    depth: int = 2,
    limit: int = 500,
    connection: Literal["all", "wallets", "bio_urls"] = "all",
) -> dict[str, Any]:
    """BFS over links from a seed node (target handle or artifact value)."""
    depth = max(1, min(depth, MAX_GRAPH_DEPTH))
    kind = {"wallets": LinkKind.WALLET_SHARED, "bio_urls": LinkKind.BIO_LINK}.get(connection)

    def _links_for(src_ref_in: Any) -> Any:
        q = select(
            Link.src_type,
            Link.src_ref,
            Link.dst_type,
            Link.dst_ref,
        ).where(Link.src_ref.in_(src_ref_in) | Link.dst_ref.in_(src_ref_in))
        if kind:
            q = q.where(Link.kind == kind)
        return q

    raw_ref = seed_ref.strip().lstrip("@")
    handle_ref = raw_ref.lower()
    frontier = {("target", handle_ref)}
    # Artifacts (wallets, invites) are case-sensitive; handles are stored
    # lowercase. Seed from every node whose ref matches either form.
    refs = {raw_ref, handle_ref}
    typed = await session.execute(_links_for(refs).distinct())
    for src_type, src_ref, dst_type, dst_ref in typed.all():
        if src_ref in refs:
            frontier.add((src_type, src_ref))
        if dst_ref in refs:
            frontier.add((dst_type, dst_ref))
    visited: set[tuple[str, str]] = set()
    all_edges: list[tuple[str, str, str, str, str]] = []

    for _ in range(depth):
        if not frontier or len(all_edges) >= limit:
            break
        next_frontier: set[tuple[str, str]] = set()
        for ntype, nref in frontier:
            if (ntype, nref) in visited:
                continue
            visited.add((ntype, nref))
            node_q = select(Link).where(
                (Link.src_type == ntype) & (Link.src_ref == nref)
                | (Link.dst_type == ntype) & (Link.dst_ref == nref)
            )
            if kind:
                node_q = node_q.where(Link.kind == kind)
            links_result = await session.execute(node_q.limit(limit - len(all_edges)))
            for link in links_result.scalars():
                if kind and link.kind != kind:
                    continue
                all_edges.append(
                    (link.src_type, link.src_ref, link.dst_type, link.dst_ref, str(link.kind))
                )
                next_frontier.add((link.src_type, link.src_ref))
                next_frontier.add((link.dst_type, link.dst_ref))
        frontier = next_frontier - visited

    graph = assemble_graph(all_edges)
    if not graph["nodes"]:
        # No edges at all — still show the seed if it's a known target.
        exists = await session.execute(select(Target.id).where(Target.handle == handle_ref))
        if exists.scalar_one_or_none() is not None:
            graph["nodes"].append(
                {"id": f"target:{handle_ref}", "type": "target", "ref": handle_ref}
            )

    # enrich target nodes with score/band
    handles = [n["ref"] for n in graph["nodes"] if n["type"] == "target"]
    if handles:
        targets_result = await session.execute(select(Target).where(Target.handle.in_(handles)))
        meta = {
            t.handle: {
                "score": float(t.score or 0),
                "band": str(t.band or ""),
                "status": str(t.status or ""),
            }
            for t in targets_result.scalars()
        }
        for node in graph["nodes"]:
            if node["type"] == "target" and node["ref"] in meta:
                node.update(meta[node["ref"]])

    return graph


async def shared_wallets(session: AsyncSession) -> list[dict[str, Any]]:
    """Wallets referenced by more than one target."""
    result = await session.execute(select(Link).where(Link.kind == "wallet_shared"))
    by_wallet: dict[str, set[str]] = {}
    for link in result.scalars():
        by_wallet.setdefault(link.dst_ref, set()).add(link.src_ref)
    return [{"wallet": w, "targets": sorted(t)} for w, t in by_wallet.items() if len(t) > 1]
