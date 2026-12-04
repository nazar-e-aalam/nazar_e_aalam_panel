# Flutter ⇄ backend device API contract

Base path `/device`. All success responses: `{"success":true,"data":{…}}`. Errors:
`{"success":false,"detail":"…","error":{"code":"…","message":"…","retryable":bool,"details":{},"request_id":"…"}}`.
The Flutter app is **not** modified by this change; this document is what the app must call.

## Flow
1. Sign in with **Firebase Anonymous Auth** (project `nazar-e-aalam-testing-61e32`). Get the Firebase ID token.
2. `POST /device/challenge` — `Authorization: Bearer <firebase id token>`, body `{"platform":"android|ios"}`
   → `{challenge, expires_in}`. The challenge is single-use and bound to your Firebase UID.
3. Obtain attestation bound to that challenge:
   * Android: Play Integrity **standard request**, `requestHash` = `challenge` → `integrity_token`.
   * iOS: Firebase App Check token (App Attest/DeviceCheck) → `app_check_token`.
4. `POST /device/register` — `Authorization: Bearer <firebase id token>`:
```json
{ "installation_uuid": "<stable random id stored on device, 16-64 chars [A-Za-z0-9._-]>",
  "platform": "android", "release_channel": "play|github|dev|app_store",
  "challenge": "<from step 2>", "integrity_token": "…", "app_check_token": null,
  "device": {"manufacturer":"","brand":"","model":"","name":"","os_name":"","os_version":"","sdk_int":0,"cpu_arch":"",
             "screen":{"width":0,"height":0,"density":0}},
  "app": {"version":"1.4.0","build_number":"40"}, "locale":"en-IN", "timezone":"Asia/Kolkata", "fcm_token":"…" }
```
   → `{device_id, user_id, access_token, refresh_token, token_type:"Bearer", expires_in, refresh_expires_at, is_new_device, integrity_verified, integrity_refresh_after}`
   Registration is **idempotent**: calling again for the same Firebase UID + installation returns the same `device_id`
   with fresh tokens (previous session of that installation is revoked). `409 device_identity_conflict` if the UID and
   installation belong to different devices.
5. Use `Authorization: Bearer <access_token>` on every app endpoint. Access tokens live `DEVICE_ACCESS_TTL_MINUTES` (15).
6. `POST /device/refresh` `{refresh_token}` → new pair. **Refresh tokens rotate**: always store the newest one.
   Re-using an old refresh token revokes the whole session family (`refresh_token_reused`) — re-register.
   Refresh tokens are eligible for 5 years (`DEVICE_REFRESH_TTL_DAYS=1825`) but `integrity_refresh_after` (default every
   `INTEGRITY_REFRESH_DAYS`) may force `403 integrity_refresh_required` → repeat steps 2–4.
7. `PUT /device/fcm-token` `{fcm_token}` (device token) when FCM rotates. `GET /device/status`, `POST /device/logout`.

## Error codes the app should handle
| code | HTTP | app behaviour |
|---|---|---|
| `firebase_token_expired` / `_invalid` | 401 | refresh Firebase token, retry once |
| `firebase_verification_unavailable` | 503 retryable | back off and retry |
| `integrity_token_required` / `integrity_verdict_failed` / `integrity_replay` | 400/403 | new challenge; if it keeps failing show "install from Play Store" |
| `release_channel_not_allowed` | 403 | channel not enabled on this server |
| `device_identity_conflict` | 409 | clear local installation id, register again |
| `device_revoked` | 403 | stop retrying; show support contact |
| `access_token_expired` | 401 | call `/device/refresh` |
| `refresh_token_expired` / `_invalid` / `_reused` / `session_revoked` | 401 | full re-registration |
| `integrity_refresh_required` | 403 | repeat challenge → register |
| `rate_limited` | 429 | honour `Retry-After` |

Push notification payloads contain only ids (`type`, `event`, `ticket_id`) — never message text. Fetch details over the API.
