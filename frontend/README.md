# PayFlow web

Next.js 16 app for PayFlow: the live processing view, invoice detail, approval inbox, dashboard, Ask and evals.
Everything it shows comes from the PayFlow API; it holds no data of its own.

```bash
cp .env.example .env.local   # NEXT_PUBLIC_API_URL points at the API
npm install                  # also copies the pdf.js worker into public/
npm run dev                  # http://localhost:3000
```

| Command | What it does |
| --- | --- |
| `npm run lint` / `npm run typecheck` | ESLint and TypeScript |
| `npm run build` | Production build (`NEXT_PUBLIC_API_URL` is baked in here) |
| `npx playwright test` | End-to-end tests; starts the policy service, API and web on ports 8101/8100/3100 |
| `SCREENSHOTS=1 npx playwright test screenshots` | Refreshes `docs/screenshots` |

The e2e tests need Postgres migrated and seeded (`make db seed` from the repository root) and use the offline fake
model, so they need no API keys.

## Layout

- `src/app/` — one folder per page. Pages are client components that fetch from the API.
- `src/lib/api.ts` — typed API client, the streamed `POST /invoices` reader and error mapping.
- `src/lib/format.ts` — Indian number formatting (₹1,23,456.00, lakh/crore) and IST dates.
- `src/components/` — timeline, charts, badges, and the empty/error/cold-start states.
