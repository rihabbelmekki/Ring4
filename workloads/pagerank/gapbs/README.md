# gapbs (PageRank only)

The files that PageRank (`pr`) and the graph converter (`converter`) need from
the GAP Benchmark Suite, <https://github.com/sbeamer/gapbs>, commit
`941462c7c42e786e4e006a9211b0576ef78d23f7` (2026-09-13), copied unchanged from
its `src/`. BSD license: see `LICENSE`.

Build from the repository root (g++ with OpenMP, gapbs's own flags):

~~~bash
make pagerank
~~~

This makes `pr`, `converter` (and `../pr_no_thp`). `run_pagerank.sh` and
`sweep.py` use them by default; set `GAPBS_DIR` to use another gapbs build.
