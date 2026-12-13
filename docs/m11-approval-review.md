# M11 host approval review packet

This packet records the exact sources, datasets, dependency artifacts, execution permissions and resource policy presented for host review. The user recorded explicit host approval for all six workloads through PowerShell. The refreshed cached Marginal MCP server subsequently verified all six approved manifest fingerprints against this packet and the host configuration before candidate execution. The pinned workload artifacts remain unchanged. Any change to a pinned source, dataset, dependency or manifest invalidates that workload fingerprint and requires renewed host approval.

## Execution permissions and resource policy

- The selected adapter is the local Python adapter. It stages approved candidate bytes in a temporary directory, starts a child Python worker with isolated interpreter flags (`-I -B`), uses a controlled environment allowlist (`PATH`, Windows system/temp variables and locale variables), and enforces bounded protocol frames and a host runtime deadline. The worker is terminated on timeout/cancellation; Windows job assignment is for process cleanup.
- The trusted JSON-line worker's default frame limit is 16 MiB, matching the existing hard maximum. This was required by the approved largest concurrency input (about 1.94 MiB); frames remain bounded.
- This is **not an operating-system sandbox**. A candidate runs as the current user and may access the filesystem and network available to that account. Do not grant approval unless that permission model is acceptable for the exact source files.
- `cpu_seconds` and `peak_rss_bytes` are sampled measurements, not enforced caps. The workload runtime deadline is enforced. No CPU or memory limit is configured for these Python workloads.
- Dependency artifacts are fingerprinted. The inference, sorting and numerical workloads use their declared pinned NumPy dependency artifact; other listed workloads use Python standard-library facilities. SQLite uses the Python standard library.
- Per-case throughput units: items, events, transactions, rows, intervals and values, respectively. The engine measures function and process throughput using their paired latency intervals.
- Database function latency includes database initialization for all SQLite candidates, index creation for indexed candidates, and query execution. Process latency also includes the worker protocol round trip. Protocol v1 does not provide separate numeric durations for those database phases.

## Exact artifacts and manifest fingerprints

### m11-sorting-scalability-v1

Manifest: `benchmarks/algorithms/m11_sorting/m11-sorting-scalability-v1.manifest.json`

Manifest SHA-256: `c1b2f52c410afd56e0151e2950d09743ed55e72aa0c4384d1fd20342745164b0`

Declared throughput: `items/s` (function and process scopes)

**Candidate source files:**
- `benchmarks/algorithms/m11_sorting/builtin_sort.py` — SHA-256 `a08e983fafc0a101b138a0c1f5a7e63fcaef4e9a3179d0fde3adc31c3e104f45` (builtin_sort)
- `benchmarks/algorithms/m11_sorting/heap_sort.py` — SHA-256 `b027c6faf303f8f401a17668ece9f1d9946d83434ef0e2acf62b5e91cddb3391` (heap_sort)
- `benchmarks/algorithms/m11_sorting/incorrect_reverse.py` — SHA-256 `08a45422faf1bf13db6b67e56cfa1733047df1e20c9689fce2050c10ce214da9` (incorrect_reverse)
- `benchmarks/algorithms/m11_sorting/merge_sort.py` — SHA-256 `2f8def055ad9414fd303560b7d68346a1781bdfebb22057d24697bcfb0fe45fe` (merge_sort)
- `benchmarks/algorithms/m11_sorting/numpy_sort.py` — SHA-256 `5ef37f0e54c1941f1bdc7d946c3719ddda47da47b41b4764a1ab034eb132bfad` (numpy_sort)

**Dependency artifacts:**
- `benchmarks/algorithms/m11_sorting/requirements.txt` — SHA-256 `8532953aa6cef3597602c2a8763b6eeb59c3cc9034eaf19185bc58a6d72090ae`

**Dataset artifacts:**
- `benchmarks/algorithms/m11_sorting/optimization.json` — SHA-256 `c7e9d36118262033c82c05e72a16d8d64205d2ae12973ea8c71d8bf3dc74c4b5`
- `benchmarks/algorithms/m11_sorting/holdout.json` — SHA-256 `b1e36692e71f5a3d679215d4690df32d864469f127a48525b6fa8c4b292750be`

Declared runtime limit: `30.0 seconds`; CPU and memory: sampled only, no enforced cap.

**Data generator source (executed only to regenerate JSON; not candidate code and not included in the manifest fingerprint):** `benchmarks/algorithms/m11_sorting/generate_data.py` — SHA-256 `bb7a4a0513071b9b425de23c83b92563265bb2dc8ec2a6453bc7888289636a7b`

### m11-transaction-event-aggregation-v1

Manifest: `benchmarks/data_processing/m11-transaction-event-aggregation-v1.manifest.json`

Manifest SHA-256: `91ec54077b410d25cb565b67e0c9406da2faa380e05e2e74ad5f8a16f0e4a22f`

Declared throughput: `events/s` (function and process scopes)

