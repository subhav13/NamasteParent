# NamasteParent dashboard

Next.js app for adding a family member, choosing a daily call time and reading each check-in.

## Run

```bash
cp .env.example .env.local   # then fill in your own values
npm ci
npm run dev                  # http://localhost:3000
```

It needs the backend from `../backend` and your own Supabase project.

Sign-in is by email and password. To add Google, enable the provider in Supabase Auth, add your dashboard
URL to the allowed redirect URLs, then set `NEXT_PUBLIC_ENABLE_GOOGLE_SIGN_IN=true`.

## Check

```bash
npm run lint
npm test
npm run build
```
