# mata

Local usage, quota and API-equivalent cost of command-line coding agents. Python 3 standard library only.

## Terminal UI

```sh
python3 watchdog.py                          # open the UI (same as `top`)
python3 watchdog.py top --once --view tickets  # print one view as plain text
python3 watchdog.py top --snapshot FILE      # use a saved `snapshot --json` file
```

`--view usage|models|tickets|help`, `--period 7d|today`, `--interval SECONDS`, `--show-3p`; with `--once` also `--width` and `--height`.

| Key | Action |
| --- | --- |
| `j` `k` `↓` `↑` | move |
| `Enter` / `Esc` | drill down / back (tickets: ticket › models › runs) |
| `d` | describe the selected row |
| `1` `2` `3` | usage / models / tickets |
| `/` | filter |
| `s` `t` `r` | sort / 7d or today / refresh |
| `?` | help |
| `q` `Ctrl+C` | quit |

A `+` after the header total (`$12.34+`) means some tokens in the period have no price in `pricing.json` and are not in the total; the models view shows how many.

Commands start with `:`. A prefix is enough and `Tab` completes it: `:usage` `:models` `:tickets` `:help` `:today` `:7d`.

Other subcommands: `python3 watchdog.py --help`.
