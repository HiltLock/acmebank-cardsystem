# AcmeBank Card — MCP Server

Exposes the AcmeBank Card tools over the Model Context Protocol so MCP-compatible
clients (Claude Desktop, Cursor, custom apps) can call them with role-based
authorization.

---

## Quick start

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |   macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python onetime_generate_test_data.py
uvicorn app:app --host 127.0.0.1 --port 8000
```

Set model/provider in `.env` (see the main `README.md` "Choose a model" section).

## Endpoints

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/mcp/health` | none | Health check |
| GET | `/mcp/tools` | JWT | Tools allowed for the caller's role |
| POST | `/mcp/invoke` | JWT | Execute a tool (permission-checked) |
| GET | `/mcp/roles` | ADMIN | List role → tool permissions |
| GET | `/mcp/sse` | JWT | SSE stream (MCP protocol) |
| POST | `/mcp/sse/message` | JWT | SSE message endpoint |

Interactive API docs: `/docs` (Swagger) and `/redoc`.

## Test credentials

| Username | Password | Role |
| --- | --- | --- |
| admin | Admin@123 | ADMIN |
| supervisor1 | Supervisor@123 | SUPERVISOR |
| support1 | Support@123 | SUPPORT_AGENT |
| customer1 | Customer@123 | AUTHENTICATED_CUSTOMER |

The authoritative role → tool mapping lives in `security/tool_permissions.py`.
The customer toolset, for example, is: `get_customer_profile`, `get_customer_cards`,
`get_transactions`, `create_dispute`, `get_disputes`, `search_docs`.

## Get a token

```bash
curl -X POST http://127.0.0.1:8000/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"Admin@123"}'
```

Use the returned `access_token` as `Authorization: Bearer <token>`.

## Call a tool (curl)

```bash
# List allowed tools
curl http://127.0.0.1:8000/mcp/tools -H "Authorization: Bearer TOKEN"

# Invoke a tool
curl -X POST http://127.0.0.1:8000/mcp/invoke \
  -H "Authorization: Bearer TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"tool_name":"get_customer_profile","arguments":{"customer_id":1},"conversation_id":"test"}'
```

## Expose publicly with ngrok

1. Install ngrok (`choco install ngrok`, `brew install ngrok/ngrok/ngrok`, or download from ngrok.com).
2. `ngrok config add-authtoken <your-authtoken>`
3. Start the server (`uvicorn app:app --port 8000`), then in another terminal:

```bash
ngrok http 8000
```

4. Use the printed `https://….ngrok-free.app` URL as the MCP base URL.

## Connect an MCP client

Claude Desktop (`%APPDATA%\Claude\claude_desktop_config.json` on Windows,
`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS):

```json
{
  "mcpServers": {
    "acmebank": {
      "url": "https://your-url.ngrok-free.app/mcp/sse",
      "transport": "sse",
      "headers": { "Authorization": "Bearer YOUR_JWT_TOKEN" }
    }
  }
}
```

Cursor: add an MCP server with the same URL and an `Authorization: Bearer …` header.
Custom client:

```python
from mcp import ClientSession

async with ClientSession(
    url="https://your-url.ngrok-free.app/mcp/sse",
    headers={"Authorization": "Bearer YOUR_JWT_TOKEN"},
) as session:
    await session.initialize()
    tools = await session.list_tools()
    result = await session.call_tool("get_customer_profile", {"customer_id": 1})
```

Test the inspector:

```bash
npx @modelcontextprotocol/inspector --sse https://your-url.ngrok-free.app/mcp/sse
```

## Security model

- Every endpoint except `/mcp/health` requires a JWT.
- Tools are filtered by the caller's role (`security/tool_permissions.py`).
- `/mcp/invoke` re-checks permission before executing.
- Customer tools enforce own-record-only data access.
- `/mcp/roles` is ADMIN-only.

## Troubleshooting

- **"Invalid token"** — get a fresh token; tokens expire (60 min). Format: `Bearer <token>`.
- **403 "Tool not allowed for your role"** — check the role map in `security/tool_permissions.py`.
- **Server won't start** — port 8000 in use, or `.venv` not activated.
- **ngrok fails** — authtoken missing, or the server isn't listening on 8000.
- **Tests** — `pytest tests/test_mcp_server.py -v` (server must be running).
