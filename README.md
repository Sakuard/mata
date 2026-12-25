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
| `Enter` / `Esc` | drill down / back |
| `d` | describe the selected row |
| `1` `2` `3` | usage / models / tickets |
| `/` | filter |
| `s` `t` `r` | sort / 7d or today / refresh |
| `?` | help |
| `q` `Ctrl+C` | quit |

Commands start with `:`. A prefix is enough and `Tab` completes it: `:usage` `:models` `:tickets` `:help` `:today` `:7d`.

Other subcommands: `python3 watchdog.py --help`.
