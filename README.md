# immich-artmode

Shows Immich "On this day" memories in the Art Mode of the Samsung The Frame TV.

## What it does

Once a day, as soon as the TV is in Art Mode, `immich-artmode.py`:

1. Picks up to 10 slides from today's Immich memories, taking one from each memory in turn.
   - Two portrait photos of the same memory share one slide, side by side.
   - Copies of the same photo (album folder and phone upload) count once.
   - Photos under 1500 pixels on their long side come after all the larger ones.
   - When the memories give fewer than 10 slides, photos taken within 3 days of today's date in earlier years fill the rest.
2. Adds a caption to each photo, in the bottom-right corner: `Décembre 2009 · Place`.
   - Place: the Immich city (with the country outside France), else the album folder name (`2009/20091212_miataclub` gives `Miataclub`), else nothing.
3. Uploads the slides to the TV, with the `shadowbox_black` matte, and marks them as favourites.
4. Deletes the previous day's uploads from the TV. Photos uploaded by hand stay.
5. Shows the favourites category in a slideshow, one slide every 3 minutes.

The script does nothing while the TV is off or shows a programme. Art Mode commands sent while the TV shows a programme can switch it off.

## Files

| Path | Content |
|---|---|
| `/home/share/git/immich-artmode/immich-artmode.py` | The script (this repository) |
| `~/.config/immich-artmode.env` | `IMMICH_API_KEY=...`, mode 600 |
| `~/.local/share/immich-artmode/state.json` | Date of the last upload and the TV content ids it created |
| `~/.local/share/immich-artmode/immich-artmode.log` | Log, written by the cron line |
| `~/.local/share/immich-artmode/venv/` | Python 3.13 venv: `samsungtvws`, `pillow` |

Settings are constants at the top of the script: TV address (`192.168.0.248`), number of slides, slideshow interval, mattes, minimum photo size, caption font.

## Schedule

herve's crontab:

```
*/5 * * * * /home/share/git/immich-artmode/immich-artmode.py >> /home/herve/.local/share/immich-artmode/immich-artmode.log 2>&1
```

Each run stops at the first check that fails, without logging:

1. `state.json` already holds today's date.
2. The TV doesn't accept a connection on port 8002 within 3 seconds.
3. The TV isn't in Art Mode.

## Usage

```
immich-artmode.py             # upload today's slides, once a day
immich-artmode.py --force     # upload again today; prints a message if the TV isn't in Art Mode
immich-artmode.py --dry-run   # list what would be uploaded, without the TV
```

Once today's upload is done, `--dry-run` needs `--force` too.

## Troubleshooting

- `upload failed (...), retrying in 10 s`: the TV timed out. The script reconnects and tries once more. If the retry fails too, the run stops; the next run deletes the partial upload and starts again.
- Nothing uploaded for days: check that the TV goes to Art Mode when switched off, then run `immich-artmode.py --force`.
- If the TV shows a prompt to allow `rvsrv`, accept it.

## Credits

- [samsungtvws](https://github.com/xchwarze/samsung-tv-ws-api) (LGPL-3.0) talks to the TV: Art Mode, uploads, favourites, slideshow. [NickWaterton's fork](https://github.com/NickWaterton/samsung-tv-ws-api) documents Art Mode on Frame models from 2021 to 2024.
- Similar projects found before writing this script: [ow/samsung-frame-art](https://github.com/ow/samsung-frame-art) (uploads a folder of images on a schedule) and the [Samsung The Frame Art Rotator gist](https://gist.github.com/djkrose/7e43543539aee5bd2d048270fb4d814d).
