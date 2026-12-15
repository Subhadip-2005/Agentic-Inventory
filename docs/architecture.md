# Architecture

```mermaid
flowchart LR
  Admin[Human admin<br/>browser] -->|JWT| UI[Admin UI<br/>frontend/]
  UI -->|/api/*| API
  subgraph Backend [FastAPI backend]
    API[Admin API<br/>CRUD, Excel, dashboards]
    PROMPT[Prompt layer<br/>LLM or rule parser -> intent]
    AGENT[Agent JSON API<br/>/agent/v1/*]
    AUTH[Auth + RBAC<br/>JWT / API keys / roles]
    API --- AUTH
    AGENT --- AUTH
    PROMPT --> API
  end
  API --> DB[(SQLite<br/>products, sales,<br/>users, agents, audit)]
  AGENT --> DB
  Agent[External AI agent] -->|X-API-Key or Bearer| AGENT
  Client[MCP client<br/>Claude Desktop etc.] -->|Bearer agent key| MCP[MCP server<br/>mcp-server/]
  MCP -->|X-API-Key, same RBAC| AGENT
  MCP -->|run_prompt| PROMPT
```

* One database, one RBAC implementation. Humans, agents and MCP calls all pass through the same permission check.
* The prompt layer turns text into a structured intent, then executes it through the same functions as the UI, so a prompt can never do more than the caller's role allows.
* The MCP server holds no data and no business logic. It forwards to the backend as an agent, so RBAC is enforced in one place.
