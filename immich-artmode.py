#!/usr/bin/env python3
"""Shows today's Immich memories in the Art Mode of the Samsung The Frame TV.

Run from cron every 5 minutes, or with --every 300 in a container; the work is done once a
day, as soon as the TV is in Art Mode.
Uploads up to MAX_PHOTOS images, marks them as favourites and rotates the favourites
category every ROTATION_MINUTES. The previous day's uploads are deleted from the TV.
Photos uploaded by hand are never touched.
Each photo gets a caption in the bottom-right corner: month, year and place (Immich city,
else the album folder name). Two portrait photos of the same memory share one image.
Copies of the same photo are skipped. Photos under MIN_LONG_SIDE pixels come last.
When the memories give fewer than MAX_PHOTOS images, photos taken within WEEK_DAYS days
of today's date in earlier years fill the rest.

Config: ~/.config/immich-artmode.env, see immich-artmode.env.example.
State:  STATE_FILE (date and content ids of the last upload).
Settings can also come from environment variables of the same names (Docker).
Usage:  immich-artmode.py [--config FILE] [--force] [--dry-run] [--every SECONDS]
"""
import argparse
import io
import json
import logging
import os
import random
import re
import signal
import socket
import sys
import time
import urllib.request
import warnings
from datetime import date, timedelta
from itertools import chain, zip_longest

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
from samsungtvws import SamsungTVWS

CONFIG = "~/.config/immich-artmode.env"
# Settings read from the config file, with their default. None: required.
# immich-artmode.env.example explains each one.
SETTINGS = {
    "IMMICH_URL": None,
    "IMMICH_API_KEY": None,
    "TV_HOST": None,
    "TV_CLIENT_NAME": "immich-artmode",
    "TV_RESOLUTION": "3840x2160",
    "MAX_PHOTOS": "10",
    "ROTATION_MINUTES": "3",
    "MATTE": "shadowbox_black",
    "PORTRAIT_MATTE": "shadowbox_polar",
    "FAVOURITES_CATEGORY": "MY-C0004",
    "MIN_LONG_SIDE": "1500",
    "WEEK_DAYS": "3",
    "FONT": "/usr/share/fonts/truetype/lato/Lato-Medium.ttf",
    "MONTHS": "January,February,March,April,May,June,July,August,September,October,November,December",
    "HOME_COUNTRY": "",
    "PHOTOS_ROOT": "",
    "IGNORED_FOLDERS": "",
    "STATE_FILE": "~/.local/share/immich-artmode/state.json",
}
FIRST_YEAR = 1970
# Folder names that say nothing about the photo: camera folders (DCIM, 100NIKON), dates only
GENERIC_FOLDER = re.compile(r"(?i)^(dcim|\d{3}[a-z_]*|)$")

log = logging.getLogger("immich-artmode")
# The TV uses a self-signed certificate
warnings.filterwarnings("ignore", message="Unverified HTTPS request")


def load_config(path, required=True):
    """Settings from a KEY=VALUE file (# starts a comment line), then from environment
    variables of the same names, as typed globals. Without required, a missing file is
    skipped: the environment can hold every setting (Docker)."""
    values = dict(SETTINGS)
    try:
        with open(os.path.expanduser(path)) as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = (s.strip() for s in line.split("=", 1))
                    if key not in SETTINGS:
                        sys.exit(f"{path}: unknown setting {key}")
                    values[key] = value.strip("\"'")
    except FileNotFoundError:
        if required:
            sys.exit(f"{path}: file not found")
    values.update({k: os.environ[k] for k in SETTINGS if os.environ.get(k)})
    missing = [k for k, v in values.items() if not v and SETTINGS[k] is None]
    if missing:
        sys.exit(f"missing {', '.join(missing)}: set them in {path} or in the environment")
    for key in ("MAX_PHOTOS", "ROTATION_MINUTES", "MIN_LONG_SIDE", "WEEK_DAYS"):
        values[key] = int(values[key])
    values["IMMICH_URL"] = values["IMMICH_URL"].rstrip("/") + "/api"
    values["SIZE"] = tuple(int(n) for n in values.pop("TV_RESOLUTION").split("x"))
    values["MONTHS"] = [m.strip() for m in values["MONTHS"].split(",")]
    if len(values["MONTHS"]) != 12:
        sys.exit(f"{path}: MONTHS needs 12 names")
    values["PHOTOS_ROOT"] = values["PHOTOS_ROOT"].rstrip("/") + "/" if values["PHOTOS_ROOT"] else ""
    values["IGNORED_FOLDERS"] = {folder_key(n) for n in values["IGNORED_FOLDERS"].split(",") if n.strip()}
    values["STATE_FILE"] = os.path.expanduser(values["STATE_FILE"])
    return values


