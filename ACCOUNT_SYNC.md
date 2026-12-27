# Account sync

Same account, many devices, opt-in. Local-first stays the default:
installs start empty and nothing syncs until the user creates an
account and signs in.

## How it works

- Server: `kevoroom/account_sync.py`, stdlib only, self-hostable in
  this repo's server (or behind the existing relay route — the API is
  plain JSON). Store: `KEVOROOM_ACCOUNT_DB` (default
  `account-sync.db`, gitignored via `*.db`).
- Client core: `kevoroom/static/account-sync.js`, WebCrypto, no deps.
  Other apps duplicate this small core as original code.
- `masterKey = PBKDF2-HMAC-SHA256(password, salt, 600000)`, never
  sent. `authProof = SHA-256(masterKey || "anf-auth-v1")`; the server
  stores `scrypt(authProof)`. Salt is 16 random bytes; unknown emails
  get a deterministic fake salt (no enumeration).
- Records: AES-256-GCM under the master key, random 12-byte IV,
  AAD `namespace/recordId`. The server stores ciphertext only —
  verified by inspecting the store in tests.
- Recovery key: 32 random bytes, shown once as grouped base32, wraps
  the master key. Reset (`/reset/prepare` then `/reset`) re-wraps and
  the client re-encrypts every namespace under the new password.
  Lost password + lost recovery key = data unrecoverable, by design,
  and the UI says so.
- Passkeys: WebAuthn ES256 registration (fmt `none` or self-attested
  `packed`) and assertion verified server-side in pure Python;
  anything unverifiable is refused, never faked. A passkey signs in
  but cannot decrypt — password or recovery key still unlocks data
  (no PRF key material yet). Set `KEVOROOM_RP_ID` /
  `KEVOROOM_RP_ORIGIN` for a non-localhost deployment.

## API

- `POST /api/account/register|salt|login`
- `POST /api/account/reset` `{email}` -> `{salt, wrappedKey}` (fakes
  for unknown emails), then `{email, oldAuthProof, salt, authProof,
  wrappedKey}` completes it; `reset/prepare` + recovery-proof reset
  also work. Password reset changes the master key: each app
  re-encrypts its own namespace and warns that other apps stay under
  the old key until reset there.
- `POST /api/account/passkey/register/options|verify`,
  `POST /api/account/passkey/login/options|verify`
- `GET /api/account/devices`, `POST /api/account/devices/{id}/revoke`,
  `POST /api/account/signout-everywhere`
- `GET /api/account/export` (ciphertext + metadata),
  `DELETE /api/account` (password proof, wipes all)
- `GET|PUT /api/sync/{anf,books,spanish,kevoroom}` — records
  `{id, vv, updatedAt, tombstone, iv, ciphertext}`

Merge rule (client and server identical): version-vector dominance
wins; concurrent edits resolve last-writer-wins on `updatedAt`, tie to
the larger deviceId key in the version vector, then ciphertext; the
loser is named (and carried) in a receipt — no silent loss. Records
have no deviceId field. Wire encoding is base64url (standard base64
accepted and canonicalised); record ids may contain `:` (e.g.
`store:<key>`); records up to ~2 MiB. Clients take a user-entered
server address (https, http only for localhost); cross-origin app
origins must be in `KEVOROOM_ALLOWED_ORIGINS`. Tombstones propagate and are retained 90 days. Sessions are
random 32-byte tokens, SHA-256 hashed at rest, 30-day expiry,
per-device and revocable.

KevoRoom syncs identity profile + rooms membership. Other namespaces
are ready for their apps: books (library metadata/progress/notes/
bookmarks; book files only per-book opt-in), spanish (progress/
journal/saved words/settings), anf (notes/settings/tasks/model
choices; model files never).
