# Admin panel API contract (authoritative for panel pages)

All endpoints are relative to the server root (`api.get('/admin/devices')`). Auth: admin Bearer token
(handled by `window.api`). Errors: HTTP status + JSON
`{"success":false,"detail":"msg","error":{"code":"machine_code","message":"msg","retryable":false,"details":{}}}`
or FastAPI `{"detail": ...}`. `window.api` throws `Error` with `.status`, `.code` (error.code when present) and
`.details`. 403 with `code:"permission_denied"` carries `details.required_permission`.
Timestamps are ISO-8601 UTC (`...Z`). Lists: `{items,total,skip,limit}`.

## Permissions

devices:read|write|delete|fcm-test|sensitive · support:read|delete · crashes:delete · mysql:read|write|export|maintenance|reset|seed
· backup:read|write|download|delete|restore · audit:read|export · (existing) administrators:_, roles:_, settings:*

## Devices (`/admin/devices`, devices:read)

- `GET /admin/devices/stats` → `{total,active,android,ios,registered_today,recently_active,cert_match,cert_mismatch,revoked,fcm_valid,app_versions:[{value,count}],release_channels:[{value,count}],definitions:{active,recently_active,registered_today}}`
- `GET /admin/devices/filters` → `{app_versions:[],release_channels:[]}`
- `GET /admin/devices?skip&limit(<=200)&search&sort=last_seen|registered|model|platform|app_version|os_version|channel|certificate&order=asc|desc&platform=android|ios&app_version&release_channel&status=active|inactive|revoked&certificate=match|mismatch|not_reported|unconfigured|na&fcm=valid|invalid|none&registered_from&registered_to` → list of Device
- `GET /admin/devices/{id}` → `{device, can_see_sensitive, sessions:[{id,created_at,expires_at,last_ip,user_agent}], tickets:[{id,title,status,category,created_at}], crashes:[{id,exception,version,events,last_at}], notifications:[{kind,status,attempts,error_code,at}], activity:[{id,at,action,result,severity}]}`
- Device = `{id,platform,manufacturer,brand,model,name,os_name,os_version,sdk_int,cpu_arch,app_version,build_number,release_channel,locale,timezone,screen:{width,height,density},status:"active|inactive|revoked",revoked,revoked_at,revoked_reason,registered_at,last_seen_at,certificate:{status:"match|mismatch|not_reported|unconfigured|na|legacy",reported_at,build_mode,reported:[sha256],matched_channel}  /* advisory, client-reported */,fcm:{status:"valid|invalid|none",updated_at,last_error,failure_count,has_token},location:{country,region,city,approximate:true,source},user_id,firebase_uid,installation_uuid,registration_ip,last_ip}` (the last four are masked/null without `devices:sensitive`)
- `POST /admin/devices/{id}/revoke {reason?}` (devices:write) · `POST .../restore` · `POST .../sessions/revoke` → `{ok,...}`
- `POST /admin/devices/{id}/test-notification {title?,body?}` (devices:fcm-test) → `{ok,attempts}`; failure → 409/502 with `error.code:"fcm_send_failed"`
- `POST /admin/devices/{id}/reveal-fcm-token` (devices:sensitive, audited) → `{fcm_token,masked}`
- `DELETE /admin/devices/{id}` body `{confirm:<device id typed exactly>}` (devices:delete)

## Audit (`/admin/audit`, audit:read)

- `GET /admin/audit?skip&limit&search&actor_id&actor_type&action&severity=info|notice|warning|critical&result=success|failure|denied&resource_type&resource_id&date_from&date_to` → `{items:[AuditEvent],total,skip,limit}`; AuditEvent = `{id,created_at,actor_id,actor_type,actor_label,action,resource_type,resource_id,request_id,ip_address,user_agent,result,severity,context,changes,error_code,error_message}`; `changes` = `{field:{from,to}}`.
- `GET /admin/audit/filters` → `{actions:[],resource_types:[],actors:[{id,label}]}`
- `GET /admin/audit/{id}` → AuditEvent
- `GET /admin/audit/export?format=csv|json&<same filters>` (audit:export) → file (use `api.download(path)` helper → Blob)
  Actions use dotted names: `auth.login_success`, `otp.verified`, `device.revoked`, `backup.deleted`, `db.reset_completed` …

