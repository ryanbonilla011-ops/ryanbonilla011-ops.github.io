# RaceOpt v2.0 — model and verification

## Design decisions
The existing Python full-field queue-based simulation remains the race engine. For trace-enabled simulations, per-lap track-start and track-end timestamps are recorded. The browser uses elapsed time rather than incrementing lap index at a fixed interval. The clock is based on a monotonic time source. It interpolates progress between race events; it accounts for modeled red-flag pauses when estimating on-track progress. Pit dwell is treated as a discrete delay near the circuit's control line. Initial grid marker spacing is exaggerated for readability; it is not measured physical distance.

For qualifying, each eligible car has automatic staggered runs consisting of out, flying, and in phases. Flying-lap pace is reference pace + driver and tyre offsets − modeled track improvement + approximate traffic + seeded random noise. Two runs may be scheduled per period if a flying lap can start before the timer expires. Best laps in each stage determine elimination; Q3/Q2/Q1 classifications form the race grid (22 unique positions). Flying laps may complete after the stage deadline. Seven-minute breaks follow each stage's flying-lap completion. In-laps after the final qualifying time are not represented beyond the playback end.

RaceOpt v2 does not implement Sprint/Sprint qualifying, race time-limit regulations, the full penalty/licensing or tyre allocation rules, or official circuit GPS/sector coordinates. 2027 input magnitudes are assumptions, not predictions based on real 2027 timing data. Historical v1 artifacts remain included and have not been recalibrated.

## Tests executed
- Original 42 Python regression tests plus five new season tests: **47 passed**.
- All 24 circuits simulated to scheduled distance on a 22-car grid in the green-flag test.
- Configuration edits and unique grid validation, Q1/Q2/Q3 durations and eliminations, deterministic seed, pit branching, real loopback HTTP endpoints for race/qualifying/strategy compare/optimizer.
- Original browser-independent DOM smoke test passed.
- New browser-independent DOM test passed, including 24 selections, 22 markers, virtual-clock checks at 1/2/4/6/10×, pause, pit branch, qualifying final results, transfer to race starting grid, roster edit.
- The actual Chromium executable was unavailable in the build environment. Real visual browser rendering and Windows launcher execution have not been verified. Users should run the local app and report any display/runtime issues.

## Source provenance
Published calendar, lineup, and sporting rule citations are in README.md and the in-app Model & Sources dialog. Circuit lengths are nominal inputs (editable lap count), not separately verified 2027 official event distances. Schematic centerlines and model pace values are original illustrative inputs rather than copies of official graphics or measured GPS. The v1 numerical results are retained unchanged except for new trace fields in newly generated runs.
