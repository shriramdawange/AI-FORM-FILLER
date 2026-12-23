#!/usr/bin/env python3
"""Timestamped backup of the local SQLite database.

Usage:  python scripts/backup.py [--keep 14]
Copies founder-os/backend/founder_os.db (or $FOUNDER_DB_PATH) into
founder-os/backups/ and prunes older backups. For Supabase stores use the
app's Export (Settings -> Export all data) instead.

Cron example (daily 03:00):  0 3 * * *  cd /path/to/founder-os && python3 scripts/backup.py
"""
import argparse
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", type=int, default=14, help="backups to keep")
    args = ap.parse_args()

    import config

    src = Path(config.DB_PATH)
    if config.SUPABASE_URL and config.SUPABASE_SECRET_KEY:
        print("Supabase store detected - use Settings -> Export all data (JSON) instead.")
        return 1
    if not src.exists():
        print(f"No database at {src} yet - start the app once first.")
        return 1

    dest_dir = ROOT / "backups"
    dest_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = dest_dir / f"founder-os-{stamp}.db"
    shutil.copy2(src, dest)
    print(f"Backup written: {dest} ({dest.stat().st_size:,} bytes)")

    backups = sorted(dest_dir.glob("founder-os-*.db"))
    for old in backups[:-args.keep] if args.keep > 0 else []:
        old.unlink()
        print(f"Pruned old backup: {old.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
