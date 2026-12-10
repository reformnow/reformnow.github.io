#!/usr/bin/env python3
"""Sync the blog's TTS audio files to a single Internet Archive item.

Audio is kept out of Git and served from archive.org so that GitHub Pages
does not have to store or serve hundreds of megabytes of MP3 files.

Usage:
    ia configure                        # one-off, stores S3 keys locally
    python tools/ia_audio.py sync       # upload new / changed files
    python tools/ia_audio.py status     # compare local files with the item
    python tools/ia_audio.py url        # print the archive.org URL for a post

CI uses the same command with the IA S3 keys in the environment:
    IA_ACCESS_KEY_ID=... IA_SECRET_ACCESS_KEY=... python tools/ia_audio.py sync

The item identifier can be overridden with --item or IA_AUDIO_ITEM.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

try:
    import internetarchive as ia
except ImportError:  # pragma: no cover - dependency hint for local runs
    sys.exit("Missing dependency: pip install -r tools/requirements-audio.txt")

REPO_ROOT = Path(__file__).resolve().parents[1]
AUDIO_DIR = REPO_ROOT / "assets" / "audio"
DEFAULT_ITEM = os.environ.get("IA_AUDIO_ITEM", "reformnow-audio")


def audio_files() -> list[Path]:
    """Return every MP3 under assets/audio, sorted for deterministic uploads."""
    return sorted(p for p in AUDIO_DIR.rglob("*.mp3") if p.is_file())


def item_metadata() -> dict:
    return {
        "title": "ReformNow Blog Audio",
        "description": (
            "Bilingual (English / Chinese) text-to-speech audio for the posts "
            "at https://reformnow.github.io/. Each file is named after its "
            "post slug and language, e.g. <slug>_en.mp3 and <slug>_zh.mp3."
        ),
        "mediatype": "audio",
        "collection": "opensource_audio",
        "creator": "ReformNow",
        "language": "eng",
        "subject": "theology;Christianity;Reformed;bilingual;text-to-speech",
        "source": "https://reformnow.github.io/",
        "external-identifier": "https://reformnow.github.io/",
    }


def human_size(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} TB"


def cmd_sync(args: argparse.Namespace) -> int:
    files = audio_files()
    if not files:
        # CI checkouts intentionally contain no MP3s: audio is generated only for
        # posts whose text changed. Nothing to upload is a successful no-op.
        print(f"No MP3 files found under {AUDIO_DIR}; nothing to upload.")
        return 0

    total = sum(f.stat().st_size for f in files)
    print(f"{len(files)} files ({human_size(total)}) -> archive.org item '{args.item}'")
    print(f"Archive URL: https://archive.org/download/{args.item}/")

    if args.dry_run:
        for path in files:
            print(f"  would upload {path.relative_to(REPO_ROOT)}")
        return 0

    uploaded = 0
    skipped = 0
    failed: list[tuple[Path, str]] = []

    for index, path in enumerate(files, start=1):
        rel = path.relative_to(REPO_ROOT)
        print(f"[{index}/{len(files)}] {rel}", flush=True)
        try:
            responses = ia.upload(
                args.item,
                files=[str(path)],
                metadata=item_metadata(),
                checksum=not args.force_upload,
                verify=args.verify,
                queue_derive=args.derive,
                retries=args.retries,
                retries_sleep=args.retries_sleep,
                request_kwargs={"timeout": args.timeout},
            )
        except Exception as exc:  # noqa: BLE001 - keep going on per-file errors
            failed.append((path, str(exc)))
            print(f"  FAILED: {exc}", file=sys.stderr)
            continue

        status = responses[0].status_code if responses else None
        if status in (200, 201, 204):
            uploaded += 1
        else:
            # An empty requests.Response means "already there, checksum matched".
            skipped += 1
            print("  up to date")

    print()
    print(f"Done: {uploaded} uploaded, {skipped} up to date, {len(failed)} failed.")
    if failed:
        print("\nFailed files:", file=sys.stderr)
        for path, error in failed:
            print(f"  {path.relative_to(REPO_ROOT)}: {error}", file=sys.stderr)
        return 1
    return 0


def remote_files(item_id: str) -> dict[str, int]:
    item = ia.get_session().get_item(item_id)
    if not item.exists:
        return {}
    files = item.item_metadata.get("files", [])
    return {
        entry.get("name"): int(entry.get("size", 0) or 0)
        for entry in files
        if entry.get("name")
    }


def cmd_status(args: argparse.Namespace) -> int:
    local = {p.name: p.stat().st_size for p in audio_files()}
    remote = remote_files(args.item)
    remote_mp3 = {name: size for name, size in remote.items() if name.endswith(".mp3")}

    print(f"Item:   https://archive.org/details/{args.item}")
    print(f"Local:  {len(local)} MP3 files ({human_size(sum(local.values()))})")
    print(f"Remote: {len(remote_mp3)} MP3 files ({human_size(sum(remote_mp3.values()))})")

    missing = sorted(set(local) - set(remote_mp3))
    extra = sorted(set(remote_mp3) - set(local))
    changed = sorted(
        name for name in set(local) & set(remote_mp3) if local[name] != remote_mp3[name]
    )

    if missing:
        print(f"\nMissing on archive.org ({len(missing)}):")
        for name in missing:
            print(f"  {name}")
    if changed:
        print(f"\nSize differs ({len(changed)}):")
        for name in changed:
            print(f"  {name}")
    if extra:
        print(f"\nOnly on archive.org ({len(extra)}):")
        for name in extra:
            print(f"  {name}")
    if not (missing or changed or extra):
        print("\nLocal and remote MP3 files match.")
    return 0 if not (missing or changed) else 1


def cmd_url(args: argparse.Namespace) -> int:
    if not args.slug:
        print("Provide a post slug, e.g. 2026-02-27-misunderstood-john-3-16", file=sys.stderr)
        return 2
    base = f"https://archive.org/download/{args.item}"
    print(f"{base}/{args.slug}_en.mp3")
    print(f"{base}/{args.slug}_zh.mp3")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--item",
        default=DEFAULT_ITEM,
        help=f"archive.org item identifier (default: {DEFAULT_ITEM})",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    sync = subparsers.add_parser("sync", help="upload new or changed MP3 files")
    sync.add_argument("--dry-run", action="store_true", help="list files without uploading")
    sync.add_argument(
        "--force-upload",
        action="store_true",
        help="upload every file even when the remote checksum matches",
    )
    sync.add_argument(
        "--derive",
        action="store_true",
        help="let archive.org run its derivative tasks after upload (slow)",
    )
    sync.add_argument(
        "--verify",
        action="store_true",
        help="verify the MD5 archive.org received for each upload",
    )
    sync.add_argument("--retries", type=int, default=5, help="retries per file")
    sync.add_argument(
        "--retries-sleep", type=int, default=20, help="seconds between retries"
    )
    sync.add_argument(
        "--timeout", type=int, default=300, help="per-request timeout in seconds"
    )
    sync.set_defaults(func=cmd_sync)

    status = subparsers.add_parser("status", help="compare local files with archive.org")
    status.set_defaults(func=cmd_status)

    url = subparsers.add_parser("url", help="print the archive.org URLs for a post")
    url.add_argument("slug", nargs="?")
    url.set_defaults(func=cmd_url)

    return parser


def main() -> int:
    args = build_parser().parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
