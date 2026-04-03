# React dashboard (API integration)

This UI talks to the existing Flask backend at **`/api/*`** — **no backend code changes**.

## Development

1. Start the backend (same host/port you already use, default **5000**).
2. From this folder:

```bash
npm install
npm run dev
```

Vite proxies **`/api` → `http://127.0.0.1:5000`**, so the browser calls same-origin `/api/...` and avoids CORS issues during dev.

## Production build

```bash
npm run build
```

Serve the `dist/` folder behind your web server and either:

- Proxy `/api` to the Flask app, or  
- Set **`VITE_API_BASE`** at build time to the backend origin (e.g. `http://127.0.0.1:5000`). Requests become `${VITE_API_BASE}/api/...`.

## Endpoints used

Matches `backend/blueprints/api.py`:

| Method | Path |
|--------|------|
| GET | `/api/status` |
| POST | `/api/start`, `/api/stop` |
| POST | `/api/settings` |
| GET | `/api/stats`, `/api/logs`, `/api/accounts`, `/api/receivers` |
| POST | `/api/receivers`, `/api/accounts/update` |
| DELETE | `/api/receivers` |
| POST | `/api/test-connection` |

`POST /api/test-connection` may return **401** with JSON; the client handles that without throwing away the body.

## “Opened” mail

The backend does not expose open events. The app records opens client-side when something loads **`/t/:fingerprint`**, where `fingerprint` matches `logFingerprint(time, msg)` in `src/lib/openTracking.ts`.
