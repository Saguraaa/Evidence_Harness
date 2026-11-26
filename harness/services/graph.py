import re
from hashlib import sha256
from urllib.parse import urlsplit

from contracts import CaseSnapshot, ErrorCode, EventType, Graph, GraphEdge, GraphNode, Span
from harness.ports import DomainError, Repo, Row, Statement

from .common import event
from .span_builder import millis


def normalized(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.casefold())


def grams(text: str) -> set[str]:
    s = normalized(text)
    return {s[i : i + 3] for i in range(len(s) - 2)}


def similar(a: str, b: str) -> bool:
    x, y = grams(a), grams(b)
    return bool(x | y) and len(x & y) / len(x | y) >= 0.6


def build(run_id: str, snapshot: CaseSnapshot, steps: list[Span], answer: str) -> Graph:
    nodes: dict[str, GraphNode] = {}
    edges: list[GraphEdge] = []
    answer_id = "answer:" + run_id
    nodes[answer_id] = GraphNode(id=answer_id, label="本轮回答", kind="Answer", data={"text": answer})
    claims = {}
    for claim in snapshot.claims:
        cid = "claim:" + sha256(normalized(claim["text"]).encode()).hexdigest()[:24]
        claims[claim["claim_id"]] = cid
        nodes[cid] = GraphNode(id=cid, label=claim["text"], kind="Claim", data=claim)
    excerpts = {}
    for item in snapshot.evidence:
        eid = item["evidence_id"]
        excerpt = f"excerpt:{snapshot.case_id}:{eid}"
        excerpts[eid] = excerpt
        data = dict(item)
        url = str(data.get("url") or "")
        data["url"] = url if urlsplit(url).scheme in ("http", "https") else None
        nodes[excerpt] = GraphNode(
            id=excerpt, label=str(item.get("title") or eid), kind="Excerpt", data=data
        )
        if sid := item.get("source_id"):
            source = "source:" + sid
            nodes[source] = GraphNode(
                id=source,
                label=str(item.get("title") or sid),
                kind="Source",
                data={"source_id": sid, "url": data["url"]},
            )
            edges.append(GraphEdge(source=excerpt, target=source, kind="excerpt_of"))
        stance = {"support": "supports", "counter": "refutes", "conditional": "conditional"}.get(
            str(item.get("stance"))
        )
        if stance and (claim_id := claims.get(str(item.get("claim_id")))):
            edges.append(GraphEdge(source=excerpt, target=claim_id, kind=stance))
        cutoff = next(
            (millis(t.timestamp) for t in snapshot.trace if t.action == "FINAL_SYNTHESIS"), float("inf")
        )
        verification = [
            s
            for s in steps
            if s.data.get("action") == "VERIFY_EVIDENCE"
            and s.ended_at is not None
            and s.ended_at <= cutoff
            and s.status == "ok"
        ]
        if verification and item.get("verification_status") == "verified":
            span = verification[-1]
            nodes[span.id] = GraphNode(
                id=span.id,
                label="证据核验",
                kind="Step",
                data={"span_id": span.id, "run_id": run_id, "relation": "inferred"},
            )
            data.update(span_id=span.id, run_id=run_id)
            nodes[excerpt].data = data
            edges.append(GraphEdge(source=excerpt, target=span.id, kind="verified_by"))
    for eid in snapshot.evidence_ids_used:
        if eid in excerpts:
            edges.append(GraphEdge(source=answer_id, target=excerpts[eid], kind="cites"))
    for conflict in snapshot.conflicts:
        if conflict.get("classification") != "condition_mismatch":
            continue
        allowed = set(conflict.get("evidence_ids", []))
        matching = [
            item
            for item in snapshot.evidence
            if item.get("claim_id") == conflict.get("claim_id")
            and (not allowed or item["evidence_id"] in allowed)
        ]
        for left in matching:
            if left.get("stance") != "support":
                continue
            for right in matching:
                if right.get("stance") == "counter":
                    edges.append(
                        GraphEdge(
                            source=excerpts[left["evidence_id"]],
                            target=excerpts[right["evidence_id"]],
                            kind="condition_mismatch",
                        )
                    )
    return merge([Graph(nodes=list(nodes.values()), edges=edges)])


