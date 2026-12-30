# Flutter ⇄ backend device API contract

Base path `/device`. Success: `{"success":true,"data":{…}}`. Errors:
`{"success":false,"detail":"…","error":{"code":"…","message":"…","retryable":bool,"details":{},"request_id":"…"}}`.

There is **no hardware attestation** (no Play Integrity, no Firebase App Check, no challenge step). Identity is a
Firebase **anonymous** ID token + a stable installation UUID; the backend then issues its own JWT session.
The same flow serves debug, profile, release, GitHub APK, Play Store and iOS builds.

## Flow

1. Sign in with **Firebase Anonymous Auth** (project `nazar-e-aalam-testing-61e32`) and get the ID token.
2. `POST /device/register` — header `Authorization: Bearer <firebase id token>`. One call, no prior challenge.
3. Use `Authorization: Bearer <access_token>` on every app endpoint (15 min lifetime).
4. `POST /device/refresh` `{refresh_token}` → new pair. Refresh tokens **rotate**: always store the newest one.
   Re-using an old one revokes the whole session family (`refresh_token_reused`) → register again.
5. FCM is optional: `PUT`/`DELETE /device/fcm-token` any time. `GET /device/status`, `POST /device/logout`.

## POST /device/register

```json
{
  "installation_uuid": "3f9c1a52-7b0e-4d8a-9a41-2c5e8d7b6f10",
  "platform": "android",
  "release_channel": "play_store",
  "device": {
    "manufacturer": "Google",
    "brand": "google",
    "model": "Pixel 8",
    "name": "husky",
    "os_name": "Android",
    "os_version": "15",
    "sdk_int": 35,
    "cpu_arch": "arm64-v8a",
    "screen": { "width": 1080, "height": 2400, "density": 2.625 }
  },
  "app": {
    "version": "1.4.0",
    "build_number": "40",
    "signing_cert_sha256": ["AB:CD:…"],
    "build_mode": "release"
  },
  "locale": "en-IN",
  "timezone": "Asia/Kolkata",
  "fcm_token": "optional-device-token"
}
```

- `installation_uuid`: 16–64 chars `[A-Za-z0-9._-]`, generated once and kept on the device.
- `release_channel`: `play_store` | `github_apk` | `dev` | `app_store`. Use `dev` for debug/profile, `app_store` for iOS.
- `app.signing_cert_sha256` (optional, Android): SHA-256 of the APK signing certificate, hex (colons ok) or base64;
  a string or a list. **Advisory only** — the app reports it itself, so the server treats it as a hint for the admin
  panel and never as proof. It cannot block, allow or alter registration, refresh or any other call.
- `app.build_mode` (optional): `debug` | `profile` | `release`. Anything else is ignored.
- `fcm_token` (optional): independent of auth. A missing, blank or malformed token never fails registration.
- Unknown fields are ignored, so older builds that still send `integrity_token`, `challenge` or `app_check_token`
  register fine (those fields are discarded).

Response `200`:

```json
{
  "success": true,
  "data": {
    "device_id": "b1d0…",
    "user_id": "42",
    "access_token": "eyJ…",
    "refresh_token": "eyJ…",
    "token_type": "Bearer",
    "expires_in": 900,
    "refresh_expires_at": "2031-12-03T10:15:00Z",
    "is_new_device": true,
    "certificate": { "status": "match", "advisory": true },
    "fcm": { "status": "registered" }
  }
}
```

- `certificate.status`: `match` | `mismatch` | `not_reported` | `unconfigured` | `na` (iOS). Informational; do not branch on it.
- `fcm.status`: `registered` | `unchanged` | `not_provided` | `ignored` (token was malformed) | `failed` (server-side
  error). In every case the session is valid; just retry `PUT /device/fcm-token` later when not `registered`/`unchanged`.
- Registration is **idempotent**: same Firebase UID + installation → same `device_id`, fresh tokens (the previous
  session of that installation is revoked). Existing devices registered before this change keep their identity.

## POST /device/refresh

Request `{"refresh_token":"eyJ…"}` →

