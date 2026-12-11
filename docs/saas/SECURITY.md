# Security notes (web service)

This describes what is implemented and tested, and the known gaps. It is not a certification, and the
existence of this document does not make the service compliant with any regulation.

## Implemented

| Area | Implementation | Tested |
|---|---|---|
| Passwords | Argon2 (pwdlib); 12–128 characters; must not contain the email name | yes |
| Sessions | Random tokens stored server-side (revocable), HttpOnly SameSite=Lax cookie, `Secure` required in production, 8 h lifetime | yes |
| Email verification | Required before sign-in and before any organisation access | yes |
| Password reset | Single-use token; all sessions revoked on reset; the response does not reveal whether an account exists | yes |
| CSRF | Cookie-authenticated unsafe requests must send `X-CSRF-Protection: 1` (cannot be sent cross-site without CORS) | yes |
| Tenant isolation | Every query filters by the caller's organisation; other organisations' IDs return 404; per-workspace DuckDB files | yes (with a mutation check) |
| Roles | owner > admin > analyst > viewer; admins cannot change owners; the last owner cannot leave | yes |
| API keys | `sk_<prefix>_<secret>`, only a SHA-256 hash stored, constant-time comparison, organisation-bound, revocable; keys can never manage members, keys, billing or the organisation | yes |
| Audit log | Append-only table without foreign keys (survives organisation and user deletion); records sign-ins, failed sign-ins, membership, key, workspace, mapping, upload and export events | yes |
| Rate limiting | Per IP on auth endpoints, per email on sign-in, per user or key on the API | yes |
| Uploads | Size limit, extension allow-list, sanitised file names, path-confined storage, originals stored read-only, parsed as data only (no macros or formulas executed) | yes |
| CSV export | Cells starting with `= + - @` are prefixed with `'` (spreadsheet formula injection) | yes |
| Headers | nosniff, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` on the API, HSTS when cookies are secure | yes |
| Secrets | None in the repository; settings refuse a short secret key and insecure production settings | yes |
| Dependencies | `pip-audit` and `npm audit` in CI | CI |

## Known gaps

- **Rate limits are kept in memory per process.** They only hold with a single API process. Before
  running several processes, move them to a shared store such as Redis.
- **Proxy trust.** `APP_TRUSTED_PROXY=true` trusts `X-Forwarded-For` from the immediate client. Only set
  it when the API is reachable solely through the web proxy or load balancer.
- **Account security.** No MFA, no SSO, no account lockout notifications, and no email-change flow.
- **Not independently tested.** No penetration test or third-party review has been done.
- **Data at rest** is not encrypted by the application. Rely on encrypted disks or volumes where deployed.
- **Backups** of PostgreSQL and the tenant data volume are not automated yet, and restore has not been
  rehearsed.
- **Not yet assessed for GDPR or other regulations.** The deletion and retention features support data
  protection obligations, but the service has not been assessed against any regulation.
