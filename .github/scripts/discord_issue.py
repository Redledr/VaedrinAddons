#!/usr/bin/env python3
"""Post VaedrinAddons tracker issue activity to Discord (#github-activity).

Reads the GitHub Actions event JSON and posts one embed per issue event
(opened / closed / reopened) or issue comment, in the same family style
as the release announcer. The webhook URL comes from the
DISCORD_WEBHOOK_GITHUB repo secret; unset means skip with a warning.
Use --dry-run to preview the payload without sending anything.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

COLORS = {
    "opened": 0x66D9A0,
    "reopened": 0xF0B232,
    "closed": 0xA371F7,
    "comment": 0x58A6FF,
}


def clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) > limit:
        return text[: limit - 1].rstrip() + "…"
    return text


def excerpt(text: str, limit: int = 800) -> str:
    # GitHub form bodies arrive as markdown with ### section headers.
    # Flattening those onto one line would make Discord render the whole
    # description as one giant heading, so turn headers into bold lines
    # and keep the line structure instead.
    out: list[str] = []
    for raw in (text or "").splitlines():
        line = raw.strip()
        if line.startswith("#"):
            line = f"**{line.lstrip('#').strip()}**"
        if line or (out and out[-1]):
            out.append(line)
    while out and not out[-1]:
        out.pop()
    return clip("\n".join(out), limit)


def build_embed(event: dict) -> dict | None:
    action = event.get("action", "")
    issue = event.get("issue") or {}
    number = issue.get("number", "?")
    title = issue.get("title", "Untitled")
    url = issue.get("html_url", "")
    embed = {"color": COLORS.get(action, 0x66D9A0), "footer": {"text": "VaedrinAddons tracker"}}

    if "issue" in event and action in ("opened", "closed", "reopened"):
        verb = {"opened": "New issue", "closed": "Closed issue",
                "reopened": "Reopened issue"}[action]
        embed["title"] = clip(f"{verb} #{number}: {title}", 256)
        body = excerpt(issue.get("body") or "")
        if body:
            embed["description"] = body
        embed["fields"] = [
            {"name": "Author", "inline": True, "value": (issue.get("user") or {}).get("login", "?")},
            {"name": "State", "inline": True, "value": issue.get("state", "?")},
        ]
    elif action == "created" and event.get("comment"):
        comment = event["comment"]
        embed["title"] = clip(f"Comment on #{number}: {title}", 256)
        embed["color"] = COLORS["comment"]
        body = excerpt(comment.get("body") or "")
        if body:
            embed["description"] = body
        embed["fields"] = [
            {"name": "Comment by", "inline": True, "value": (comment.get("user") or {}).get("login", "?")},
        ]
        url = comment.get("html_url", url)
    else:
        return None

    if url:
        embed["url"] = url
    return embed


def post(url: str, embed: dict, dry_run: bool) -> None:
    payload = json.dumps(
        {"embeds": [embed], "allowed_mentions": {"parse": []}}).encode()
    if dry_run:
        print(json.dumps({"embeds": [embed]}, indent=2))
        return
    for attempt in (1, 2):
        req = urllib.request.Request(
            url, data=payload,
            headers={"Content-Type": "application/json",
                     "User-Agent": "Vaedrin-ReleaseAnnouncer/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                resp.read()
            print(f"posted: {embed.get('title')}")
            return
        except urllib.error.HTTPError as e:
            body = e.read()[:300]
            if e.code == 429 and attempt == 1:
                try:
                    wait = float(e.headers.get("Retry-After", "5"))
                except (TypeError, ValueError):
                    wait = 5.0
                print(f"rate limited, retrying in {wait:g}s")
                time.sleep(min(wait, 30))
                continue
            print(f"HTTP {e.code} {body!r}", file=sys.stderr)
            raise SystemExit(1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--event", default=os.environ.get("EVENT_PATH", ""),
                        help="Path to the GitHub event JSON (default: EVENT_PATH env)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print the payload without sending anything")
    args = parser.parse_args()

    if not args.event:
        raise SystemExit("No event JSON given (--event or EVENT_PATH)")
    event = json.loads(Path(args.event).read_text(encoding="utf-8"))
    embed = build_embed(event)
    if embed is None:
        print(f"No embed for action {event.get('action')!r}; nothing to post.")
        return 0

    hook = os.environ.get("DISCORD_WEBHOOK_GITHUB", "")
    if not hook and not args.dry_run:
        print("DISCORD_WEBHOOK_GITHUB not set; skipping Discord post.")
        return 0
    post(hook, embed, args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
