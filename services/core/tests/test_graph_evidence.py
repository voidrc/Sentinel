from sentinel.graph.query import assemble_graph


def test_assemble_graph_dedup():
    edges = [
        ("target", "a", "handle", "b", "mentions"),
        ("target", "a", "handle", "b", "mentions"),  # dup
        ("target", "a", "invite", "inv1", "invite"),
        ("target", "c", "handle", "a", "mentions"),
    ]
    g = assemble_graph(edges)
    assert len(g["edges"]) == 3
    ids = {n["id"] for n in g["nodes"]}
    assert ids == {"target:a", "handle:b", "invite:inv1", "target:c", "handle:a"}


class _Result:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows

    def scalars(self):
        return iter(self.rows)

    def scalar_one_or_none(self):
        return self.rows[0] if self.rows else None


class _GraphSession:
    """Evaluates the handful of statements graph_neighborhood issues."""

    def __init__(self, links, targets=()):
        self.links = links
        self.targets = list(targets)
        self.bfs_queries = []

    async def execute(self, stmt):
        sql = str(stmt)
        params = stmt.compile().params
        if "FROM targets" in sql:
            if "targets.handle =" in sql:
                handle = params["handle_1"]
                return _Result([t.id for t in self.targets if t.handle == handle])
            return _Result(self.targets)
        if "DISTINCT" in sql:
            refs = set(params["src_ref_1"]) | set(params["dst_ref_1"])
            return _Result(
                [
                    (lk.src_type, lk.src_ref, lk.dst_type, lk.dst_ref)
                    for lk in self.links
                    if lk.src_ref in refs or lk.dst_ref in refs
                ]
            )
        node = (params["src_type_1"], params["src_ref_1"])
        self.bfs_queries.append(node)
        return _Result(
            [
                lk
                for lk in self.links
                if (lk.src_type, lk.src_ref) == node or (lk.dst_type, lk.dst_ref) == node
            ]
        )


async def test_graph_seeds_from_case_sensitive_wallet():
    from sentinel.graph.query import graph_neighborhood
    from sentinel.storage.database import Link, LinkKind

    wallet = "TQn9Y2khEsLJW1ChVWFMSMeRDow5KcbLSE"
    session = _GraphSession(
        [
            Link(
                src_type="target",
                src_ref="shop_bot",
                dst_type="wallet",
                dst_ref=wallet,
                kind=LinkKind.WALLET_SHARED,
            ),
        ]
    )
    g = await graph_neighborhood(session, wallet, depth=1)
    ids = {n["id"] for n in g["nodes"]}
    assert ids == {"target:shop_bot", f"wallet:{wallet}"}
    assert ("wallet", wallet) in session.bfs_queries
    assert ("target", wallet) not in session.bfs_queries


async def test_graph_returns_lone_target_node():
    import uuid

    from sentinel.graph.query import graph_neighborhood
    from sentinel.storage.database import Band, Target, TargetStatus

    target = Target(
        id=uuid.uuid4(),
        handle="lone_bot",
        score=0.5,
        band=Band.MEDIUM,
        status=TargetStatus.SUSPECTED,
    )
    g = await graph_neighborhood(_GraphSession([], [target]), "@Lone_Bot")
    assert g["edges"] == []
    assert g["nodes"] == [
        {
            "id": "target:lone_bot",
            "type": "target",
            "ref": "lone_bot",
            "score": 0.5,
            "band": "medium",
            "status": "suspected",
        }
    ]


async def test_graph_depth_is_clamped():
    from sentinel.graph.query import MAX_GRAPH_DEPTH, graph_neighborhood
    from sentinel.storage.database import Link, LinkKind

    chain = [
        Link(
            src_type="handle",
            src_ref=f"n{i}",
            dst_type="handle",
            dst_ref=f"n{i + 1}",
            kind=LinkKind.MENTIONS,
        )
        for i in range(20)
    ]
    g = await graph_neighborhood(_GraphSession(chain), "n0", depth=999)
    assert len(g["edges"]) == MAX_GRAPH_DEPTH


async def test_graph_connection_filter_keeps_only_requested_kind():
    from sentinel.graph.query import graph_neighborhood
    from sentinel.storage.database import Link, LinkKind

    links = [
        Link(
            src_type="target",
            src_ref="a",
            dst_type="wallet",
            dst_ref="w1",
            kind=LinkKind.WALLET_SHARED,
        ),
        Link(
            src_type="target",
            src_ref="a",
            dst_type="url",
            dst_ref="https://x.example",
            kind=LinkKind.BIO_LINK,
        ),
        Link(
            src_type="target",
            src_ref="b",
            dst_type="url",
            dst_ref="https://x.example",
            kind=LinkKind.BIO_LINK,
        ),
    ]
    g = await graph_neighborhood(_GraphSession(links), "a", depth=2, connection="bio_urls")
    kinds = {e["kind"] for e in g["edges"]}
    assert kinds == {"bio_link"}
    ids = {n["id"] for n in g["nodes"]}
    assert "wallet:w1" not in ids and "url:https://x.example" in ids
