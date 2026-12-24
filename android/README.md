# iPersona for Android

A native Kotlin / Jetpack Compose app for the iPersona bot on Cloudflare. It talks to the
Worker's `/app/api/v2` (`bot/src/appapi.ts`) with the bot's `ADMIN_TOKEN` as the password.

## What it does

- **People** — all persons with profile photo (or initials), last message, model-server status,
  search. Tap to open.
- **Chat** — one shared history per person: what you said on Telegram shows here and the other
  way round. Replies arrive line by line with typing pauses. Attach photos/videos (picker) or
  share them into iPersona from any app (gallery → Share → iPersona → pick the person). Older
  messages load when you scroll up; the last 300 stay on the phone for offline reading.
  Long-press: copy, or forget (removes it from her memory).
- **Ask** — uncensored questions about the history (`/ask`), answer + dated excerpts + cost.
- **Search** — words or meaning, any spelling, with the surrounding messages.
- **Profile** — change photo, display name, private notes, mood, pause replies, facts she
  remembers (add/remove), export (this chat / all history as text or JSON → share sheet),
  her style card.
- **Costs** — this month: Cloudflare plan, OpenRouter balance and per-question cost, GPU status.

## Build (on the Mac, no cloud)

```bash
bash ipersona/android/build.sh
```

→ `~/ipersona-data/android/iPersona-<version>.apk`, signed with the private key in
`~/ipersona-data/android-signing/` (same key every build, so updates install over the old app).
`bash ipersona/android/build.sh install` also installs it on a phone connected by USB with
USB debugging on. Tools live in `~/ipersona-data/tools` (Java 17, Gradle 8.11.1, Android SDK 35).
`ci/github-workflow.yml` is an optional cloud build (needs the GitHub `workflow` scope).

## Install on the phone

Send the APK to the phone (Drive, Telegram "Saved messages", USB…), tap it, allow
"Install unknown apps" for that app once, install. Sign in with a **pairing code**:

```bash
bash ipersona/bot/pair.sh
```

prints a 6-digit code (valid 10 minutes, once; 8 wrong tries in 10 minutes lock pairing for the
window). Type it in the app. "Use the password instead" takes the ADMIN_TOKEN, with a Paste button.
