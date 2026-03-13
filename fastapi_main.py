"""
fincore/api/main.py
────────────────────
FastAPI application wrapping the FinCore LangGraph system.

Endpoints:
  POST /query              — single-turn query, full response + audit trail
  POST /query/stream       — streaming SSE, node-by-node updates
  POST /resume/{session_id} — resume after human fraud interrupt
  GET  /health             — system status

Run:
  uvicorn api.main:app --reload --port 8000

Try it:
  curl -X POST http://localhost:8000/query \
    -H "Content-Type: application/json" \
    -d '{"customer_id": "CUST0001", "query": "What is my account balance?"}'
"""

from __future__ import annotations
import sys, os, uuid, time, json
from datetime import datetime
from typing import AsyncGenerator

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from fastapi import FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import StreamingResponse, JSONResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from graph.graph import run, stream, resume_after_human

# ── App ──────────────────────────────────────────────────────────
app = FastAPI(
    title="FinCore Intelligent Banking Assistant",
    description="Multi-agent AI system for FinCore Bank customer queries.",
    version="1.0.0",
    docs_url="/docs",
)
app.mount("/static", StaticFiles(directory="static"), name="static")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Session tracking for fraud alerts and audit logs ──────────────
session_store = {
    "fraud_alerts": [],     # List of high-risk sessions requiring review
    "audit_logs": [],       # List of all session audits
}

def track_session(response: dict):
    """Track fraud alerts and audit logs."""
    session_id = response.get("session_id", "UNKNOWN")
    
    # Add to audit logs
    audit_entry = {
        "session_id": session_id,
        "timestamp": response.get("timestamp", datetime.now().isoformat()),
        "customer_id": response.get("customer_id"),
        "query": response.get("query"),
        "agents_ran": response.get("agents_ran", []),
        "risk_level": response.get("risk_level", "low"),
        "latency_ms": response.get("latency_ms", 0),
    }
    session_store["audit_logs"].insert(0, audit_entry)  # Insert at front for recency
    if len(session_store["audit_logs"]) > 50:  # Keep only last 50
        session_store["audit_logs"].pop()
    
    # Add to fraud alerts if high risk
    if response.get("requires_human") or response.get("risk_level") == "high":
        fraud_entry = {
            "session_id": session_id,
            "timestamp": response.get("timestamp", datetime.now().isoformat()),
            "customer_id": response.get("customer_id"),
            "query": response.get("query"),
            "risk_level": response.get("risk_level", "medium"),
            "status": "pending_review",
            "final_response": response.get("final_response", ""),
        }
        session_store["fraud_alerts"].insert(0, fraud_entry)  # Insert at front for recency
        if len(session_store["fraud_alerts"]) > 20:  # Keep only last 20
            session_store["fraud_alerts"].pop()


# ── Request / Response models ────────────────────────────────────

class QueryRequest(BaseModel):
    customer_id: str
    query:       str
    session_id:  str | None = None   # pass to continue a conversation

class ResumeRequest(BaseModel):
    approved:    bool
    reviewer_id: str = "ops_team"

class QueryResponse(BaseModel):
    session_id:         str
    customer_id:        str
    query:              str
    final_response:     str
    citations:          list[str]
    agents_ran:         list[str]
    requires_human:     bool
    risk_level:         str
    mcp_calls:          int
    kg_queries:         int
    execution_log:      list[str]
    latency_ms:         float
    timestamp:          str


# ── Helpers ───────────────────────────────────────────────────────

def _make_state(customer_id: str, query: str,
                session_id: str, history: list = []) -> dict:
    return {
        "query":               query,
        "customer_id":         customer_id,
        "session_id":          session_id,
        "intent":              [],
        "agents_to_run":       [],
        "risk_level":          "low",
        "requires_human":      False,
        "agent_outputs":       {},
        "mcp_calls_log":       [],
        "kg_queries_log":      [],
        "node_execution_log":  [],
        "conversation_history": history,
        "final_response":      "",
        "citations":           [],
    }

