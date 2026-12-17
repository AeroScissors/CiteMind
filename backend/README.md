# CiteMind backend

FastAPI service, agents, orchestrator and worker for CiteMind. See the
repository README for setup, and ARCHITECTURE.md for how it fits together.

```bash
pip install -e ".[dev]"
citemind migrate          # apply database migrations
citemind demo-site        # serve the fictional demo website
citemind worker           # run queued and scheduled runs (queue mode)
citemind demo             # create the demo project and run one mock audit
uvicorn citemind.api.main:app --port 8000
python -m pytest tests
```
