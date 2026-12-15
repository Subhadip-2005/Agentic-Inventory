# Auth & RBAC

## Human admins
`POST /api/auth/login {username,password}` returns a JWT (HS256, 120 min). Send it as `Authorization: Bearer <token>`. Passwords are PBKDF2-SHA256 salted hashes.

## Agents
1. An admin creates an agent in **Users & agents** (or `POST /api/agents`) and gets an API key (`agk_...`). Only its SHA-256 hash is stored; the key is shown once.
2. The agent either sends `X-API-Key: <key>` on every call, or exchanges it once at `POST /agent/v1/login {api_key}` for a 30-minute JWT.
3. Revoking an agent (`DELETE /api/agents/{id}`) blocks its key and any token it already holds, because tokens are re-checked against the agents table.

## MCP
* stdio: the server uses `AGENT_API_KEY` from its environment.
* HTTP: each client sends its own agent key as `Authorization: Bearer <key>`. The server verifies it against the backend (401 otherwise), then makes every tool call as that agent. Two clients with different keys get different permissions.

## Role matrix
| Permission | admin | inventory_manager | analyst | agent_reader | agent_inventory |
|---|---|---|---|---|---|
| read products / sales / dashboards | yes | yes | yes | yes | yes |
| create / update products | yes | yes | no | no | yes |
| delete products | yes | no | no | no | no |
| upload Excel/CSV | yes | yes | no | no | no |
| download Excel/CSV | yes | yes | yes | no | no |
| prompt console / run_prompt | yes | yes | yes | no | yes |
| manage users, agents, audit log | yes | no | no | no | no |

Denied actions return `403` with the missing permission. This also applies to prompts (an analyst typing "delete sku ..." gets 403). Every mutation is written to the audit log with actor and type (human or agent). Prompt deletes also need an explicit confirmation.
