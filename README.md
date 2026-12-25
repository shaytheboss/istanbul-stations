# istanbul-stations

Research collection: MGM (Turkish State Meteorological Service) automatic stations closest to Istanbul Airport (LTFM), sampled every 2 minutes, alongside LTFM METARs from aviationweather.gov. Each new reading is stored with the UTC time it was first seen, to test whether nearby stations show the day's high before the METAR does.

- `data/YYYY-MM-DD/mgm.csv`, `data/YYYY-MM-DD/metar.csv` (dates in UTC)
- `data/stations.json`: picked stations and distance from LTFM
- `data/status.json`: last poll and recent errors

The workflow runs about 5h45m, then starts the next run itself; an hourly schedule is a backup. To stop: Actions > collect > Disable workflow.
