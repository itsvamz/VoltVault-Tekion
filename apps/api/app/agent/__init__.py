"""Appraisal agent (TECH_PLAN "Appraisal agent", Turn 5).

A LangGraph state graph turns Model H, Model L and Model P into one draft offer, writes
an explanation, then pauses until a manager accepts, edits or rejects it. Only after an
accept does it write the decision and the Tekion outbox entry.

- graph.py: the nodes, branches and the start / decide / read entry points.
- tools.py: LangChain tools that wrap the existing Python model functions directly.
- explain.py: the template explanation, the optional LLM draft and the number-match check.
- trace.py: the dealer-scoped agent_runs and agent_steps tables.
- checkpoint.py: the LangGraph checkpointer on the app database (SQLite or PostgreSQL).

The agent computes no numbers. Every number comes from a tool, and the LLM drafts text only.
"""

VERSION = "appraisal-agent-v1"
