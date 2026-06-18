# Knowledge Base API

A personal semantic fact store. You write facts in plain text; the API embeds them as vectors and stores them in a local database. Later you can search by meaning, not just keywords — ask "what do I know about caching?" and it returns the most semantically similar facts even if none of them contain that exact word.

---

# To run
run .venv/bin/uvicorn main:app --reload

---

## What it does

Each **fact** is a short piece of knowledge you want to persist — a decision, a rule, a finding, a definition. Facts belong to a **project** and carry a **type** (operational vs conceptual), a **source**, and a **status** (active / superseded / disputed) so you can track when something you believed turns out to be wrong or replaced by something newer.

When you add a fact, the server converts its text into a 384-dimensional vector using a small local ML model and stores both the text and the vector together. When you search, your query is embedded the same way and the database finds the closest vectors — meaning results are ranked by semantic similarity, not string matching.

---

## Tech stack

| Layer | Technology | Why |
|---|---|---|
| Language | Python 3.14 | Latest stable; used for type narrowing with `Literal` |
| Web framework | FastAPI | Automatic request validation, OpenAPI docs at `/docs`, async-ready |
| Server | Uvicorn | ASGI server that runs FastAPI; `--reload` flag for dev |
| Vector database | LanceDB | Embedded (no separate process), stores vectors + metadata together on disk, supports ANN search |
| Columnar format | PyArrow | LanceDB uses Arrow tables internally; the schema is defined in Arrow types |
| Embedding model | sentence-transformers (`all-MiniLM-L6-v2`) | Runs fully locally, no API calls, produces 384-dim vectors good for semantic similarity |
| Data validation | Pydantic | FastAPI uses it to parse request bodies and serialize responses |
| Numerics | NumPy | Converts the model's output tensor to a plain float32 list LanceDB can store |
| Config | python-dotenv | Loads `API_KEY` and `LANCEDB_PATH` from `.env` at startup |

---

## Library roles in detail

**FastAPI** handles routing, request parsing, and response serialization. Each endpoint is a plain Python function decorated with `@app.get` / `@app.post` / `@app.patch`. FastAPI reads the function's type annotations to know what to validate and what to return.

**Pydantic** is what makes that validation work. `FactIn`, `StatusPatch`, and `FactOut` are Pydantic models — when a request body arrives, FastAPI hands it to Pydantic to parse and reject anything that doesn't match the schema before your function is even called.

**Uvicorn** is the process that actually listens on the port. FastAPI on its own is just a Python object; Uvicorn gives it a network interface.

**LanceDB** is the database. It's serverless — there's no daemon to manage, it just reads and writes files in `./lancedb_data/`. It understands vectors natively: `table.search(vector)` does approximate nearest-neighbor search across all stored facts. The `.where("status = 'active'")` call adds a scalar filter on top of that.

**PyArrow** provides the schema definition language LanceDB expects. `pa.schema([pa.field("vector", pa.list_(pa.float32(), 384)), ...])` tells LanceDB exactly what types each column holds. Without it LanceDB would have to infer types from the first row, which is fragile.

**sentence-transformers** wraps the `all-MiniLM-L6-v2` model (downloaded from Hugging Face on first run, then cached locally). `model.encode(text, normalize_embeddings=True)` turns a string into a unit-norm 384-dim float array. Normalizing makes cosine similarity equivalent to dot product, which is what LanceDB's default metric uses.

**NumPy** converts the model output from a NumPy array to a Python list of `float32` values that PyArrow can serialize. One line: `vec.astype(np.float32).tolist()`.

**python-dotenv** reads the `.env` file and injects its values into `os.environ` before anything else runs. This keeps secrets out of source code.

---

## API reference

All endpoints require the header `X-API-Key: <your key>`.

### `POST /facts`
Add a new fact. Status is set to `active` automatically.

```json
{
  "content": "LanceDB stores vectors and metadata in the same row",
  "project": "kb",
  "type": "conceptual",
  "source": "lancedb docs"
}
```

### `GET /facts?project=<name>`
List all active facts. `project` filter is optional.

### `PATCH /facts/{id}`
Update a fact's status. Use this to mark something superseded when you learn better information.

```json
{
  "status": "superseded",
  "superseded_by": "<id of the newer fact>"
}
```

### `GET /facts/search?q=<query>&limit=10`
Semantic search over active facts. Returns up to `limit` results ranked by similarity to `q`. The query doesn't need to share words with the stored facts — it matches by meaning.

---

## Running

```bash
cd ~/knowledge-base
source .venv/bin/activate
uvicorn main:app --reload
```

Interactive docs: http://127.0.0.1:8000/docs

---

## Files

```
knowledge-base/
├── main.py          # entire application
├── .env             # API_KEY and LANCEDB_PATH (not committed)
├── lancedb_data/    # created automatically on first run
└── .venv/           # Python virtual environment
```