**Candidate source files:**
- `benchmarks/data_processing/chunked.py` — SHA-256 `2dc61d22a6f4e2b94ca1240481b1e2c7b6ad1f4241ec5aa0034b59ed17016e9a` (chunked)
- `benchmarks/data_processing/fused.py` — SHA-256 `93a0413043342782f3bba5f83cdb3a557de6d014af8ef49a6c86c5380dc1b18d` (fused)
- `benchmarks/data_processing/materialized.py` — SHA-256 `e94bdd5041bdb470869127a56012418adebddf5da77e0d959acc76c123cf42e3` (materialized)
- `benchmarks/data_processing/sorted_groups.py` — SHA-256 `9f19de76cc6a21e4be721190d78fa4f01cf591111b6efb72e95bb75ea094ae08` (sorted_groups)

**Dependency artifacts:**
- None; Python standard library only.

**Dataset artifacts:**
- `benchmarks/data_processing/optimization.json` — SHA-256 `eec79827214c117196f207aa86a8f0251858c5d6592d763b0934262ac6c1f785`
- `benchmarks/data_processing/holdout.json` — SHA-256 `f94352207dc498c3ce11574dd3f47528bd7c867b7372148739b6d246ff05cea9`

Declared runtime limit: `30.0 seconds`; CPU and memory: sampled only, no enforced cap.

**Data generator source (executed only to regenerate JSON; not candidate code and not included in the manifest fingerprint):** `benchmarks/data_processing/generate_data.py` — SHA-256 `a50e06e69ec1ea052198273532e14d73b7eff6169396c90a8e01670acf29d169`

### m11-transaction-scoring-inference-v1

Manifest: `benchmarks/inference/m11_transaction_scoring/m11-transaction-scoring-inference-v1.manifest.json`

Manifest SHA-256: `32fde62c95236d3f53ef7dd88f43f9792f60107f156983fc544700ce25f62e9c`

Declared throughput: `transactions/s` (function and process scopes)

**Candidate source files:**
- `benchmarks/inference/m11_transaction_scoring/float32_scalar.py` — SHA-256 `f98bd94c0efdd3b1de73f97bd2c6fecb306fd37138901410d0c311389ea359d7` (float32_scalar)
- `benchmarks/inference/m11_transaction_scoring/float32_vectorized.py` — SHA-256 `217e494d67ff3f57d64d650b8520cb240f3a3dc9a2f028354581ab6fa6495888` (float32_vectorized)
- `benchmarks/inference/m11_transaction_scoring/float64_reference.py` — SHA-256 `59f17ba1756cb3f6d4fa9e127be9e184652a5a05a259a4208d5e2f602bcacf2e` (float64_reference)
- `benchmarks/inference/m11_transaction_scoring/float64_vectorized.py` — SHA-256 `d3c56e0a524373817ce99d629e294fe0785213a6dcb0fe2b11718c039bf97210` (float64_vectorized)

**Dependency artifacts:**
- `benchmarks/inference/m11_transaction_scoring/requirements.txt` — SHA-256 `8532953aa6cef3597602c2a8763b6eeb59c3cc9034eaf19185bc58a6d72090ae`

**Dataset artifacts:**
- `benchmarks/inference/m11_transaction_scoring/optimization.json` — SHA-256 `6174e309ff1fdd2c027b3a723990ac6d8873528d8d0a2b41d37db24353818aa7`
- `benchmarks/inference/m11_transaction_scoring/holdout.json` — SHA-256 `c7b23bc0c9bf225d51612e9398e833c172b107cb7b4642327c841108df5515d1`

Declared runtime limit: `30.0 seconds`; CPU and memory: sampled only, no enforced cap.

**Data generator source (executed only to regenerate JSON; not candidate code and not included in the manifest fingerprint):** `benchmarks/inference/m11_transaction_scoring/generate_data.py` — SHA-256 `36cc31a8910b72dfc9fb290313c11dd5dd8ab29d16887a9f0cffe078b3fb52c5`

### m11-sqlite-region-aggregation-v1

Manifest: `benchmarks/databases/m11-sqlite-region-aggregation-v1.manifest.json`

Manifest SHA-256: `6c1e79f47c697ce891a48d8cb84c5c962ab65b4742c520dd1c39bbc8064f012b`

Declared throughput: `rows/s` (function and process scopes)

**Candidate source files:**
- `benchmarks/databases/covering_index.py` — SHA-256 `2614e0e373bb47f23145c0a59cc5374473c09b1af64a9ce610892dd288281438` (covering_index)
- `benchmarks/databases/python_aggregate.py` — SHA-256 `dc61ce3c98afd133042517a1486abd3626ab02502925f7341bc4d75f76ead147` (python_aggregate)
- `benchmarks/databases/region_index.py` — SHA-256 `c03e85bf905cf013eec122b4213b49c4c301be97ccd51b607e48201c0d6ff2c6` (region_index)
- `benchmarks/databases/table_scan.py` — SHA-256 `9127a94ffdfff36e69b359d836a421480796a1af4f95831e3df99f9788b03528` (table_scan)

