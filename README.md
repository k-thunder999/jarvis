# Photo Generation API

A FastAPI backend that generates images from text prompts (via free APIs — Cloudflare Workers AI, falling back to Pollinations.ai) and stores them, plus lets you upload and serve existing photos. Built for use with any AI frontend.

## Setup

```bash
cd photo-gen-api
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env              # then add your CLOUDFLARE_ACCOUNT_ID/TOKEN and GEMINI_API_KEY
```

## Run

```bash
uvicorn app.main:app --reload --port 8000
```

API docs (interactive): http://localhost:8000/docs

## Endpoints

| Method | Path                      | Description                              |
|--------|---------------------------|-------------------------------------------|
| POST   | `/api/images/generate`    | Generate image(s) from a text prompt      |
| POST   | `/api/images/upload`      | Upload an existing image file             |
| GET    | `/api/images`             | List stored images (paginated)            |
| GET    | `/api/images/{id}`        | Get metadata for one image                |
| GET    | `/api/images/{id}/file`   | Get the actual image file (use in `<img>`)|
| DELETE | `/api/images/{id}`        | Delete an image                           |
| POST   | `/api/chat`               | Send a message, get a Gemini reply        |
| GET    | `/api/chat/{session_id}`  | Get a conversation's full history         |
| DELETE | `/api/chat/{session_id}`  | Delete a conversation                     |
| POST   | `/ask`                    | Streamed reply for the Jarvis frontend (see below) |

### Generate example

```bash
curl -X POST http://localhost:8000/api/images/generate \
  -H "Content-Type: application/json" \
  -d '{"prompt": "a cozy cabin in a snowy forest, digital art", "size": "1024x1024", "n": 1}'
```

Response:
```json
{
  "total": 1,
  "items": [
    {
      "id": "a1b2c3...",
      "filename": "a1b2c3....png",
      "prompt": "a cozy cabin in a snowy forest, digital art",
      "source": "generated",
      "width": 1024,
      "height": 1024,
      "created_at": "2026-08-03T12:00:00",
      "url": "/api/images/a1b2c3.../file"
    }
  ]
}
```

### Chat example

```bash
# First message — omit session_id, get one back
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "What can you help me with?"}'

# Reply with the returned session_id to continue the same conversation
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"message": "Can you also generate images?", "session_id": "PASTE_SESSION_ID_HERE"}'
```

Response:
```json
{
  "session_id": "d4e5f6...",
  "reply": "Yes! You can call POST /api/images/generate with a prompt...",
  "messages": [
    { "role": "user", "content": "What can you help me with?", "created_at": "..." },
    { "role": "assistant", "content": "...", "created_at": "..." }
  ]
}
```

### Using from your frontend

```js
// Generate
const res = await fetch("http://localhost:8000/api/images/generate", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ prompt: "a red bicycle on a beach", size: "1024x1024", n: 1 }),
});
const { items } = await res.json();
const imgUrl = `http://localhost:8000${items[0].url}`;
// <img src={imgUrl} />

// Chat — keep sessionId in your frontend state (e.g. React useState) between calls
let sessionId = null; // set to the returned session_id after the first message

