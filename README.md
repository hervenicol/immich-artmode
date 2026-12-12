# immich-artmode

Shows Immich "On this day" memories in the Art Mode of a Samsung The Frame TV.

## What it does

Once a day, as soon as the TV is in Art Mode, `immich-artmode.py`:

1. Picks up to 10 slides from today's Immich memories, taking one from each memory in turn.
   - Two portrait photos of the same memory share one slide, side by side.
   - Copies of the same photo (for example in an external library and in the phone uploads) count once.
   - Small photos (under 1500 pixels on their long side) come after all the larger ones.
   - When the memories give fewer than 10 slides, photos taken within 3 days of today's date in earlier years fill the rest.
2. Adds a caption to each photo, in the bottom-right corner: `December 2009 · Place`.
   - Place: the Immich city (with the country, outside `HOME_COUNTRY`), else the album folder name (`2009/20090704_beach_party` gives `Beach party`), else nothing.
3. Uploads the slides to the TV with a matte, and marks them as favourites.
4. Deletes the previous day's uploads from the TV. Photos uploaded by hand stay.
5. Shows the favourites category in a slideshow, one slide every 3 minutes.

The script does nothing while the TV is off or shows a programme. Art Mode commands sent while the TV shows a programme can switch it off.

## Compatibility

Tested on The Frame 2020 (QE75LS03T, Art API 2.03). Other models depend on [samsungtvws](https://github.com/xchwarze/samsung-tv-ws-api) support for their Art API version. Newer Frames use other Art API versions; samsungtvws handles API 0.97 uploads, untested here. Matte names and the favourites category can differ between models: see [`immich-artmode.env.example`](immich-artmode.env.example).

Each upload logs the TV model and Art API version, for example `TV QE75LS03TAUXXC, Art API 2.03`. Reports for other models are welcome in the issues, with that line.

## Requirements

- An Immich server, and an API key with the `memory.read`, `asset.read`, `asset.view` and `asset.download` permissions.
- A Samsung The Frame TV on the same network, with a fixed IP address.
- Docker, or Python 3.10 or later, on a machine that runs all the time.
- Without Docker: a TrueType font for the captions. The default is Lato (Debian/Ubuntu package `fonts-lato`).

## Install with Docker

The image `ghcr.io/hervenicol/immich-artmode` runs on amd64 and arm64. The `1` tag follows the latest 1.x release; `latest` follows the latest release. It checks the TV every 5 minutes, and keeps its state in the `/data` volume.

1. Copy [`compose.example.yaml`](compose.example.yaml) into your Immich `docker-compose.yml` as an extra service, or next to it as its own compose file.
2. Copy [`immich-artmode.env.example`](immich-artmode.env.example) to `immich-artmode.env` next to the compose file, and set `IMMICH_API_KEY` and `TV_HOST`. Then `chmod 600 immich-artmode.env`.
3. Set `TZ` to your time zone in the compose file: today's memories change at local midnight.
4. Start it, with the TV in Art Mode, and accept the connection on the TV:
   ```sh
   docker compose up -d immich-artmode
   docker compose logs -f immich-artmode
   ```

Settings come from environment variables in the container. To try it first:

```sh
docker compose run --rm immich-artmode --dry-run
```

## Install with cron

```sh
git clone https://github.com/hervenicol/immich-artmode.git
python3 -m venv ~/.local/share/immich-artmode/venv
~/.local/share/immich-artmode/venv/bin/pip install -r immich-artmode/requirements.txt

cp immich-artmode/immich-artmode.env.example ~/.config/immich-artmode.env
chmod 600 ~/.config/immich-artmode.env
# Set IMMICH_URL, IMMICH_API_KEY and TV_HOST in ~/.config/immich-artmode.env
```

Then run it once by hand, with the TV in Art Mode:

```sh
~/.local/share/immich-artmode/venv/bin/python immich-artmode/immich-artmode.py --force
```

On the first connection, the TV asks to allow the device: accept it on the TV.

## Configuration

With cron, the settings live in `~/.config/immich-artmode.env`. With Docker, they live in the `immich-artmode.env` file next to the compose file. [`immich-artmode.env.example`](immich-artmode.env.example) lists each one, with its default and how to find its value: Immich URL and API key, TV address, matte, slideshow interval, number of slides, caption font, month names, home country, external library path.

The file holds the Immich API key: keep it out of the repository (`.gitignore` excludes `*.env`) and readable by you only.

## Schedule with cron

Add to your crontab (`crontab -e`):

```
*/5 * * * * $HOME/.local/share/immich-artmode/venv/bin/python /path/to/immich-artmode/immich-artmode.py >> $HOME/.local/share/immich-artmode/immich-artmode.log 2>&1
```

After each `git pull`, update the venv to the versions in `requirements.txt`:

```sh
~/.local/share/immich-artmode/venv/bin/pip install -r /path/to/immich-artmode/requirements.txt
```

## How runs work

Each run stops at the first check that fails, without logging:

1. The state file already holds today's date.
2. The TV doesn't accept a connection on port 8002 within 3 seconds.
3. The TV isn't in Art Mode.

With a run every 5 minutes, today's slides go up within 5 minutes of the TV entering Art Mode.

## Usage

```
immich-artmode.py                 # upload today's slides, once a day
immich-artmode.py --force         # upload again today; prints a message if the TV isn't in Art Mode
immich-artmode.py --dry-run       # list what would be uploaded, without the TV
immich-artmode.py --config FILE   # use another settings file
immich-artmode.py --every 300     # check every 300 seconds, without exiting (the Docker default)
```

Environment variables override the settings file. Without `--config`, a missing `~/.config/immich-artmode.env` is fine when the environment holds the required settings.

Once today's upload is done, `--dry-run` needs `--force` too.

## Troubleshooting

- `upload failed (...), retrying in 10 s`: the TV timed out. The script reconnects and tries once more. If the retry fails too, the run stops; the next run deletes the partial upload and starts again.
- Nothing uploaded for days: check that the TV goes to Art Mode when switched off, then run with `--force`.
- `missing ...` or `unknown setting ...`: fix the settings file, comparing it with `immich-artmode.env.example`.

## License and credits

[MIT](LICENSE).

- [samsungtvws](https://github.com/xchwarze/samsung-tv-ws-api) (LGPL-3.0) talks to the TV: Art Mode, uploads, favourites, slideshow. [NickWaterton's fork](https://github.com/NickWaterton/samsung-tv-ws-api) documents Art Mode on Frame models from 2021 to 2024.
- Similar projects found before writing this script: [ow/samsung-frame-art](https://github.com/ow/samsung-frame-art) (uploads a folder of images on a schedule) and the [Samsung The Frame Art Rotator gist](https://gist.github.com/djkrose/7e43543539aee5bd2d048270fb4d814d).
