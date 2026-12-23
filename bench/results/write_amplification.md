# Write amplification (200,000 rows, median of 3 runs)

| Table | Insert rows/s | Cost vs plain |
|---|---|---|
| plain | 1,275,862 | baseline |
| btree | 648,563 | 49% slower |
| gist_excl | 115,249 | 91% slower |
