"""The agentic mode: free travel requests, planned by a LangChain orchestrator (#188).

    POST /api/v1/agent-conversations/                        a new conversation
    GET  /api/v1/agent-conversations/{id}/                   its brief, messages and running turn
    POST /api/v1/agent-conversations/{id}/messages/          starts one turn (202)
    GET  /api/v1/agent-conversations/{id}/turns/{turn_id}/   the turn: progress, then the reply

A turn runs in the background (agentic/turns.py); the client asks for it until
it is done.

One turn (agentic/orchestrator.py):

1. The model reads the message into the brief (agentic/brief.py). If required
   data is missing, the reply asks for all of it at once; the next message in
   the same conversation continues from the stored brief.
2. With a complete brief the orchestrator (LangChain `create_agent`) picks the
   tools the request needs: two small specialist agents for flights and places
   (agentic/specialists.py) and the tools geocoding, public transport, taxi
   estimate and route calculation (agentic/toolkit.py). All of them run through
   the MCP server (mcp-server/), which answers from the Journey Planner's
   components and route calculator.
3. The proposal is put together by code from verified tool results only
   (agentic/registry.py, agentic/proposal.py): prices, times and availability
   come from a source, estimates and demo data are marked, missing parts and
   unreachable services are named, the budget is checked by the route
   calculator. It is a proposal: nothing is booked, reserved or paid.

Limits per turn (agentic/limits.py): an overall time budget, a timeout per tool
call and a limit on model and tool calls. No database transaction or row lock is
held while the model or a tool is called: a lease on the conversation keeps two
turns apart (agentic/lease.py).

The guided chat (planning/, agent/) is a separate path with its own data; a
failure here does not touch it.
"""
