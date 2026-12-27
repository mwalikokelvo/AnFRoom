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

Confirmed interop contract (all four app clients driven against this
server over HTTP, Dec 27): wire encoding is base64url canonical
(standard base64 accepted and canonicalised); `authProof` /
`recoveryProof` are SHA-256 hex (`anf-auth-v1` / `anf-recovery-v1`
labels); recovery wrap AAD is `anf-recovery-v1`; `wrappedKey` may be
`{iv, ciphertext}` or the opaque JSON string
`{"v":1,"iv":...,"ciphertext":...}` and is always returned as the
object; records may carry `deviceId` (last writer), which is stored,
returned, and breaks concurrent ties (fallback: largest vv key, then
ciphertext — identical on server and every client); record ids may
contain `:` (e.g. `store:<key>`, `note:<id>`, `book:<id>`); records
up to ~2 MiB. Clients take a user-entered server address (https,
http only for localhost); cross-origin app origins must be in
`KEVOROOM_ALLOWED_ORIGINS`.

- `POST /api/account/register` `{email, salt, authProof,
  recoveryProof, wrappedKey, deviceName}` -> `{token, deviceId}`
  (recoveryProof optional for older clients, but every current client
  sends it; without it recovery-proof reset cannot verify).
- `POST /api/account/salt` `{email}` -> `{salt}` (deterministic fake
  for unknown emails).
- `POST /api/account/login` `{email, authProof, deviceName}` ->
  `{token, deviceId, wrappedKey}`.
- Password reset, three client shapes, one endpoint
  `POST /api/account/reset`:
  - Spanish: `{email}` -> `{salt, wrappedKey}` (fakes for unknown
    emails), then `{email, oldAuthProof, recoveryProof, salt,
    authProof, wrappedKey, deviceName}` commits.
  - AnF/Books: `{email, recoveryProof, deviceName}` ->
    `{token, deviceId, salt, wrappedKey}` (wrong proof or unknown
    email: generic 401, no session), client re-encrypts every
    namespace, then `{email, recoveryProof, salt, authProof,
    wrappedKey, deviceName}` commits.
  - KevoRoom: `POST /api/account/reset/prepare`
    `{email, recoveryProof}` -> `{salt, wrappedKey, records}` (all
    namespaces, nothing changed), then reset with
    `{email, recoveryProof, newSalt, newAuthProof, newRecoveryProof,
    wrappedKey, deviceName}` commits.
  Every commit revokes all old sessions/devices and issues one fresh
  session. Reset changes the master key: each app re-encrypts its own
  namespace (AnF/Books re-encrypt all four) and warns that other apps
  stay under the old key until reset there.
- `POST /api/account/passkey/register/options|verify`,
  `POST /api/account/passkey/login/options|verify` — options are flat
  WebAuthn JSON (base64url challenge/ids) plus `challengeId`; verify
  accepts a flat body, `{credential: {...}}`, with or without
  `challengeId`/`credentialId`.
- `GET /api/account/devices` -> `{devices: [{id, name, created,
  lastSeen, revoked, current}]}`,
  `POST /api/account/devices/{id}/revoke`,
  `POST /api/account/signout-everywhere`
- `GET /api/account/export` (ciphertext + metadata),
  `DELETE /api/account` `{authProof}` (wipes all)
- `GET|PUT /api/sync/{anf,books,spanish,kevoroom}` — records
  `{id, vv, updatedAt, tombstone, deviceId?, iv, ciphertext}`;
  PUT returns `{records, receipts}` with the loser carried in each
  receipt. Tombstones propagate and are retained 90 days. Sessions
  are random 32-byte tokens, SHA-256 hashed at rest, 30-day expiry,
  per-device and revocable.

KevoRoom syncs identity profile + rooms membership. Other namespaces
are ready for their apps: books (library metadata/progress/notes/
bookmarks; book files only per-book opt-in), spanish (progress/
journal/saved words/settings), anf (notes/settings/tasks/model
choices; model files never).