const chatRes = await fetch("http://localhost:8000/api/chat", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ message: "Hello!", session_id: sessionId }),
});
const chatData = await chatRes.json();
sessionId = chatData.session_id; // save for the next message
console.log(chatData.reply);
```

### Jarvis frontend (`/ask`)

`app/routes/ask.py` is an adapter built to match `Jarvis_6.html`'s `ASK_JARVIS_ENDPOINT`
contract exactly, rather than the `/api/chat` shape above. It's backed by **Google's
Gemini API**, chosen specifically because Gemini's text models are free (no credit
card, no subscription) — see https://ai.google.dev/gemini-api/docs/pricing. Image
generation (`/api/images/generate`) uses Cloudflare Workers AI, with an automatic
fallback to Pollinations.ai — see the Cost summary below for details.

Differences from `/api/chat` worth knowing:

- **Request:** `{"content": [...], "model": "fast"|"balanced"|"smart"|"deep", "webSearch": bool}`.
  `content` is a list of Anthropic-style content blocks (text, and optionally one
  image/document attachment) — Jarvis builds these client-side; `ask.py` converts
  them into Gemini's `parts` format before sending.
- **Response:** plain streamed text (not JSON, not SSE) — the answer, optionally followed
  by `\n---CITATIONS---\n` and a JSON array of `{"title", "url"}` objects when `webSearch`
  was on and Gemini's Google Search grounding actually cited something. This always
  returns HTTP 200, even on failure (e.g. a missing API key comes back as a friendly
  sentence in the stream) — Jarvis's fetch code doesn't check `response.status`, so a
  real HTTP error would just render as a raw JSON blob in a chat bubble instead of a
  readable message.
- **Stateless:** Jarvis never sends a session id or prior turns — it keeps the visible
  thread client-side and sends only the current turn. So, unlike `/api/chat`, `/ask`
  doesn't touch the database at all. One consequence: the `persona.py` disclosure
  mechanism below (a saved `"role": "notice"` message) has nothing to attach to here,
  since there's no session. Jarvis instead shows its own `AI_DISCLOSURE` notice —
  see `Jarvis_6.html` — on the first reply of each new thread. Keep the wording of
  the two in sync if you change either.
- **Model tiers & free Search grounding:** Jarvis's fast/balanced/smart/deep picker maps
  to real models in `MODEL_TIERS` at the top of `app/routes/ask.py` — currently
  gemini-2.5-flash-lite / gemini-2.5-flash / gemini-2.5-pro / gemini-3.6-flash. All four
  are free for chat, **but** free Google Search grounding is only available on the
  2.5 Flash / Flash-Lite family. So whenever `webSearch` is on, `ask.py` forces the
  call onto `gemini-2.5-flash` regardless of the tier picked, to guarantee the whole
  pipeline stays free rather than silently billing you for grounding on Pro/3.6.
  Edit `MODEL_TIERS` and `FREE_GROUNDING_MODEL` if you want different models or ever
  add billing and want grounding on the stronger tiers too.

To point Jarvis at a deployed (non-localhost) backend, change `ASK_JARVIS_ENDPOINT` near
the top of `Jarvis_6.html`'s `<script>` block, and add that origin to `ALLOWED_ORIGINS`.

### Cost summary

- **Chat (`/api/chat` and `/ask`, Gemini):** genuinely free — get a key with no
  credit card at https://aistudio.google.com/apikey. Subject to Google's free-tier
  rate limits (requests/day, tokens/minute), not a paid subscription.
- **Images (`/api/images/generate`, Cloudflare Workers AI + Pollinations.ai
  fallback):** also genuinely free. Cloudflare's free tier gives 10,000
  "neurons"/day (roughly 20-50 SDXL-Lightning images) with no credit card; if that
  daily budget runs out mid-batch (or `CLOUDFLARE_ACCOUNT_ID`/`CLOUDFLARE_API_TOKEN`
  are left unset), requests automatically fall back to Pollinations.ai, which needs
  no account or key at all, so image generation always works even with zero setup.
- There is no subscription/paywall built into this app for your end users — both
  providers are free, so there's currently nothing to charge for. If you later swap
  in a paid image provider and want to recoup that cost, you'd need to add a
  payments layer; nothing here does that yet.

## Persona (`app/persona.py`)

The chat assistant is branded as created by 99 Group / Kwame Thunder rather than naming the underlying AI provider. Two things live in `app/persona.py`:

- **`SESSION_DISCLOSURE`** — automatically saved as the first message of every new conversation: *"Hi! I'm an AI assistant built by 99 Group. How can I help today?"* Most AI usage policies (Anthropic's included) require consumer-facing chatbots to disclose that users are talking to an AI, not a human, at the start of each session — this handles that automatically so it doesn't depend on the model remembering. **Make sure your frontend actually displays this message** (it comes back tagged `"role": "notice"` in the `messages` array) — storing it isn't enough, users need to see it.
- **`SYSTEM_PROMPT`** — sent with every request. Tells the model to attribute itself to 99 Group / Kwame Thunder when asked who made it, to describe its capabilities the way a general-purpose AI assistant would, and to never claim to be human.

Two things worth knowing:
1. **This is steering, not a hard guarantee.** A system prompt is strong but not airtight — a sufficiently determined user can occasionally find a way around instructions like "don't mention the underlying provider." That's true for every product built this way, not something specific you did wrong.
2. Double-check that "99 Group" / "Kwame Thunder" are names you have the right to use commercially — misrepresenting an *unrelated* real company or person as your creator would be a problem; branding your own product under your own company's name is normal and fine.

To change the wording, just edit the strings in `app/persona.py` — no other code needs to change.

## Notes

- Images and metadata persist in `storage/` (files) and `images.db` (SQLite) — both are created automatically on first run.
- Set `ALLOWED_ORIGINS` in `.env` to your frontend's URL(s) before deploying (avoid `*` in production).
- Image generation tries Cloudflare Workers AI first, then Pollinations.ai — see `app/routes/images.py` if you want to reorder that, swap in a different Workers AI model, or add a third provider.
- For production, move image storage to S3/GCS and swap SQLite for Postgres.
