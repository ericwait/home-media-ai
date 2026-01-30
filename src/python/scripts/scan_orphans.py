"""
Scan for orphaned files (e.g., sidecars without images) in the photos directory.

Usage:
    python src/python/scripts/scan_orphans.py
"""
import argparse
import logging
from pathlib import Path
import json

from home_media.config import load_config, get_photos_root
from home_media.scanner.directory import _collect_files
from home_media.scanner.grouper import group_files_to_images

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("scan_orphans")

def main():
    parser = argparse.ArgumentParser(description="Scan for orphaned files")
    parser.add_argument("--json", action="store_true", help="Output as JSON")
    args = parser.parse_args()

    config = load_config()
    photos_root = get_photos_root(config)
    
    if not args.json:
        logger.info(f"Scanning {photos_root} for orphans...")

    files = _collect_files(photos_root, recursive=True, include_sidecars=True)
    images = group_files_to_images(files, photos_root)

    orphans = []
    for img in images:
        has_viewable = any(f.format.is_image for f in img.files)
        if not has_viewable:
            orphans.append({
                "base_name": img.base_name,
                "subdirectory": img.subdirectory,
                "files": [str(f.file_path) for f in img.files]
            })

    if args.json:
        print(json.dumps(orphans, indent=2))
    else:
        if not orphans:
            logger.info("No orphans found.")
        else:
            logger.info(f"Found {len(orphans)} orphan groups:")
            for o in orphans:
                print(f"- {o['base_name']}: {o['files']}")

if __name__ == "__main__":
    main()
