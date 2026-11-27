# VoicePad

A digital take on a 5-key AI voice pad: five programmable keys, hold one and speak.
The web app is in `web/` (plain HTML/JS, no build). The Android app in `android/`
bundles the same files in a WebView and adds native speech recognition.

| Key action | What it does |
| --- | --- |
| Dictate | Hold and speak; the text is copied to the clipboard |
| Meeting notes | Tap to start, tap to stop; Claude turns the transcript into notes |
| Translate / Rewrite | Hold and speak; Claude translates or polishes it |
| AI agent | Hold and speak; opens ChatGPT / Claude / Grok with your words as the prompt (Gemini: words are copied) |
| App | Tap to open a URL (on Android, opens the installed app when it handles that link) |

Presets: Everyday, Sales, Designers, Creators, Students, Project Managers. Tap ✎ on a key to change it.
Notes, Translate and Rewrite need an Anthropic API key (⚙ Settings). It's stored only on the device.

## Web
Serve `web/` over https or localhost (speech needs a secure context), e.g. `npx serve voicepad/web`.
Speech recognition works in Chrome, Edge and Safari, not Firefox. Installable as a PWA.

## Android
Needs the Android SDK (set `sdk.dir` in `android/local.properties` or `ANDROID_HOME`).

    cd voicepad/android && ./gradlew assembleDebug   # → app/build/outputs/apk/debug/app-debug.apk

Speech uses the device's speech service (Google app on most phones).

## Test
`node voicepad/test.js` runs the web app in Chromium with mocked speech and API.
