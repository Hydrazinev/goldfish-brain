"""Check that Goldfish Brain can reach Claude with your saved key.

    venv/bin/python scripts/check_claude.py

Sends one tiny text-only request. Never reads or uploads a screenshot.
Costs a fraction of a cent.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import keystore
import llm


def main() -> int:
    key = keystore.get_key("ANTHROPIC_API_KEY", ROOT / ".env")
    if not key:
        print("✗ No Anthropic key found. Add it in Goldfish Brain → Settings (or put "
              "ANTHROPIC_API_KEY=... in .env).")
        return 1
    client = llm.make_client(key)
    print(f"Model: {llm.build_request('x', max_tokens=1)['model']}")

    try:
        text = llm.ask(client, "Reply with the single word OK.", max_tokens=16)
        print(f"✓ Text request works → {text!r}")
    except llm.LLMError as exc:
        print(f"✗ Text request failed: {exc}")
        return 1

    print('Text connection works. No screenshots were read or uploaded; vision was not tested.')
    return 0


if __name__ == "__main__":
    sys.exit(main())
