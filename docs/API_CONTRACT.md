# API Contract (source of truth for backend, Flutter and webapp)

All three projects MUST follow this contract exactly. Base path: `/api/v1`. JSON only.

## Conventions

- Auth header: `Authorization: Bearer <access_token>`.
- Session transport: native clients (Flutter) get and send the refresh token in JSON bodies. Browser clients (the
  webapp) send `X-Session-Transport: cookie` on every request with credentials included; the refresh token then lives
  in an HttpOnly cookie (see "Cookie session transport" below) and is never in a body.
- IDs are UUID strings. Timestamps are RFC3339 UTC strings.
- Success responses return the resource JSON directly (no envelope).
- Error responses: HTTP status + body
  ```json
  { "error": { "code": "invalid_credentials", "message": "Human readable", "details": {"field": "reason"} } }
  ```
  `details` is optional (used for `validation_error`).
- Error codes: `validation_error`(422), `invalid_credentials`(401), `unauthorized`(401), `invalid_token`(400/401),
  `token_expired`(401), `email_not_verified`(403), `account_disabled`(403), `forbidden`(403),
  `invalid_mfa_code`(401), `not_found`(404), `conflict`(409), `rate_limited`(429), `internal_error`(500),
  `reauthentication_required`(403: the operation needs a recent sign-in; sign in again and retry),
  `account_exists_sign_in_required`(409, `POST /auth/google` only: see below),
  `billing_disabled`(503, billing endpoints while Stripe is not configured), `billing_unavailable`(502).
- `rate_limited` is also returned per **account** (from any IP) after 10 second-factor or current-password attempts
  in 15 minutes (`/auth/login/2fa`, `/me/2fa/*`, `/me/change-password`).
- `POST /auth/login` returns `rate_limited` (429) once **failed** password checks reach 10 per 15 minutes for the same
  email from the same client (IPv4 address / IPv6 /64), or 100 per hour for that email from any client. Only failures
  count, a correct password from another client still works, and unknown emails are throttled and answered identically
  (no account enumeration). While blocked, even the correct password gets 429. Passkey and Google sign-in are not
  throttled this way.
- An MFA challenge (`mfa_token`) and a refresh token stop working (401 `invalid_token`) once the account's sessions
  are revoked (password change/reset, admin revoke-sessions, deactivation).
- Password policy: min 8 chars, max 128.

## Objects

```jsonc
// User
{ "id": "uuid", "email": "a@b.com", "name": "Ada", "role": "user|admin",
  "email_verified": true, "is_active": true, "totp_enabled": false, "passkey_count": 0,
  "has_password": true, "identities": ["google"],   // has_password=false for Google-created accounts
  "created_at": "...", "updated_at": "..." }

// Tokens (refresh_token is omitted with X-Session-Transport: cookie)
{ "access_token": "jwt", "refresh_token": "opaque", "token_type": "Bearer", "expires_in": 900 }

// AuthResponse (successful login)
{ "mfa_required": false, "tokens": Tokens, "user": User }

// MfaChallenge (password ok, 2FA needed)
{ "mfa_required": true, "mfa_token": "short-lived jwt (5 min)", "methods": ["totp", "recovery_code", "passkey"] }

// Passkey
{ "id": "uuid", "name": "MacBook", "created_at": "...", "last_used_at": "... | null" }

// Paginated<T>
{ "items": [T], "total": 123, "page": 1, "per_page": 20 }
```

Access token: HS256 JWT, claims `sub` (user id), `role`, `typ: "access"`, `exp`, `iat`, `jti`. TTL default 15m.
Refresh token: random opaque string, stored hashed (SHA-256) in DB, rotated on every refresh
(old one revoked; reuse of a revoked token revokes the whole family). TTL default 30 days.

