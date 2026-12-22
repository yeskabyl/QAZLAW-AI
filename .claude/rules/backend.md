---
paths:
  - "backend/**"
---

# Backend

- **Layers.** `schemas` depends on nothing. `harness`, `agents` and `orchestration` depend on `schemas` and `ports.py`. `adapters`, `database`, `knowledge` and `documents` implement the ports. `core/container.py` connects them; `api` and `worker.py` only use the container.
- **Migrations.** One per phase or feature, never edited after it was released. `test_infrastructure.py` compares the tables in the code with the migrated database, and runs every migration down and up.
- **SQL that touches user data** filters by owner in the query itself. A row that belongs to someone else is answered with 404, not 403.
- **Every external call** has a timeout, a retry policy and a defined failure. `except Exception` is allowed only at the edge of a worker job or a request, and it must log.
- **Tests** use real PostgreSQL. Models are played by `ScriptedModel`, which checks the requests it receives. Never test legal conclusions against invented law; test behaviour.