```json
{
  "success": true,
  "data": {
    "device_id": "b1d0…",
    "access_token": "eyJ…",
    "refresh_token": "eyJ…",
    "token_type": "Bearer",
    "expires_in": 900,
    "refresh_expires_at": "2031-12-03T10:15:00Z"
  }
}
```

No re-attestation is ever required; `integrity_refresh_after` and `403 integrity_refresh_required` no longer exist.

## PUT /device/fcm-token (Bearer access token)

`{"fcm_token":"…"}` → `{"success":true,"data":{"fcm_status":"valid","updated":true}}` (`422` only if the body is not a
plausible token; the app should just ignore that and carry on).

## DELETE /device/fcm-token (Bearer access token)

→ `{"success":true,"data":{"fcm_status":"none","removed":true}}`

## GET /device/status (Bearer access token)

```json
{
  "success": true,
  "data": {
    "device_id": "b1d0…",
    "revoked": false,
    "fcm_status": "valid",
    "server_time": "2026-12-04T09:00:00Z"
  }
}
```

## POST /device/logout (Bearer access token)

→ `{"success":true,"data":{"sessions_revoked":1}}`

## Error codes the app should handle

| code                                                                                      | HTTP          | app behaviour                                             |
| ----------------------------------------------------------------------------------------- | ------------- | --------------------------------------------------------- |
| `firebase_token_missing` / `_invalid` / `_expired` / `_wrong_project` / `_wrong_provider` | 401           | refresh the Firebase token, retry once                    |
| `firebase_verification_unavailable`                                                       | 503 retryable | back off and retry                                        |
| `device_identity_conflict`                                                                | 409           | clear the local installation id, register again           |
| `device_revoked`                                                                          | 403           | stop retrying; show the support contact                   |
| `access_token_missing` / `_invalid` / `_expired`                                          | 401           | call `/device/refresh`                                    |
| `refresh_token_invalid` / `_expired` / `_reused`, `session_revoked`                       | 401           | full re-registration                                      |
| `rate_limited`                                                                            | 429           | honour `Retry-After`                                      |
| `validation_error`                                                                        | 422           | fix the request (never caused by `fcm_token` on register) |

Removed codes (no longer returned): `integrity_*`, `release_channel_not_allowed`. A removed route, `POST /device/challenge`,
returns plain `404`; old app builds that call it must be updated (see below).

Push payloads contain only ids (`type`, `event`, `ticket_id`) — never message text.

## Flutter-side changes

1. **Delete** the `POST /device/challenge` call and everything around it.
2. **Remove** the Play Integrity plugin/calls and `firebase_app_check` (pubspec, `FirebaseAppCheck.instance.activate`,
   token fetching, iOS App Attest/DeviceCheck capability/entitlement if only used for this). Remove `challenge`,
   `integrity_token`, `app_check_token` from the register body.
3. Registration becomes: Firebase anonymous sign-in → `getIdToken()` → `POST /device/register`.
4. Send `release_channel`: debug/profile → `dev`; Play build → `play_store`; GitHub APK → `github_apk`; iOS → `app_store`
   (e.g. a `--dart-define=CHANNEL=…` per flavor). Optionally send `app.build_mode` from `kReleaseMode`/`kProfileMode`/`kDebugMode`.
5. Optionally send `app.signing_cert_sha256` (a small platform channel reading `PackageInfo.signingInfo`, or a
   package that exposes it). Skip it on iOS. It is a hint only; failing to read it must not stop registration.
6. Treat FCM as optional: call `register` without `fcm_token` if `FirebaseMessaging.getToken()` is slow, denied or throws,
   then call `PUT /device/fcm-token` when a token arrives and on `onTokenRefresh`. Never gate sign-in on notification permission.
7. Delete handling of `integrity_*` and `release_channel_not_allowed`; stop reading `integrity_verified` /
   `integrity_refresh_after` (gone from responses). `/refresh` is now only about rotation.
8. Keep: installation UUID, access-token refresh on 401 `access_token_expired`, newest-refresh-token storage,
   re-register on `refresh_token_reused`/`session_revoked`, `device_revoked` handling.
