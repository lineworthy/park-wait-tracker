# Park Wait Tracker

An original, growing dataset of theme park wait times, collected every 15 minutes for [Lineworthy](https://lineworthy.github.io/), an independent guest-experience research project.

**Powered by [Queue-Times.com](https://queue-times.com/)**

## What it records

Every 15 minutes, a GitHub Action reads the current posted wait and open/closed status of every ride at:

- **Walt Disney World:** Magic Kingdom, EPCOT, Hollywood Studios, Animal Kingdom
- **Disneyland Resort:** Disneyland, Disney California Adventure
- **Universal Orlando:** Universal Studios Florida, Islands of Adventure, Epic Universe
- **Universal Studios Hollywood**

Files:

| File | What's in it |
|---|---|
| `data/daily/YYYY-MM-DD.csv` | One row per ride per snapshot (UTC date). Snapshots are skipped for a park when none of its rides are open, so overnight hours don't fill the files. |
| `data/rides.csv` | Lookup table from `ride_id` to park, land and ride name |
| `data/summary.json` | Small summary rebuilt every run; the website's Live tracker page reads it |

Columns in the daily files:

| Column | Meaning |
|---|---|
| `collected_utc` | When this snapshot was taken (UTC) |
| `park_id` | Queue-Times park ID |
| `ride_id` | Queue-Times ride ID (look up the name in `rides.csv`) |
| `is_open` | 1 if the ride was operating, 0 if not |
| `wait_minutes` | Posted standby wait in minutes |

Times are UTC: subtract 5 hours for Florida (4 in daylight time) and 8 for California (7 in daylight time).

## Why

Public wait-time datasets mostly end in 2020, before paid Lightning Lane and Epic Universe. This tracker builds a current record from the paid-access era, to study questions like how a new park changes nearby lines and when rides go down.

## Notes

- Posted waits are what the park displays, not what guests actually wait.
- GitHub sometimes runs scheduled jobs late or skips one during busy periods, so gaps of 30+ minutes are normal.
- In public repositories, GitHub turns off scheduled workflows after 60 days with no repository activity. If collection stops, open the **Actions** tab and re-enable it.

## Load it in R

```r
files <- list.files("data/daily", pattern = "\\.csv$", full.names = TRUE)
waits <- do.call(rbind, lapply(files, read.csv))
rides <- read.csv("data/rides.csv")
waits <- merge(waits, rides[, c("ride_id", "park", "ride")], by = "ride_id")
waits$collected_utc <- as.POSIXct(waits$collected_utc, format = "%Y-%m-%dT%H:%M:%SZ", tz = "UTC")
```

- `data/2026-12.csv` holds the first few hours of collection in an older, wider format, before the switch to daily files.
