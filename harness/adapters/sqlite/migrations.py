SCHEMA = """
CREATE TABLE IF NOT EXISTS workspaces(task_id TEXT PRIMARY KEY, path TEXT NOT NULL, label TEXT NOT NULL, created_at TEXT NOT NULL, last_opened_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS conversations(id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES workspaces, title TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS agent_sessions(id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations, agentarts_session_id TEXT NOT NULL, started_at TEXT NOT NULL, last_active_at TEXT NOT NULL, ended_reason TEXT);
CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations, agent_session_id TEXT REFERENCES agent_sessions, user_id TEXT NOT NULL, status TEXT NOT NULL, request_id TEXT, started_at TEXT NOT NULL, ended_at TEXT, interrupted_reason TEXT);
CREATE TABLE IF NOT EXISTS messages(id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations, run_id TEXT NOT NULL REFERENCES runs, role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS run_cases(run_id TEXT NOT NULL REFERENCES runs, case_id TEXT NOT NULL, detected_by TEXT NOT NULL, fetch_status TEXT NOT NULL, fetched_at TEXT, PRIMARY KEY(run_id,case_id));
CREATE TABLE IF NOT EXISTS case_steps(case_id TEXT NOT NULL, step INTEGER NOT NULL, json TEXT NOT NULL, PRIMARY KEY(case_id,step));
CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL, task_id TEXT NOT NULL, conversation_id TEXT NOT NULL, run_id TEXT NOT NULL, type TEXT NOT NULL, json TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS events_conversation ON events(conversation_id,seq);
CREATE TABLE IF NOT EXISTS graph_snapshots(run_id TEXT PRIMARY KEY, json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS graph_nodes(task_id TEXT NOT NULL, id TEXT NOT NULL, json TEXT NOT NULL, PRIMARY KEY(task_id,id));
CREATE TABLE IF NOT EXISTS graph_edges(task_id TEXT NOT NULL, source TEXT NOT NULL, target TEXT NOT NULL, kind TEXT NOT NULL, PRIMARY KEY(task_id,source,target,kind));
CREATE TABLE IF NOT EXISTS claim_equivalence(task_id TEXT NOT NULL, first TEXT NOT NULL, second TEXT NOT NULL, PRIMARY KEY(task_id,first,second));
"""