def merge(graphs: list[Graph], equivalences: list[Row] | None = None) -> Graph:
    nodes = {node.id: node for graph in graphs for node in graph.nodes}
    edges = {(e.source, e.target, e.kind): e for graph in graphs for e in graph.edges}
    claims = [n for n in nodes.values() if n.kind == "Claim"]
    for i, a in enumerate(claims):
        for b in claims[i + 1 :]:
            if similar(a.label, b.label):
                left, right = sorted((a.id, b.id))
                edges[left, right, "similar"] = GraphEdge(source=left, target=right, kind="similar")
    aliases: dict[str, str] = {}

    def root(value: str) -> str:
        while value in aliases:
            value = aliases[value]
        return value

    for eq in equivalences or []:
        first, second = sorted((root(eq["first"]), root(eq["second"])))
        if first != second and first in nodes and second in nodes:
            aliases[second] = first
    remapped = {(root(a), root(b), k) for a, b, k in edges if root(a) != root(b)}
    return Graph(
        nodes=[n for n in nodes.values() if root(n.id) == n.id],
        edges=[GraphEdge(source=a, target=b, kind=k) for a, b, k in sorted(remapped)],
    )


def persist(run: Row, graph: Graph) -> list[Statement]:
    task = run["task_id"]
    rows: list[Statement] = [
        ("INSERT OR IGNORE INTO graph_snapshots VALUES (?,?)", (run["run_id"], graph.model_dump_json()))
    ]
    rows.extend(
        ("INSERT OR IGNORE INTO graph_nodes VALUES (?,?,?)", (task, n.id, n.model_dump_json()))
        for n in graph.nodes
    )
    rows.extend(
        ("INSERT OR IGNORE INTO graph_edges VALUES (?,?,?,?)", (task, e.source, e.target, e.kind))
        for e in graph.edges
    )
    return rows


class Graphs:
    def __init__(self, repo: Repo) -> None:
        self.repo = repo

    async def snapshot(self, run_id: str) -> Graph:
        rows = await self.repo.query("SELECT json FROM graph_snapshots WHERE run_id=?", (run_id,))
        return Graph.model_validate_json(rows[0]["json"]) if rows else Graph()

    async def workspace(self, task_id: str) -> Graph:
        nodes = await self.repo.query("SELECT json FROM graph_nodes WHERE task_id=?", (task_id,))
        edges = await self.repo.query(
            "SELECT source,target,kind FROM graph_edges WHERE task_id=?", (task_id,)
        )
        eq = await self.repo.query(
            "SELECT first,second FROM claim_equivalence WHERE task_id=?", (task_id,)
        )
        return merge(
            [
                Graph(
                    nodes=[GraphNode.model_validate_json(x["json"]) for x in nodes],
                    edges=[GraphEdge.model_validate(x) for x in edges],
                )
            ],
            eq,
        )

    async def confirm(self, task_id: str, first: str, second: str) -> Graph:
        first, second = sorted((first, second))
        g = await self.workspace(task_id)
        if not any({e.source, e.target} == {first, second} and e.kind == "similar" for e in g.edges):
            raise DomainError(ErrorCode.BAD_REQUEST, "请选择一对待确认的相似论断")
        rs = await self.repo.query(
            "SELECT r.run_id,r.conversation_id,c.task_id FROM runs r JOIN conversations c ON c.id=r.conversation_id WHERE c.task_id=? ORDER BY r.rowid DESC LIMIT 1",
            (task_id,),
        )
        await self.repo.emit(
            event(rs[0], EventType.EQUIVALENCE, {"first": first, "second": second}),
            ("INSERT OR IGNORE INTO claim_equivalence VALUES (?,?,?)", (task_id, first, second)),
        )
        return await self.workspace(task_id)
