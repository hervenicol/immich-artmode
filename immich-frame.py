#!/home/herve/.local/share/frame-art/venv/bin/python
"""Shows today's Immich memories in the Art Mode of the Samsung The Frame TV.

Run from cron every hour; the work is done once a day, as soon as the TV is reachable.
Uploads up to MAX_PHOTOS images, marks them as favourites and rotates the favourites
category every ROTATION_MINUTES. The previous day's uploads are deleted from the TV.
Photos uploaded by hand are never touched.

Config: ~/.config/frame-art.env (IMMICH_API_KEY=...).
State:  ~/.local/share/frame-art/state.json (date and content ids of the last upload).
Usage:  immich-frame.py [--force] [--dry-run]
"""
import io
import json
import logging
import os
import sys
import urllib.request
import warnings
from datetime import date
from itertools import chain, zip_longest

from PIL import Image, ImageOps
from samsungtvws import SamsungTVWS

TV_HOST = "192.168.0.248"
IMMICH_URL = "http://127.0.0.1:2283/api"
MAX_PHOTOS = 10
ROTATION_MINUTES = 3
MATTE = "shadowbox_black"
PORTRAIT_MATTE = "shadowbox_polar"
FAVOURITES = "MY-C0004"
SIZE = (3840, 2160)
STATE = os.path.expanduser("~/.local/share/frame-art/state.json")
ENV = os.path.expanduser("~/.config/frame-art.env")

log = logging.getLogger("immich-frame")
# The TV uses a self-signed certificate
warnings.filterwarnings("ignore", message="Unverified HTTPS request")


def immich(path, raw=False):
    req = urllib.request.Request(IMMICH_URL + path, headers={"x-api-key": API_KEY})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    return data if raw else json.loads(data)


def pick_assets(today):
    """Up to MAX_PHOTOS image ids from today's memories, taken in turn from each memory."""
    memories = immich(f"/memories?for={today}")
    per_memory = [[a["id"] for a in m["assets"] if a["type"] == "IMAGE"] for m in memories]
    ids = [i for i in chain.from_iterable(zip_longest(*per_memory)) if i]
    return list(dict.fromkeys(ids))[:MAX_PHOTOS]


def photo(asset_id):
    """JPEG bytes that fit in 4K, with EXIF rotation applied. Falls back to the preview
    for originals Pillow can't read (HEIC, RAW)."""
    try:
        img = Image.open(io.BytesIO(immich(f"/assets/{asset_id}/original", raw=True)))
        img.load()
    except Exception:
        img = Image.open(io.BytesIO(immich(f"/assets/{asset_id}/thumbnail?size=preview", raw=True)))
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail(SIZE, Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()


def load_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"date": None, "content_ids": []}


def save_state(state):
    with open(STATE + ".tmp", "w") as f:
        json.dump(state, f)
    os.replace(STATE + ".tmp", STATE)


def main():
    force = "--force" in sys.argv
    dry_run = "--dry-run" in sys.argv
    today = date.today().isoformat()
    state = load_state()
    if state["date"] == today and not force:
        return

    ids = pick_assets(today)
    log.info("%d photo(s) in today's memories", len(ids))
    if dry_run:
        for i in ids:
            log.info("would upload %s (%d KB)", i, len(photo(i)) // 1024)
        return

    art = SamsungTVWS(host=TV_HOST, port=8002, name="rvsrv", timeout=30).art()
    try:
        art.get_artmode()
    except Exception as e:
        log.info("TV not reachable (%s), retrying next run", e)
        return

    uploaded = []
    old = state["content_ids"]
    for i in ids:
        content_id = art.upload(photo(i), file_type="JPEG", matte=MATTE, portrait_matte=PORTRAIT_MATTE)
        uploaded.append(content_id)
        # Recorded right away: if the run stops here, the next run deletes it
        save_state({"date": state["date"], "content_ids": old + uploaded})
        art.set_favourite(content_id, "on")
    log.info("uploaded %d photo(s): %s", len(uploaded), " ".join(uploaded))

    old = [c for c in old if c not in uploaded]
    if old:
        art.delete_list(old)
        log.info("deleted %d photo(s) from the previous run", len(old))
    save_state({"date": today, "content_ids": uploaded})

    if uploaded:
        art.select_image(uploaded[0], category=FAVOURITES, show=False)
        art.set_auto_rotation_status(duration=ROTATION_MINUTES, type=True, category_id=FAVOURITES)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%F %T")
    with open(ENV) as f:
        API_KEY = dict(l.strip().split("=", 1) for l in f if "=" in l)["IMMICH_API_KEY"]
    main()