## Maintenance (`/admin/maintenance`) — destructive flow

1. `GET /admin/maintenance/operations` → `[{id,label,description,group,permission,destructive,requires_otp,requires_backup,enabled,disabled_reason,scope_schema}]`
   ids: `cleanup.support_tickets` `cleanup.crashes` `cleanup.support_notifications` `cleanup.support_and_crash` `cleanup.expired_otps` `cleanup.expired_sessions` `cleanup.temp` `reset.content` (scope `{tables:[...]}`) `reset.full_dev` `backup.delete_selected` (scope `{filenames:[]}`) `backup.delete_expired` `backup.delete_all` `backup.restore` (scope `{filename}` or `{upload_id}`) `seed.reset_and_reseed`
2. `POST /admin/maintenance/preview {operation,scope}` → `{operation,label,tables:[{table,rows}],total_rows,warnings:[],confirm_phrase,requires_otp,requires_backup,backup:{ok,latest_at,age_hours,required_max_age_hours},preserved:[table names]}`
3. `POST /admin/maintenance/otp {operation,scope}` → `{otp_id,expires_in,resend_after,email_hint}` (429 `otp_cooldown|otp_rate_limited`)
4. `POST /admin/maintenance/execute {operation,scope,otp_id,otp,confirm}` (`confirm` = `confirm_phrase` typed) → `{ok,operation,summary:{...},duration_ms,audit_id}`; `backup.restore` returns `{ok,job_id}` and progress is polled at `GET /admin/backups/jobs/{job_id}`.
   Errors: `otp_incorrect{attempts_left}` `otp_expired` `otp_used` `otp_locked` `confirmation_mismatch` `reauth_required` (401: user must sign in again) `backup_required` `operation_locked` `operation_disabled`
5. `GET /admin/maintenance/status` → `{maintenance_mode,active_operation,dev_full_reset_enabled}`
   Shared UI helper: `NEA_UI.destructive({operation,scope,title,onDone})` (see assets/js/ext/common.js) drives steps 2-4.

## Seeding (mysql:seed)

- `GET /admin/seed/datasets` → `[{key,label,description,expected,present}]`
- `POST /admin/seed/run {only?:[keys],dry_run?:bool}` → `{dry_run,ok,created,updated,skipped,failed,datasets:[{key,created,updated,skipped,failed,errors:[]}],duration_ms}`
- `GET /admin/seed/validate` → `{ok,problems:[],datasets:[{key,expected,present,ok}]}`

## MySQL workspace (`/admin/mysql`)

- `GET /admin/mysql/overview` (mysql:read) → `{database,engine,version,connected,table_count,size_bytes,data_bytes,index_bytes,health:{uptime_seconds,threads_connected,max_connections,slow_queries,innodb_buffer_pool_bytes},tables:[TableSummary]}`
- `GET /admin/mysql/tables` → `[TableSummary]`; TableSummary = `{name,rows,rows_exact:false,data_bytes,index_bytes,engine,protection:"none|readonly|masked|blocked",protection_reason}`
- `GET /admin/mysql/tables/{t}/structure` → `{name,engine,columns:[{name,type,nullable,default,primary_key,auto_increment,unique,hidden,generated}],primary_key:[],foreign_keys:[{name,columns,ref_table,ref_columns,on_delete}],unique_constraints:[{name,columns}],indexes:[{name,columns,unique}],referenced_by:[{table,columns,ref_columns}],protection:{level,reason},create_sql}`
- `GET /admin/mysql/tables/{t}/rows?skip&limit(<=200)&search&sort&order&columns=a,b&f=col:op:value` (repeatable `f`; op in eq,ne,lt,lte,gt,gte,like,null,notnull) → `{columns:[{name,type}],rows:[{...}],total,total_exact,primary_key:[],hidden_columns:[],editable:bool,deletable:bool}`
- `POST /admin/mysql/tables/{t}/rows {values}` (mysql:write) → `{ok,key}`; `PATCH {key,values}` → `{ok,changed:[cols]}`; `DELETE {key}` → `{ok}`; `POST .../rows/bulk-delete {keys:[...],confirm:"DELETE <n> ROWS"}` → `{ok,deleted}`
  `key` = `{pkColumn:value,...}`. Blocked/readonly tables → 403 `table_protected`.