**Dependency artifacts:**
- None; Python standard library only.

**Dataset artifacts:**
- `benchmarks/databases/optimization.json` — SHA-256 `ed6d95dd2f546d772183245257d46ec76ac390169edda080dfcb384c3e591962`
- `benchmarks/databases/holdout.json` — SHA-256 `1cf5e742f18884e3aa5f826097e65f4bea5de75c04ab8e16c08983f47a20f959`

Declared runtime limit: `30.0 seconds`; CPU and memory: sampled only, no enforced cap.

**Data generator source (executed only to regenerate JSON; not candidate code and not included in the manifest fingerprint):** `benchmarks/databases/generate_data.py` — SHA-256 `e0969e1788bc66bb81252a243983a52bbfc549b95537df291813925c0f9b89ed`

### m11-numerical-integration-v1

Manifest: `benchmarks/numerical/m11-numerical-integration-v1.manifest.json`

Manifest SHA-256: `804d85bb043ebb3c839c9519de8c6255be27ca3c6348fade8004740ea4cd4ec0`

Declared throughput: `intervals/s` (function and process scopes)

**Candidate source files:**
- `benchmarks/numerical/baseline_midpoint.py` — SHA-256 `8317a8bc220ac72286cdeb0e35e5cf1571bfc6d656bb01a36f6b9296d777157a` (baseline_midpoint)
- `benchmarks/numerical/compensated_midpoint.py` — SHA-256 `cf911b8490ef43941b71a45dc299b2730c2618b2d68dd231203a7a4932a6ab36` (compensated_midpoint)
- `benchmarks/numerical/numpy_chunked_midpoint.py` — SHA-256 `3650bb7222a59ecb6ed346f55d8c0210bbd0b696c1843f444e4d0b6812127d0c` (numpy_chunked_midpoint)
- `benchmarks/numerical/trapezoid.py` — SHA-256 `13b14c475eabf52aeea74d0543e8192d923e310e9a2153882dbce3447b9ae037` (trapezoid)

**Dependency artifacts:**
- `benchmarks/numerical/requirements.txt` — SHA-256 `8532953aa6cef3597602c2a8763b6eeb59c3cc9034eaf19185bc58a6d72090ae`

**Dataset artifacts:**
- `benchmarks/numerical/optimization.json` — SHA-256 `21e2b7adc5c87be3c136a603577da1eaff8f107746a5f31dfe16d8725e081687`
- `benchmarks/numerical/holdout.json` — SHA-256 `45770136905b873bd7a226a3b9dd08e9d467cd331cfa28405986d9802c5a8935`

Declared runtime limit: `30.0 seconds`; CPU and memory: sampled only, no enforced cap.

**Data generator source (executed only to regenerate JSON; not candidate code and not included in the manifest fingerprint):** `benchmarks/numerical/generate_data.py` — SHA-256 `e33998c11864393df333193adb501616f75e73b0b27faa8735b934364c8e35fd`

### concurrent-shard-aggregation-v1

Manifest: `benchmarks/concurrency/concurrent-shard-aggregation-v1.manifest.json`

Manifest SHA-256: `470c95d5b3859942ec4953069fc89a96ef3cef7a0223d69aebb4d062bed6ea0b`

Declared throughput: `values/s` (function and process scopes)

**Candidate source files:**
- `benchmarks/concurrency/serial.py` — SHA-256 `b1399fdfb49b13bdd644adba0bf1fba2310acc3184afa118109815fabcdd5eb3` (serial)
- `benchmarks/concurrency/thread_pool.py` — SHA-256 `fd67e699d4007bede2498929e11cf553a7bd038a1b5377917ee17e0a9acc67f2` (thread_pool)

**Dependency artifacts:**
- None; Python standard library only.

**Dataset artifacts:**
- `benchmarks/concurrency/optimization.json` — SHA-256 `0e939c452ca8fc1f988935e3f8ab5a8ecc8a24e61014d3347a335d1de6c6eda5`
- `benchmarks/concurrency/holdout.json` — SHA-256 `bb864ee3899296c77aae4d3cd6c31dd90379775e8b9de37496e10557f53b5a6d`

Declared runtime limit: `20.0 seconds`; CPU and memory: sampled only, no enforced cap.

**Data generator source (executed only to regenerate JSON; not candidate code and not included in the manifest fingerprint):** `benchmarks/concurrency/generate_data.py` — SHA-256 `6f9a5fc80fb2bc6375cbc3c91928ffbfdb22d5754927937f5db08dfe7901cc85`

## Execution confirmation

The final corrected actual-MCP run and persisted-result retrieval are documented
in [`docs/results.md`](results.md#m11-cross-domain-benchmark-status). Retained
evidence includes the complete candidate and validation experiment IDs, MCP
session payloads, per-size paired estimates and confidence intervals, and the
superseded implementation failures. The results are not part of this approval
packet's fingerprint list and do not change the approved workload bytes.