## Public endpoints

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/healthz` (no /api/v1 prefix) | – | `{"status":"ok"}` |
| POST | `/auth/register` | `{email, password, name}` | 202 `{message}`: identical for new and already-registered addresses (see below) |
| POST | `/auth/login` | `{email, password}` | 200 AuthResponse **or** MfaChallenge |
| POST | `/auth/login/2fa` | `{mfa_token, code}` (TOTP 6 digits or recovery code) | 200 AuthResponse |
| GET | `/auth/providers` | – | 200 `{"google": {"enabled": bool, "web_client_id": "..."}}` (public) |
| POST | `/auth/google` | `{id_token}` (Google ID token) | 200 AuthResponse **or** MfaChallenge; 401 `invalid_token`; 404 `google_signin_disabled`; 409 `account_exists_sign_in_required` |
| GET | `/billing/config` | – | 200 `{"enabled","mock","publishable_key","subscriptions"}` (public; `enabled=false` while Stripe is not configured) |
| POST | `/billing/checkout` | `{mode?}` (`payment` default, or `subscription`), Bearer | 200 `{session_id, url}` (redirect the browser to `url`); 422 `validation_error`; 503 `billing_disabled`. The amount/price is server config, never client input |
| POST | `/webhooks/stripe` | raw Stripe event + `Stripe-Signature` | 200 `{message}` (unknown event types are acknowledged); 401 bad signature; 503 `billing_disabled`; 5xx when a handler fails so Stripe retries |
| POST | `/auth/refresh` | `{refresh_token}`, or none with the cookie | 200 Tokens |
| POST | `/auth/logout` | `{refresh_token}`, or none with the cookie | 204 (idempotent) |
| POST | `/auth/verify-email` | `{token}` | 200 `{message}` |
| POST | `/auth/resend-verification` | `{email}` | 202 `{message}` (always 202) |
| POST | `/auth/forgot-password` | `{email}` | 202 `{message}` (always 202, no user enumeration) |
| POST | `/auth/reset-password` | `{token, password}` | 200 `{message}` (signs out everywhere: refresh **and** access tokens) |
| POST | `/auth/passkey/login/begin` | `{email?}` (accepted, ignored: always a discoverable ceremony, user verification required) | 200 `{session_id, options}` |
| POST | `/auth/passkey/login/finish` | `{session_id, credential}` | 200 AuthResponse (passkey satisfies MFA) |

### Cookie session transport (browsers)

With the request header `X-Session-Transport: cookie`:
- `/auth/login`, `/auth/login/2fa`, `/auth/google`, `/auth/passkey/login/finish` (when they return an AuthResponse) and
  `/auth/refresh` set the refresh token as a cookie and omit `refresh_token` from the JSON. An MfaChallenge sets nothing.
- Cookie: `__Secure-rt` (`rt` when the server runs with `COOKIE_SECURE=false`), `HttpOnly; Secure; SameSite=Strict;
  Path=/api/v1/auth; Max-Age=<refresh TTL>`, host-only unless `COOKIE_DOMAIN` is set.
- `/auth/refresh` and `/auth/logout` read the token from the cookie when the body has none. A body token wins (a client
  can move a stored token into the cookie by sending it once with the header). Refresh rotates the cookie; a failed
  refresh (4xx) clears it; logout always clears it. With the header but no cookie and no body: refresh → 401
  `invalid_token`, logout → 204.
- CSRF: a request authenticated by the cookie without the header, or with an `Origin` not explicitly listed in
  `CORS_ALLOWED_ORIGINS`, → 403 `forbidden`. Without the header and without a body token or cookie → 422 as before.
- CORS allows the `X-Session-Transport` header and sends `Access-Control-Allow-Credentials: true` to explicitly listed
  origins only. The webapp and API must be same-site (e.g. `app.example.com` + `api.example.com`); otherwise route the
  API through the webapp's origin, because browsers block third-party cookies.

Login when `REQUIRE_EMAIL_VERIFICATION=true` and email unverified → 403 `email_not_verified`.
Disabled user → 403 `account_disabled`.

Registration (`POST /auth/register`) never reveals whether an address is taken: it answers `202 {message}` with the same
body either way and returns no user. A new address gets the verification email; an existing one is left untouched and its
owner is emailed an "you already have an account" notice with sign-in and reset-password links (throttled per address,
shared with forgot-password). Clients should show the message ("check your email") and send the user to sign in. With
`REQUIRE_EMAIL_VERIFICATION=false` a fresh account can sign in immediately, which the registrant (only) can tell apart.

Google sign-in (`POST /auth/google`): matched by Google `sub`, else by case-insensitive email **only when Google is
authoritative for that address** (`gmail.com`/`googlemail.com`, or the ID token's `hd` claim equals the email's domain):
the identity is linked and the email marked verified (if the local account was unverified, its password, TOTP, recovery
codes, passkeys and sessions are wiped first). For any other domain with an existing account the call fails with 409
`account_exists_sign_in_required`: sign in with the password instead. If no account has that email, a new account is
created with `has_password=false` (for every domain). TOTP users get the same MfaChallenge and
finish via `/auth/login/2fa`. Password login and `/me/change-password` fail for accounts without a password (generic
`invalid_credentials` / 409 `password_not_set`); such users set one through forgot/reset-password. `/me/2fa/totp/disable`
takes `password` only when `has_password=true`.

## Authenticated user endpoints (Bearer)

| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/me` | – | User |
| PATCH | `/me` | `{name}` | User |
| POST | `/me/change-password` | `{current_password, new_password}` | 200 `{message}` (signs out everywhere, including this session) |
| POST | `/me/2fa/totp/setup` | – | `{secret, otpauth_url}` (pending until enabled; needs a recent sign-in) |
| POST | `/me/2fa/totp/enable` | `{code}` | `{recovery_codes: [10 strings]}` |
| POST | `/me/2fa/totp/disable` | `{password, code}` | 200 `{message}` |
| POST | `/me/2fa/recovery-codes` | `{code}` | `{recovery_codes: [...]}` (regenerate) |
| GET | `/me/passkeys` | – | `[Passkey]` |
| POST | `/me/passkeys/register/begin` | – | `{session_id, options}` (needs a recent sign-in) |
| POST | `/me/passkeys/register/finish` | `{session_id, name, credential}` | 201 Passkey |
| DELETE | `/me/passkeys/:id` | – | 204 |

