from sqlalchemy import JSON, BigInteger, Column, Float, ForeignKey, Integer, MetaData, String, Table

metadata = MetaData()
cases = Table(
    "cases",
    metadata,
    Column("case_id", String(64), primary_key=True),
    Column("status", String(16), nullable=False),
    Column("task", JSON, nullable=False),
    Column("result", JSON),
    Column("partial", JSON),
    Column("run_token", String(256)),
    Column("revision", Integer, nullable=False),
    Column("seq", Integer, nullable=False),
    Column("lease_owner", String(64)),
    Column("lease_expires_at", Float, index=True),
    Column("created_at", Float, nullable=False),
    Column("updated_at", Float, nullable=False),
)
events = Table(
    "case_events",
    metadata,
    Column("case_id", String(64), ForeignKey("cases.case_id"), primary_key=True),
    Column("seq", Integer, primary_key=True),
    Column("revision", Integer, nullable=False),
    Column("type", String(32), nullable=False),
    Column("ts_ms", BigInteger, nullable=False),
    Column("data", JSON, nullable=False),
)