def immich(path, raw=False, body=None):
    headers = {"x-api-key": IMMICH_API_KEY}
    if body is not None:
        body = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(IMMICH_URL + path, data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    return data if raw else json.loads(data)


def same_week(today):
    """Photos taken within WEEK_DAYS days of today's date in earlier years: one shuffled
    list per year, newest year first. The shuffle changes every day."""
    shuffle = random.Random(today.isoformat()).shuffle
    groups = []
    for year in range(today.year - 1, FIRST_YEAR - 1, -1):
        try:
            day = today.replace(year=year)
        except ValueError:  # 29 February
            day = today.replace(year=year, day=28)
        query = {"type": "IMAGE", "size": 1000,
                 "takenAfter": (day - timedelta(days=WEEK_DAYS)).isoformat() + "T00:00:00Z",
                 "takenBefore": (day + timedelta(days=WEEK_DAYS + 1)).isoformat() + "T00:00:00Z"}
        assets = immich("/search/metadata", body=query)["assets"]["items"]
        if assets:
            shuffle(assets)
            groups.append(assets)
    return groups


def pick_slides(today):
    """Up to MAX_PHOTOS slides from today's memories, topped up with photos from the same
    week in earlier years when the memories give fewer."""
    seen = set()
    slides = slides_from([m["assets"] for m in immich(f"/memories?for={today.isoformat()}")], seen)
    if len(slides) < MAX_PHOTOS:
        slides += slides_from(same_week(today), seen)
    return slides[:MAX_PHOTOS]


def slides_from(groups, seen):
    """Slides taken in turn from each group of assets (a memory, a year).
    A slide is a tuple of asset ids: one photo, or two portrait photos of the same group.
    Skips copies of a photo already in seen. Photos under MIN_LONG_SIDE pixels come after
    all the larger ones."""
    result = []
    for small in (False, True):
        per_group = []
        for assets in groups:
            slides, waiting = [], None
            for a in assets:
                # The same photo can be in the album folders and in the phone uploads
                key = (a["originalFileName"].lower(), a["width"], a["height"], a["localDateTime"][:10])
                if a["type"] != "IMAGE" or key in seen or (max(a["width"], a["height"]) < MIN_LONG_SIDE) != small:
                    continue
                seen.add(key)
                if a["height"] <= a["width"]:
                    slides.append((a["id"],))
                elif waiting is None:
                    waiting = len(slides)
                    slides.append((a["id"],))
                else:
                    slides[waiting] += (a["id"],)
                    waiting = None
            per_group.append(slides)
        result += [s for s in chain.from_iterable(zip_longest(*per_group)) if s]
    return result


def folder_key(name):
    """Folder name compared case-insensitively, with _ and spaces alike."""
    return name.strip().lower().replace("_", " ")


def folder_place(path):
    """Album name from the folder, e.g. 2009/20090704_beach_party -> Beach party.
    None for photos outside PHOTOS_ROOT (phone uploads)."""
    if not PHOTOS_ROOT or not path.startswith(PHOTOS_ROOT):
        return None
    for folder in reversed(path[len(PHOTOS_ROOT):].split("/")[:-1]):
        # Drop a leading date (20091212_, 2002_09_05, 070715_) and the separators
        name = re.sub(r"^[\d_ -]*\d[_ -]*", "", folder).replace("_", " ").strip()
        if not (GENERIC_FOLDER.match(folder) or GENERIC_FOLDER.match(name)
                or folder_key(folder) in IGNORED_FOLDERS):
            return name[0].upper() + name[1:]
    return None


def caption(asset):
    """'December 2009 · Place', or the date alone when no place is known."""
    year, month = int(asset["localDateTime"][:4]), int(asset["localDateTime"][5:7])
    exif = asset.get("exifInfo") or {}
    if exif.get("city"):
        place = exif["city"] if exif.get("country") in (None, HOME_COUNTRY) else f"{exif['city']}, {exif['country']}"
    else:
        place = folder_place(asset["originalPath"])
    text = f"{MONTHS[month - 1]} {year}"
    return f"{text} · {place}" if place else text


def draw_caption(img, text, edge):
    """White text with a soft shadow, in the bottom-right corner left of x=edge. Same size
    on screen whatever the photo's shape: the TV scales each image to fit its screen."""
    size = round(SIZE[1] / 45 / min(SIZE[0] / img.width, SIZE[1] / img.height))
    font = ImageFont.truetype(FONT, size)
    margin = size
    left, top, right, bottom = font.getbbox(text)
    x, y = edge - margin - right, img.height - margin - bottom
    shadow = Image.new("L", img.size, 0)
    ImageDraw.Draw(shadow).text((x, y), text, font=font, fill=200)
    shadow = shadow.filter(ImageFilter.GaussianBlur(size / 6))
    img.paste((0, 0, 0), mask=shadow)
    ImageDraw.Draw(img).text((x, y), text, font=font, fill=(255, 255, 255))


def load(asset_id):
    """The photo with EXIF rotation applied. Falls back to the preview for originals
    Pillow can't read (HEIC, RAW)."""
    try:
        img = Image.open(io.BytesIO(immich(f"/assets/{asset_id}/original", raw=True)))
        img.load()
    except Exception:
        img = Image.open(io.BytesIO(immich(f"/assets/{asset_id}/thumbnail?size=preview", raw=True)))
    return ImageOps.exif_transpose(img).convert("RGB")


def slide(asset_ids):
    """JPEG bytes that fit the TV screen: one photo, or two photos side by side on black at the
    same height. Each photo gets its caption."""
    imgs = [load(i) for i in asset_ids]
    height = min(SIZE[1], *(i.height for i in imgs))
    imgs = [i.resize((round(i.width * height / i.height), height), Image.LANCZOS) for i in imgs]
    gap = height // 40 if len(imgs) > 1 else 0
    img = Image.new("RGB", (sum(i.width for i in imgs) + gap * (len(imgs) - 1), height))
    x, edges = 0, []
    for i in imgs:
        img.paste(i, (x, 0))
        x += i.width
        edges.append(x)
        x += gap
    scale = min(1, SIZE[0] / img.width, SIZE[1] / img.height)
    if scale < 1:
        img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    for asset_id, edge in zip(asset_ids, edges):
        draw_caption(img, caption(immich(f"/assets/{asset_id}")), round(edge * scale))
    out = io.BytesIO()
    img.save(out, "JPEG", quality=90)
    return out.getvalue()


def load_state():
    try:
        with open(STATE_FILE) as f:
            return json.load(f)
    except FileNotFoundError:
        return {"date": None, "content_ids": []}


def save_state(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE + ".tmp", "w") as f:
        json.dump(state, f)
    os.replace(STATE_FILE + ".tmp", STATE_FILE)


def upload(art, jpeg):
    """Uploads one image; on a failure (the TV sometimes times out), reconnects and tries
    once more."""
    try:
        return art.upload(jpeg, file_type="JPEG", matte=MATTE, portrait_matte=PORTRAIT_MATTE)
    except Exception as e:
        log.info("upload failed (%s), retrying in 10 s", e)
        art.close()
        time.sleep(10)
        return art.upload(jpeg, file_type="JPEG", matte=MATTE, portrait_matte=PORTRAIT_MATTE)


def main(force, dry_run):
    today = date.today()
    state = load_state()
    if state["date"] == today.isoformat() and not force:
        return
    if dry_run:
        for s in pick_slides(today):
            log.info("would upload %s (%d KB)", "+".join(s), len(slide(s)) // 1024)
        return

    # Cheap check first, without logging: this runs every 5 minutes while the TV is off
    try:
        socket.create_connection((TV_HOST, 8002), timeout=3).close()
    except OSError:
        return
    tv = SamsungTVWS(host=TV_HOST, port=8002, name=TV_CLIENT_NAME, timeout=30)
    art = tv.art()
    try:
        mode = art.get_artmode()
    except Exception as e:
        log.info("TV not reachable (%s), retrying next run", e)
        return
    # Art Mode commands while the TV shows a programme can switch it off: wait for Art Mode
    if mode != "on":
        if force:
            log.info("TV is not in Art Mode, nothing uploaded")
        return

    # TV model and Art API version, for compatibility reports
    try:
        log.info("TV %s, Art API %s", tv.rest_device_info()["device"]["modelName"], art.get_api_version())
    except Exception as e:
        log.info("TV model unknown (%s)", e)
    slides = pick_slides(today)
    log.info("%d slide(s) to upload", len(slides))

    uploaded = []
    old = state["content_ids"]
    for s in slides:
        content_id = upload(art, slide(s))
        uploaded.append(content_id)
        # Recorded right away: if the run stops here, the next run deletes it
        save_state({"date": state["date"], "content_ids": old + uploaded})
        art.set_favourite(content_id, "on")
    log.info("uploaded %d photo(s): %s", len(uploaded), " ".join(uploaded))

    old = [c for c in old if c not in uploaded]
    if old:
        art.delete_list(old)
        log.info("deleted %d photo(s) from the previous run", len(old))
    save_state({"date": today.isoformat(), "content_ids": uploaded})

    if uploaded:
        art.select_image(uploaded[0], category=FAVOURITES_CATEGORY, show=False)
        art.set_auto_rotation_status(duration=ROTATION_MINUTES, type=True, category_id=FAVOURITES_CATEGORY)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Shows today's Immich memories in the Art Mode of a Samsung The Frame TV.")
    parser.add_argument("--config", help=f"settings file (default: {CONFIG}, optional when the environment holds the settings)")
    parser.add_argument("--force", action="store_true", help="upload again, even if done today")
    parser.add_argument("--dry-run", action="store_true", help="list what would be uploaded, without the TV")
    parser.add_argument("--every", type=int, metavar="SECONDS", help="run again every SECONDS, without exiting (for containers)")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%F %T")
    # Settings become module globals: IMMICH_URL, TV_HOST, MAX_PHOTOS...
    globals().update(load_config(args.config or CONFIG, required=bool(args.config)))
    if not args.every:
        main(args.force, args.dry_run)
        sys.exit()
    # docker stop sends SIGTERM: exit at once
    signal.signal(signal.SIGTERM, lambda *_: sys.exit())
    log.info("checking every %d s", args.every)
    force = args.force
    while True:
        try:
            main(force, args.dry_run)
        except Exception:
            log.exception("run failed, retrying in %d s", args.every)
        force = False
        time.sleep(args.every)
