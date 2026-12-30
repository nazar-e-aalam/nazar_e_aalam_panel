# External credentials & services (required before production)

Nothing here can be created by the code; the server refuses to start in production when they are unsafe
(`config.validate()`).

| Need                          | Where                                                                                                                                              | Env                                                                                                     |
| ----------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------- |
| Firebase project              | Firebase console → Project settings                                                                                                                | `FIREBASE_PROJECT_ID`, `FIREBASE_PROJECT_NUMBER`                                                        |
| FCM sending                   | Service account JSON (role _Firebase Cloud Messaging Admin_), file readable only by the app user                                                   | `FIREBASE_CREDENTIALS_FILE`                                                                             |
| Signing-cert hints (optional) | Add the SHA-256 of each signing cert (Play app-signing, GitHub APK, debug) to the env vars; used only as an advisory comparison in the admin panel | `PLAY_STORE_CERT_SHA256`, `GITHUB_APK_CERT_SHA256`, `DEV_CERT_SHA256`                                   |
| R2 backups                    | **Separate bucket/token** from content, scoped to that bucket                                                                                      | `R2_ACCOUNT_ID`, `R2_BACKUP_BUCKET`, `R2_BACKUP_ACCESS_KEY_ID`, `R2_BACKUP_ACCESS_KEY`, `BACKUP_PREFIX` |
| Backup encryption             | any long random string; **store it offline too**                                                                                                   | `BACKUP_ENCRYPTION_KEY`                                                                                 |
| Email (admin OTP)             | SMTP settings already used by login OTP                                                                                                            | existing `SMTP_*`                                                                                       |
| Reverse proxy                 | list proxy IPs so `X-Forwarded-For` is trusted only from them                                                                                      | `TRUSTED_PROXIES`                                                                                       |

Production guards: `JWT_SECRET_KEY` ≥ 32 chars, non-default admin password, no `*` in CORS, `ENABLE_DEV_FULL_RESET=false`,
no `dev` reset flag. Certificate SHA-256s are advisory and never gate access.

## Scheduling weekly backups

```
sudo cp systemd/nea-backup.service systemd/nea-backup.timer /etc/systemd/system/   # edit paths/user first
sudo systemctl daemon-reload && sudo systemctl enable --now nea-backup.timer
```

The timer runs `python -m tools.backup_scheduler run-if-due` every 10 minutes; the schedule itself (day/time/retention)
is edited in the panel (Backup → Schedule). A DB lock prevents overlapping runs.

## CLI restore / migration

`python -m tools.restore_backup --file nea-….tar.gz[.enc] --dry-run`, then again with `--yes`. See the checklist in the panel
(Backup → Restore & migration).

## Clean initialisation

```
pip install -r requirements.txt
python seed.py --validate        # check datasets
python seed.py --dry-run         # show what would be inserted
python seed.py                   # create tables, roles/permissions, bootstrap admin, settings, content (missing rows only)
```

The bootstrap admin password is generated and printed once unless `INITIAL_ADMIN_PASSWORD` is set (never the default in production).