def _run_agents(state: dict) -> dict:
    """Execute all routed agents sequentially (parallel via asyncio in prod)."""
    for agent_name in state["agents_to_run"]:
        fn = AGENT_FNS.get(agent_name)
        if fn:
            out = fn(state)
            state["agent_outputs"].update(out.get("agent_outputs", {}))
            for k in ("mcp_calls_log", "kg_queries_log", "node_execution_log"):
                state[k] += out.get(k, [])
            if out.get("requires_human"):
                state["requires_human"] = True
                state["risk_level"]     = "high"
    return state


# ══════════════════════════════════════════════════════════════════
# ENDPOINT 1 — POST /query
# Single-turn query, returns full response + audit trail
# ══════════════════════════════════════════════════════════════════

@app.post("/query", response_model=QueryResponse, tags=["Banking Assistant"])
async def query_endpoint(req: QueryRequest):
    """
    Main entry point for queries using persistent LangGraph.
    """
    t_start = time.perf_counter()
    session_id = req.session_id or str(uuid.uuid4())[:8].upper()

    try:
        # Run the graph (invokes the compiled StateGraph with persistent checkpointer)
        final_state = run(req.customer_id, req.query, session_id)
        
        latency_ms = round((time.perf_counter() - t_start) * 1000, 2)

        response = QueryResponse(
            session_id=         session_id,
            customer_id=        req.customer_id,
            query=              req.query,
            final_response=     final_state.get("final_response", ""),
            citations=          final_state.get("citations", []),
            agents_ran=         list(final_state.get("agent_outputs", {}).keys()),
            requires_human=     final_state.get("requires_human", False),
            risk_level=         final_state.get("risk_level", "low"),
            mcp_calls=          len(final_state.get("mcp_calls_log", [])),
            kg_queries=         len(final_state.get("kg_queries_log", [])),
            execution_log=      final_state.get("node_execution_log", []),
            latency_ms=         latency_ms,
            timestamp=          datetime.now().isoformat(),
        )
        
        # Track session for monitoring
        track_session(response.dict())
        
        return response
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Graph execution failed: {str(e)}")


# ══════════════════════════════════════════════════════════════════
# ENDPOINT 2 — POST /query/stream
# Server-sent events — fires one event per node as it completes
# ══════════════════════════════════════════════════════════════════

@app.post("/query/stream", tags=["Banking Assistant"])
async def query_stream_endpoint(req: QueryRequest):
    """
    Streaming version of /query using native LangGraph streaming.
    """
    session_id = req.session_id or str(uuid.uuid4())[:8].upper()

    async def event_stream() -> AsyncGenerator[str, None]:
        def sse(data: dict) -> str:
            return f"data: {json.dumps(data)}\n\n"

        try:
            # Use the streaming entry point from graph.graph
            for event in stream(req.customer_id, req.query, session_id):
                # LangGraph yielding 'updates' mode events
                # event is a dict where keys are node names
                node_name = list(event.keys())[0]
                node_data = event[node_name]
                
                payload = {
                    "node": node_name,
                    "status": "complete",
                    "session_id": session_id,
                    "requires_human": node_data.get("requires_human", False)
                }

                # Add specific metadata for UI richness
                if node_name == "router":
                    payload["intents"] = node_data.get("intent", [])
                    payload["agents"]  = node_data.get("agents_to_run", [])
                elif node_name == "aggregator":
                    payload["response"]  = node_data.get("final_response", "")
                    payload["citations"] = node_data.get("citations", [])
                
                yield sse(payload)

            yield "data: [DONE]\n\n"
        except Exception as e:
            yield sse({"error": str(e)})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Session-Id": session_id},
    )


# ══════════════════════════════════════════════════════════════════
# ENDPOINT 3 — POST /resume/{session_id}
# Resume after human fraud review
# ══════════════════════════════════════════════════════════════════

