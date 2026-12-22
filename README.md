# AI Form Filler

Reads student documents, builds a profile you review, and fills a scholarship application in the browser.
Your local Qwen model and Supabase are the only AI and database involved.

> **Scope: practice forms only.** This build does not touch MahaDBT or any government website.
> `*.gov.in`, `*.nic.in` and any host containing `mahadbt` are refused by the engine and the API, and the
> extension only has permission for `localhost` / `127.0.0.1`. The portals in `public/mock-portal/` are fake.

## How it works

```
documents -> OCR (local) -> rules + Qwen -> you review -> profile (Supabase or local file)
practice form -> extension reads fields -> app matches them -> fill -> you approve -> submit
```

| Part | Where |
|---|---|
| Web app and API (Next.js, TypeScript, Zod, Tailwind) | `app/`, `lib/` |
| Chrome extension (Manifest V3) | `extension/` |
| OCR service (PaddleOCR PP-OCR models on ONNX Runtime) | `ocr-service/` |
| Database schema | `supabase/migrations/` |
| Fake portals and fake documents | `public/mock-portal/`, `samples/` |

## Run it

Needs Node 20+, Python 3.10+, and Ollama (or LM Studio) with your Qwen model.

```bash
# 1. OCR service (keep running)
cd ocr-service
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python main.py

# 2. Web app (second terminal, repo root)
npm install
cp .env.example .env.local         # Windows: copy .env.example .env.local
npm run dev
```

Open http://localhost:3000, upload the files in `samples/`, check the values, **Save profile**, then **Open agent demo**.

### Your Qwen model

Run `ollama list`. The app picks the first installed model with "qwen" in its name (preferring "coder").
To force one, set `LLM_MODEL` in `.env.local`. For LM Studio set `LLM_BASE_URL=http://127.0.0.1:1234/v1`.
Without a model the app still works using rules only.

### Supabase

The `ai-form-filler` project (Mumbai) already has the table and private bucket. In `.env.local` set:

- `SUPABASE_SECRET_KEY`: Dashboard → Project Settings → API Keys → secret key
- `DATA_ENCRYPTION_KEY`: `node -e "console.log(require('crypto').randomBytes(32).toString('hex'))"`

Leave the secret key empty to store data in `.data/` on your computer instead. Keep the encryption key safe:
without it the stored Aadhaar number cannot be read back.

### Chrome extension

1. `chrome://extensions` → enable **Developer mode** → **Load unpacked** → choose `extension/`.
2. Open http://localhost:3000/mock-portal/index.html, then click the extension icon to open the side panel.

The web app must be running on port 3000.

## What the agent will not do

- Tick declarations or any checkbox, or enter passwords, OTPs, captchas or files.
- Submit without a review plus typing `SUBMIT`. An approval works once, expires in 2 minutes, and is
  rejected if the form changed after you reviewed it.
- Make up values. Form values come only from your saved profile; the model sees field labels and key
  names when matching, never your values. A value the model reads from a document must quote that document.
- Overwrite something already typed in a field.

## Tests

```bash
npm test                 # unit tests
npm run build && npm run test:e2e   # needs the OCR service; first run: npx playwright install chromium
```

The end-to-end test uses a stand-in for the model, so it does not measure how well Qwen performs.

## Current limits

- OCR reads English and digits, not Marathi (Devanagari).
- Tested on clean, generated documents. Real scans and photos will be less accurate, so review every value.
- Single student per installation, no login. Run it on your own computer only.
- The Gemini API is not used, so documents are never sent to a cloud model.
