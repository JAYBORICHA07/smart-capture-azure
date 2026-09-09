<img src="assets/icon.svg" width="64" height="64" alt="">

# Smart Capture on Azure

Snap a photo of a bill or receipt and Smart Capture reads it, checks it, files it under a category and indexes it, so you can later ask, by typing or by voice, *"How much did I spend on groceries last month?"*

It's a serverless Python app built on five Azure services:

| Step | Azure service | What it does |
|---|---|---|
| Ingest | **Azure Functions** (Flex Consumption) | HTTP API + web UI, serverless and pay-per-use |
| Extract | **Azure AI Document Intelligence** (`prebuilt-receipt`) | OCR plus structured fields: merchant, date, line items, subtotal, tax, tip, total |
| Validate and categorise | **Azure OpenAI** (`gpt-5-mini`, JSON mode) | Cleans the merchant name, picks a category, writes a summary, flags suspicious receipts |
| Retrieve | **Azure AI Search** (hybrid keyword + vector, HNSW) with `text-embedding-3-small` | Stores every expense and powers RAG questions |
| Voice | **Azure AI Speech** (browser SDK, token exchange) | Speech-to-text for questions, neural text-to-speech for answers |

It also uses Blob Storage for the original images and Application Insights for logs and traces. All of it is defined in **Bicep** and deploys with a single `azd up`.

## Architecture

```mermaid
flowchart LR
    U[Browser / phone<br/>web UI] -- photo --> F[Azure Functions<br/>POST /api/receipts]
    F --> DI[Document Intelligence<br/>prebuilt-receipt]
    DI --> R{Rule checks<br/>totals, dates, confidence}
    R --> AOAI[Azure OpenAI<br/>review + category]
    AOAI --> EMB[Embeddings]
    EMB --> S[(Azure AI Search<br/>expenses index)]
    F --> B[(Blob Storage<br/>original images)]

    U -- question / voice --> Q[POST /api/ask]
    Q --> P[Azure OpenAI<br/>query planner]
    P -- OData filter + hybrid query --> S
    S --> A[Python aggregation<br/>exact totals]
    A --> G[Azure OpenAI<br/>grounded answer + citations]
    G --> U
    U <-. token .-> SP[Azure AI Speech<br/>STT / TTS]
```

### Design decisions worth talking about

- **Rules and an LLM, not just an LLM.** Arithmetic checks are deterministic: subtotal + tax + tip = total, line items add up, no future dates, OCR confidence. Azure OpenAI handles the fuzzy parts: the category, cleaning up `BLUE BEAN COFFEE #0142` to `Blue Bean Coffee`, and spotting receipts that look wrong. If the model call fails, the expense is still saved and flagged for review instead of being lost.
- **RAG that can add up.** Plain top-k retrieval can't answer *"how much did I spend in November?"* because it only returns the k most similar receipts, not all of them. The `/ask` flow therefore runs in three steps:
  1. **Plan.** The LLM turns the question into a structured plan: search text, category, merchant and date range, with relative dates like "last month" resolved.
  2. **Retrieve.** The plan becomes an OData filter that pulls every matching receipt.
  3. **Answer.** Python computes the totals exactly, and the model writes a short answer that cites receipts as `[1]`, `[2]`.

  Open-ended questions ("when did I last buy coffee?") use hybrid BM25 + vector search instead.
- **Structured output.** Every model call that feeds code uses `response_format: json_object`, and the result is checked against an allowed list (unknown categories become `Other`, dates must be valid ISO dates).
- **The Speech key never reaches the browser.** The Function swaps it for a 10-minute authorization token, and the browser SDK uses that token.
- **Identity where it matters.** The Function App uses a system-assigned managed identity to reach its storage, so there are no storage connection strings. The code also accepts Entra ID for the AI services: leave a `*_KEY` setting empty and it falls back to `DefaultAzureCredential`.
- **Testable without Azure.** The SDK clients are injected. The tests build real `azure-ai-documentintelligence` model objects and run them against in-memory fakes, so CI needs no subscription.

## Project layout