## Admin endpoints (Bearer, role=admin)

| Method | Path | Body / Query | Response |
|---|---|---|---|
| GET | `/admin/stats` | – | `{users_total, users_active, users_verified, users_2fa}` |
| GET | `/admin/users` | `?page=1&per_page=20&q=` | Paginated<User> |
| GET | `/admin/users/:id` | – | User |
| PATCH | `/admin/users/:id` | `{name?, role?, is_active?, email_verified?}` | User |
| DELETE | `/admin/users/:id` | – | 204 (cannot delete self) |
| POST | `/admin/users/:id/revoke-sessions` | – | 204 (refresh and access tokens stop working at once) |

Sessions: access tokens carry the user's session version; password change/reset, revoke-sessions and deactivation
bump it, so outstanding access tokens get 401 `unauthorized` immediately (clients then try to refresh, which also fails).
"Recent sign-in" means a password/Google/passkey login within `REAUTH_MAX_AGE` (10 min); refreshing does not renew it.
| GET | `/admin/audit-logs` | `?page&per_page&user_id=` | Paginated<`{id, user_id, actor_id, action, ip, user_agent, metadata, created_at}`> |

## WebAuthn / passkeys

- `options` is exactly what github.com/go-webauthn/webauthn returns (`{"publicKey": {...}}`), binary fields base64url.
- `credential` is the standard WebAuthn JSON serialization (`PublicKeyCredential.toJSON()` shape,
  base64url fields: `id`, `rawId`, `type`, `response{clientDataJSON, attestationObject|authenticatorData, signature, userHandle}`).
- `session_id` is an opaque server-side key for the stored ceremony session (5 min TTL).

## Email links

- Verify: `{FRONTEND_URL}/verify-email?token=<token>`
- Reset:  `{FRONTEND_URL}/reset-password?token=<token>`
Tokens are random, stored hashed, single use; verify TTL 24h, reset TTL 1h.
Both the SvelteKit webapp and Flutter (go_router, web + deep links) implement these two routes.

## Backend configuration (env vars)

`APP_ENV` (dev|prod), `HTTP_PORT` (8080), `DB_DRIVER` (sqlite|postgres), `DATABASE_URL`
(sqlite: `file:data/app.db`, postgres DSN), `JWT_SECRET`, `ACCESS_TOKEN_TTL` (15m), `REFRESH_TOKEN_TTL` (720h),
`REQUIRE_EMAIL_VERIFICATION` (true), `MAIL_DRIVER` (console|smtp), `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`,
`SMTP_PASSWORD`, `MAIL_FROM`, `FRONTEND_URL` (http://localhost:5173), `CORS_ALLOWED_ORIGINS` (comma list; `*` refused in
prod), `COOKIE_SECURE` (true in prod), `COOKIE_DOMAIN` (empty = host-only),
`WEBAUTHN_RP_ID` (localhost), `WEBAUTHN_RP_NAME`, `WEBAUTHN_RP_ORIGINS` (comma list),
`ADMIN_EMAIL` / `ADMIN_PASSWORD` (seed an admin on first start if set),
`GOOGLE_CLIENT_IDS` (comma list of web/iOS/Android OAuth client IDs, first = web; empty disables Google sign-in),
`REAUTH_MAX_AGE` (10m), `SMTP_REQUIRE_TLS` (true in prod), `SWAGGER_ENABLED` (true; false in prod),
optional Stripe billing: `STRIPE_SECRET_KEY`, `STRIPE_PUBLISHABLE_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_MOCK_MODE`
(default true in dev while no secret key is set; refused in prod), `STRIPE_PRICE_ID`, `STRIPE_AMOUNT` (minor units),
`STRIPE_CURRENCY` (usd), `STRIPE_PRODUCT_NAME`.

## Repository layout

```
backend/        Go + Beego v2 API (module github.com/lingster/go-rest-template/backend), main at backend/main.go
backend/swagger swagger.json generated by `bee generate docs` (committed), UI served at /swagger/ (when `SWAGGER_ENABLED`)
flutter_app/    Flutter client (Riverpod, go_router, dio, flutter_secure_storage)
webapp/         SvelteKit (sv create, TS, Tailwind, adapter-cloudflare) auth + admin UI
.github/        CI (push to main / PR) + release workflow (on release published)
docs/           this contract + other docs
```
Dev ports: API 8080, webapp 5173, Mailpit UI 8025 / SMTP 1025.
