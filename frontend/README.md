# NamasteParent dashboard

Next.js app for adding a family member, choosing a daily call time and reading each check-in.

## Run

```bash
cp .env.example .env.local   # the API's address
npm ci
npm run dev                  # http://localhost:3000
```

It needs the backend from `../backend`. Sign-in is by email and password, handled by that backend.

## Build

```bash
npm run build                # static files in out/
```

`NEXT_PUBLIC_API_URL` is read when building, so a different API address needs a new build.
`public/_headers` sets the response headers on Cloudflare Pages; other hosts need their own equivalent.
See the root README for deploying.

## Check

```bash
npm run lint
npm test
npm run build
```
