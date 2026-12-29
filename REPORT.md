# PRAJNA AI: report

## Architecture
Browser → Render (Flask: page, /config, /chat → AI providers). Browser → Supabase (sign-in and history, protected by Row Level Security). The backend holds no user data and no service-role key. /chat is open so guests can use it.

## Audit findings
| Severity | Issue | Status |
|---|---|---|
| High | Anyone can call /chat and use API credits | Partly fixed: per-address rate limit, which can be spoofed |
| High | No accounts or saved history | Added; needs live testing |
| Medium | No Stop, Regenerate or code formatting | Added |
| Medium | Secret Supabase key could be pasted into config | Secret keys are refused |
| Medium | Stop before the first word does not cancel the provider call on the server | Open |
| Low | Attachments are not stored, only their names | Open |
| Low | History shows the latest 100 chats and 200 messages per chat | Open |

Earlier backend fixes (streaming, timeouts, fallback) are kept.

## Supabase setup
1. Use a new project (the migration stops if a `profiles` table already exists). Run `supabase/001_init.sql` in the SQL editor.
2. Authentication → URL Configuration: set Site URL to your Render URL and add it (and http://localhost:5000) to Redirect URLs.
3. Google: in Google Cloud create an OAuth client (Web). Add the callback URL shown on Supabase's Google provider page. Paste the client ID and secret into Supabase.
4. Email code: in Email Templates, put `{{ .Token }}` in both "Magic Link" and "Confirm signup". Set up custom SMTP, because the built-in mailer is heavily restricted. Set the code expiry there too.

## Render
Build: `pip install -r requirements.txt`. Start: `gunicorn app:app`. Environment: SUPABASE_URL, SUPABASE_ANON_KEY (anon or publishable only), your AI keys and models (see .env.example). No CORS setup is needed, as page and API share one address.

## Testing
- Passed: 8 mocked backend tests; JavaScript syntax check.
- Not tested: Google and email sign-in, SQL and RLS, saving history, live AI providers, gunicorn, any browser or phone layout. Performance was not measured.

## Check after deploying
- Sign in as two accounts: neither sees the other's chats.
- Log out: the list empties. Guest chats vanish on reload.
- Send, Stop, Regenerate, attach, speak, read aloud, rename, pin, delete.
- Test on an Android phone and an iPhone with the keyboard open.