@app.post("/resume/{session_id}", tags=["Banking Assistant"])
async def resume_endpoint(session_id: str, req: ResumeRequest):
    """
    Resume a paused session after fraud team review.
    Uses persistent state from SqliteSaver.
    """
    try:
        res = resume_after_human(session_id, req.approved, req.reviewer_id)
        return {
            "session_id":   session_id,
            "resumed_by":   req.reviewer_id,
            "approved":     req.approved,
            "final_response": res.get("final_response", ""),
            "timestamp":    datetime.now().isoformat(),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to resume session: {str(e)}")


# ══════════════════════════════════════════════════════════════════
# ENDPOINT 4 — GET /health
# System status + MCP server connectivity
# ══════════════════════════════════════════════════════════════════

@app.get("/", include_in_schema=False)
async def get_ui():
    return FileResponse("index.html")

@app.get("/api/fraud/alerts", tags=["Monitoring"])
async def get_fraud_alerts():
    """Monitoring sessions needing review."""
    return session_store["fraud_alerts"]

@app.get("/api/audit/logs", tags=["Monitoring"])
async def get_audit_logs():
    """Audit logs for recent sessions."""
    return session_store["audit_logs"]

@app.get("/api/system/graph", tags=["Monitoring"])
async def get_system_graph():
    """Returns the agent graph structure."""
    return {
        "nodes": [
            {"id": "start", "label": "START"},
            {"id": "router", "label": "Router"},
            {"id": "account", "label": "Account Agent"},
            {"id": "loan", "label": "Loan Agent"},
            {"id": "fraud", "label": "Fraud Agent"},
            {"id": "compliance", "label": "Compliance Agent"},
            {"id": "human_review", "label": "Human Review"},
            {"id": "aggregator", "label": "Aggregator"},
            {"id": "end", "label": "END"}
        ],
        "edges": [
            {"from": "start", "to": "router", "label": "entry"},
            {"from": "router", "to": "human_review", "label": "risk=high"},
            {"from": "router", "to": "account", "label": "intent=account"},
            {"from": "router", "to": "loan", "label": "intent=loan"},
            {"from": "router", "to": "fraud", "label": "intent=fraud"},
            {"from": "router", "to": "compliance", "label": "intent=compliance"},
            {"from": "account", "to": "aggregator", "label": "complete"},
            {"from": "loan", "to": "aggregator", "label": "complete"},
            {"from": "fraud", "to": "aggregator", "label": "complete"},
            {"from": "compliance", "to": "aggregator", "label": "complete"},
            {"from": "aggregator", "to": "end", "label": "response"},
            {"from": "human_review", "to": "end", "label": "approved"}
        ]
    }

@app.get("/health", tags=["System"])
async def health():
    """System health check — verifies all MCP servers are reachable."""
    import importlib

    servers = {
        "core_banking_mcp": "mcp_servers.core_banking_mcp",
        "credit_mcp":       "mcp_servers.credit_mcp",
        "fraud_mcp":        "mcp_servers.fraud_mcp",
        "compliance_mcp":   "mcp_servers.compliance_mcp",
    }

    mcp_status = {}
    for name, module_path in servers.items():
        try:
            mod = importlib.import_module(module_path)
            # Quick ping — call a lightweight tool per server
            if "compliance" in name:
                test = mod.call_tool("get_rbi_rules", product_type="all")
            elif "credit" in name:
                test = mod.call_tool("get_credit_profile", customer_id="CUST0001")
            elif "fraud" in name:
                test = mod.call_tool("get_fraud_alerts", customer_id="CUST0001")
            else:
                test = mod.call_tool("get_account_summary", customer_id="CUST0001")
            mcp_status[name] = "ok" if "error" not in test else "degraded"
        except Exception as e:
            mcp_status[name] = f"error: {str(e)[:40]}"

    all_ok = all(v == "ok" for v in mcp_status.values())

    return {
        "status":       "healthy" if all_ok else "degraded",
        "timestamp":    datetime.now().isoformat(),
        "mcp_servers":  mcp_status,
        "version":      "1.0.0",
    }


# ── Root ─────────────────────────────────────────────────────────
@app.get("/", tags=["System"])
async def root():
    return {
        "service": "FinCore Intelligent Banking Assistant",
        "docs":    "/docs",
        "health":  "/health",
        "version": "1.0.0",
    }
