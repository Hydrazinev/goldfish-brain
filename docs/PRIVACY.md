# Privacy boundaries

Face detection and matching run locally. Identify captures the display containing Chrome; other windows can be included. No Identify image is sent to an external model.

## Screenshots on disk

Diagnostic retention is **off by default**. The native shell does not write a screenshot to its log folder. In Settings → Screenshot privacy, you can opt in to retaining the latest Identify image and images attached to “Wrong?” / “Missed someone” feedback. These are complete display captures, stored locally with private file permissions.

Turning retention off, or confirming **Delete debug and feedback screenshots**, disables retention and removes the engine's latest frame, the former native log-folder copy, and feedback images. It preserves text reports, your library, downloaded cast photos, notes and evaluation data. Previously saved images remain until you use this control. New temporary capture files are git-ignored too.

Evaluation remains a separate opt-in corpus with its own acknowledgement, cap and deletion control. It is never read by upload code.

## What can leave the Mac

TMDB receives show searches and requests for cast, artwork and episode information. Anthropic receives episode summaries and character context to generate notes. Ask/React send the question, spoiler-filtered story context, viewing position and captured image only after the privacy acknowledgement.

With window-only sharing enabled (default), native Ask/React and legacy Watch Buddy require Netflix playback in the foremost Chrome window. They verify the HTTPS Netflix watch URL and bind the window's title and bounds to exactly one macOS capture window. Unavailable, ambiguous or changed windows cause the image to be discarded. Browser toolbars and tab titles are included, so use a separate Netflix window when other tab names are private. This protects against accidental window/tab selection; it is not a defence against malicious code already controlling the user session.

Turning window-only sharing off explicitly allows a whole-display upload. That setting does not enable diagnostic screenshot retention.

`scripts/check_claude.py` is text-only: it never reads or uploads a saved screenshot and does not claim to test vision.

## Credentials and local API

Keys use macOS Keychain, with environment/`.env` fallbacks. Deleting a key through Settings clears the running engine's environment copy, blocks fallback use through a persisted disabled-key setting, and cancels active show-setup work. Saving a replacement clears that setting. Deletion does not revoke the credential at its provider or retract already-transmitted requests.

Job details redact API keys, including URL-encoded values and credential query parameters, before storing or exposing diagnostic output.

The engine binds to `127.0.0.1`. All routes reject non-loopback Host headers, foreign/null Origins and cross-site browser requests. Broad CORS access, including wildcard Chrome-extension access, is removed. Native clients without Origin headers still work. This is a same-origin browser boundary, not authentication against other processes on the Mac. Sensitive responses use `Cache-Control: no-store`.

## Repository hygiene

Never commit `.env`, databases, viewing configuration, screenshots, feedback or evaluation data. `.gitignore` covers these files. Avoid pushing backup refs containing earlier private history. A recovery bundle kept in a user-private directory outside the repository cannot be sent by `git push --all`.

## Verification and limits

Privacy regressions use dummy credentials and temporary files. They cover hostile-origin rejection, key deletion and fallback blocking, redaction, screenshot opt-in, scoped deletion and changed-window rejection. The browser test exercises the real Settings form and confirms deletion boundaries using an isolated profile.

Window capture depends on Chrome Automation and Screen Recording permissions. Unit tests cover verification decisions; real Netflix capture still needs a manual smoke test after installation. No audit can prove that previously copied or uploaded data no longer exists elsewhere.