```
function_app.py          HTTP routes (Azure Functions Python v2 model)
smartcapture/
  extraction.py          Document Intelligence result -> Expense
  review.py              rule checks + Azure OpenAI review/categorisation
  search_index.py        AI Search index schema, upsert, hybrid query
  rag.py                 query planning, OData filters, aggregation, grounded answers
  speech.py              Speech token exchange
  pipeline.py            wires it all together
  clients.py, config.py  SDK client factories (key or Entra ID), settings
web/index.html           single-page UI: capture, history, ask (text + voice)
infra/                   Bicep (subscription scope) for every resource
scripts/cli.py           use the pipeline from a terminal
scripts/make_samples.py  generates the sample receipts in samples/
tests/                   pytest suite, no Azure needed
```

## Deploy to Azure

You need an Azure subscription (the [free account](https://azure.microsoft.com/free) works), the [Azure Developer CLI](https://aka.ms/azd-install), and the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli).

```bash
azd auth login
azd up            # pick an environment name, subscription and region (e.g. eastus, swedencentral)
```

`azd up` creates the resource group and all resources from `infra/`, packages the app and deploys it. When it finishes, it prints `WEB_APP_URL`. Open that URL to use the app.

Useful options (set before `azd up`):

```bash
azd env set AZURE_OPENAI_LOCATION swedencentral  # if the models aren't available in your main region
azd env set APP_ACCESS_CODE some-long-secret     # require a code before anyone can use your API
azd env set AZURE_SEARCH_SKU basic               # if your subscription already has a free search service
azd env set AZURE_DOCINTEL_SKU S0                # likewise if you already use a free (F0) Document Intelligence
azd env set AZURE_SPEECH_SKU S0                  # ... or a free (F0) Speech resource
```

**Cost:** Document Intelligence, Speech and AI Search all run on their free tiers, and Functions Flex Consumption has a monthly free grant. Azure OpenAI has no free tier, but this app uses a few thousand tokens per receipt, which costs fractions of a cent. Run `azd down --purge` when you're finished.

> If you have an existing deployment of a different model, override `chatModelName`/`chatModelVersion` in `infra/main.bicep`. Model availability and retirement dates vary by region; check the [Azure OpenAI models page](https://learn.microsoft.com/azure/ai-foundry/openai/concepts/models).

## Run locally

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest                                   # 28 tests, no Azure required

cp local.settings.sample.json local.settings.json   # fill in endpoints/keys (or copy them from the deployed app)
python scripts/make_samples.py           # generates samples/*.png
python scripts/cli.py capture samples/*.png
python scripts/cli.py list
python scripts/cli.py ask "How much did I spend on groceries in November 2026?"

func start                               # Azure Functions Core Tools; UI at http://localhost:7071/api/ui
```

## API

| Method | Route | Body | Returns |
|---|---|---|---|
| `POST` | `/api/receipts` | `multipart/form-data` with `file`, or raw image bytes with an image `Content-Type` | The extracted, reviewed expense (`201`) |
| `GET` | `/api/expenses?top=50` | | `{"expenses": [...]}`, newest first |
| `GET` | `/api/expenses/{id}` | | One expense |
| `POST` | `/api/ask` | `{"question": "..."}` | `{"answer", "plan", "statistics", "sources"}` |
| `GET` | `/api/speech/token` | | `{"token", "region"}` for the Speech SDK |
| `GET` | `/api/health` | | Which services are configured |
| `GET` | `/api/ui` | | The web app |

If `APP_ACCESS_CODE` is set, every API call must send it in the `x-access-code` header. The UI asks for it once and remembers it.

```bash
curl -F "file=@samples/receipt-cafe.png" https://<app>.azurewebsites.net/api/receipts
curl -H "Content-Type: application/json" -d '{"question":"What did I spend on coffee?"}' \
     https://<app>.azurewebsites.net/api/ask
```

Example response from `POST /api/receipts`:

```json
{
  "merchant": "Blue Bean Coffee",
  "transaction_date": "2026-11-18",
  "total": 17.42, "subtotal": 14.2, "tax": 1.22, "tip": 2.0, "currency": "USD",
  "items": [{"description": "Oat Latte 16oz", "quantity": null, "amount": 5.75}, "..."],
  "category": "Food & Dining", "subcategory": "Coffee shop",
  "summary": "Two coffees and a muffin at a coffee shop.",
  "issues": [], "needs_review": false, "confidence": 0.98
}
```

## Ideas for next steps

- An Event Grid / Blob trigger so receipts emailed or dropped into storage are captured automatically
- Multi-user support with Entra ID (App Service Authentication) and a `user_id` security filter on the index
- Semantic ranker and a custom Document Intelligence model for invoices
- Monthly budget alerts with a Timer trigger
