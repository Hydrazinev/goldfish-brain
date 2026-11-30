"""AppleScript snippets for talking to the Netflix tab in Google Chrome.

They search ALL windows for a Netflix watch tab (never `front window` — the
owner's detection broke when another Chrome window was in front) and never
launch Chrome."""
from __future__ import annotations

from typing import Optional
from urllib.parse import urlsplit

NETFLIX_URL_FRAGMENT = "netflix.com/watch"

# Bounds and the native window title bind Chrome's verified tab to a capture window.
# Chrome's AppleScript id is a session id, NOT a CGWindowNumber.
FOREGROUND_WINDOW_SCRIPT = '''if application "Google Chrome" is running then
    tell application "Google Chrome"
        if (count of windows) > 0 then
            set w to front window
            set t to active tab of w
            set b to bounds of w
            return (id of w as text) & "|||" & (URL of t) & "|||" & (name of w) & "|||" & (item 1 of b as text) & "|||" & (item 2 of b as text) & "|||" & (item 3 of b as text) & "|||" & (item 4 of b as text)
        end if
    end tell
end if
return ""'''


def parse_capture_window(raw):
    try:
        identity, url, title, left, top, right, bottom = raw.strip().split('|||')
        parts = urlsplit(url)
        if (parts.scheme != 'https' or parts.hostname not in ('netflix.com', 'www.netflix.com')
                or not parts.path.startswith('/watch/') or not parts.path[7:]
                or parts.username or parts.password or parts.port not in (None, 443) or not title):
            return None
        box = tuple(float(v) for v in (left, top, right, bottom))
        if not (box[2] > box[0] and box[3] > box[1]): return None
        return (identity, url, title, box)
    except (ValueError, AttributeError):
        return None

# fraction of the episode played so far, '' if there is no video yet
PROGRESS_JS = ("(function(){var v=document.querySelector('video');"
               "return (v&&v.duration)?String(v.currentTime/v.duration):'';})()")


def escape_js(js: str) -> str:
    return js.replace("\\", "\\\\").replace('"', '\\"')


def js_action(js: str) -> str:
    """Run `js` in the found tab (variable `t`) and return its result."""
    return f'return execute t javascript "{escape_js(js)}"'


def find_netflix_tab_script(action: str) -> str:
    """AppleScript: run `action` (it may use `t`, the tab) for the first window
    whose active tab is a Netflix watch page; returns "" when there is none."""
    return f'''if application "Google Chrome" is running then
    tell application "Google Chrome"
        repeat with w in windows
            try
                set t to active tab of w
                if (URL of t) contains "{NETFLIX_URL_FRAGMENT}" then
                    {action}
                end if
            end try
        end repeat
    end tell
end if
return ""'''


TAB_INFO_ACTION = 'return (URL of t) & "|||" & (title of t)'


def parse_progress(raw: str) -> Optional[float]:
    try:
        v = float((raw or "").strip())
    except ValueError:
        return None
    return v if 0.0 <= v <= 1.0 else None