- `GET /admin/mysql/tables/{t}/export?format=csv|json&<same filters/search/columns>` (mysql:export)
- No arbitrary SQL endpoint exists, by design.

## Backups (`/admin/backups`)

- `GET /admin/backups/overview` (backup:read) → `{total,total_bytes,latest:Backup|null,last_success_at,next_scheduled_at,health:"healthy|warning|failing|disabled|empty",health_reason,schedule:{enabled,weekday(0=Mon),hour,minute,timezone,retention_count},storage:{backend:"r2|local",prefix,bucket},recent_failures:[Run],runs:[Run]}`
- `GET /admin/backups` → `{items:[Backup],count,total_bytes}`; Backup=`{filename,kind:"manual|scheduled|migration|pre_restore",created_at,size_bytes,sha256,schema_version,app_version,encrypted,compressed:true,storage:"r2|local|both",tables,rows}`; Run=`{id,kind,status:"running|success|failed",started_at,finished_at,filename,size_bytes,attempt,error,triggered_by}`
- `POST /admin/backups {kind?:"manual"}` (backup:write) → `{job_id}`; `GET /admin/backups/jobs/{job_id}` → `{id,status,progress:0-100,message,filename,error}` ; `POST /admin/backups/migration-export` → `{job_id}`
- `GET /admin/backups/{filename}/manifest` → manifest JSON · `POST /admin/backups/{filename}/verify` → `{ok,checks:[{name,ok,detail}]}` · `GET /admin/backups/{filename}/download` (backup:download; audited) · `DELETE /admin/backups/{filename}` body `{confirm:<filename>}` (backup:delete)
- `PUT /admin/backups/schedule {enabled,weekday,hour,minute,retention_count}` (backup:write)
- `POST /admin/backups/upload` multipart `file` (backup:restore) → `{upload_id,filename,valid,manifest,problems:[]}`
- `POST /admin/backups/restore/preview {filename|upload_id}` → `{compatible,problems,manifest,tables:[{table,current_rows,backup_rows}],replaced_tables:[],preserved_tables:[],warnings:[]}`
- Bulk delete + restore go through `/admin/maintenance/*` (OTP).
- `GET /admin/backups/migration-checklist` → `{markdown}`

## Support / crash cleanup

- `DELETE /admin/support/tickets/{id}?close_github=false` (support:delete) → `{deleted,github:{closed:[],failed:[{number,error}]}}`
- `POST /admin/support/tickets/bulk-delete {ids:[...<=200],close_github?:bool}` · `POST /admin/support/tickets/delete-closed {close_github?:bool}` → `{deleted,github}`
- `POST /admin/support/github/close-issues {numbers:[...]}` (support:integration) → retry closing → `{closed:[],failed:[]}`
- `DELETE /admin/support/crashes/events/{event_id}` · `DELETE /admin/support/crashes/{group_id}` · `POST /admin/support/crashes/bulk-delete {group_ids:[...]}` · `POST /admin/support/crashes/clear-diagnostics {}` (crashes:delete) → `{deleted,...}`
- "Clear ALL" actions use maintenance ops `cleanup.support_tickets`, `cleanup.crashes`, `cleanup.support_and_crash` (OTP). They never touch devices, admins, roles, permissions, content, audit.
