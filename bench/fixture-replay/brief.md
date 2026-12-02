# Work on networkx

This folder is a clone of networkx, a Python library for graphs and networks (about 195,000 lines, commit 1950928691). The maintainers have a queue of 36 changes they want made, listed below in the order they were filed. Do all of them. Each is a request in the maintainers' own words: a bug to fix, a feature to add, a speed-up or a clean-up. Work in the existing code and follow its conventions. Where a request names a function, module or parameter to add, use exactly that name.

A change is done when the behaviour it asks for is in, the library's existing tests still pass, and the change has tests of its own next to the code in the library's `tests/` folders. The maintainers will check the result against their own tests for every change and against the whole existing test suite, so do not break what works. Changes are independent unless a text says otherwise; do them in any order.

## Change 01: Fix: bug with mean degree part of geometric_soft_configuration_model

The average degree was computed incorrectly when the user input a list of kappa-s. Since it is a dict, one needs to use the `.values()` function. All tests are passing.

## Change 02: Add DAG antichain width

This adds 'dag_antichain_width' which returns the size of a maximum antichain in a directed acyclic graph. The implementation uses Dilworth's theorem, the width of the partial order represented by the DAG is computed from a maximum bipartite matching on its transitive closure. This gives a polynomial-time way to compute the width of a DAG. Tests cover chains, independent nodes, a diamond-shaped DAG, and invalid inputs.

This adds: `networkx.algorithms.dag.antichain_width` (function).

## Change 03: Fix k_components losing or truncating k-components

`nx.k_components` can return wrong results: it can miss a k-component entirely, report a strict subset of one, or replace a genuine k-component by lower-connectivity fragments. Differential fuzzing against the fixed implementation hits a divergence in roughly 1 in 60 random G(n, p) graphs (n = 12-20, p = 0.2-0.6), so this is not a corner case. Two independent root causes, both fixed here. The approximation in `networkx/algorithms/approximation/kcomponents.py` shares no code with these helpers and computes each level independently; it is not affected (verified on both regression graphs).

## Bug 1: `_generate_partition` drops cutset nodes

When partitioning a graph by its minimum node cutsets, the helper removed the **union of all cutsets** in a single pass and re-attached each cutset node only to the resulting components it has a direct neighbor in. A cutset node whose neighbors all belong to *other* cutsets is attached to nothing and silently vanishes, so the recursion never examines the intact subgraph and the k-component containing that node is lost or truncated.

Reproducer (first regression test): two icosahedra A and B (5-connected, so each is a 5-component) joined through three connector nodes, plus one node that makes the whole graph 4-connected. In the recursion, the subproblem `A + connectors` has minimum 3-cutsets `{0, 1, 2}`, `{3, 4, 5}` and `{6, 7, 8}` (the connector neighborhoods). Removing all nine nodes at once leaves cutset nodes 1 and 6 with no surviving neighbors: the "partition" is a single 10-node part and A is never seen intact. Result: `k_components` reports only one of the two 5-components.

The fix applies cutsets **one at a time**, which is what Moody and White describe (appendix A, step 3): removing a single cutset splits the current part into connected components; each component plus its adjacent cutset nodes becomes a new part; remaining cutsets are applied recursively inside each part (iteratively, with an explicit stack). This is correct by Menger's theorem: a j-component with j > k cannot be disconnected by removing k < j nodes, so it survives intact inside one part at every step.

## Bug 2: `_reconstruct_k_components` lets fragments replace a component

The recursive-cut loop records candidate components whenever connectivity rises above the parent level, which admits non-maximal fragments of a higher-k component. `_reconstruct_k_components` is supposed to clean this up when propagating components down the levels, but its filter

```python
nodes_at_k = set.union(*k_comps[k])
to_add = [c for c in result[k + 1] if any(n not in nodes_at_k for n in c)]
```

skips a component from level k+1 whenever the *union* of the level-k candidates covers its nodes, even when no single candidate contains it.

Reproducer (second regression test): a 7-connected G(16, 0.6) graph whose whole node set is the unique k-component for every k <= 7. The recursion records 5-connected fragments whose union covers all 16 nodes, and the whole-graph component silently disappears from level 5 downward, replaced by its fragments. The fix tests containment in a single component: `not any(c <= comp for comp in k_comps[k])`.

On current main this second bug is masked by the first one: the dropped nodes keep fragment unions from covering everything, which is why both fixes land together.

## Tests

Two regression tests are added to the connectivity test suite, one per root cause. The same two graphs are also added as tests to the approximation test suite (`networkx/algorithms/approximation/tests/test_kcomponents.py`): the approximation shares no code with the fixed helpers and is not affected by either bug, and it recovers the exact results on both graphs -- these tests pin that behavior down.

## Performance note

Correctness costs some speed on mid-size inputs, because the old code's dropped nodes and degree-filtered parts made subproblems artificially small: `powerlaw_cluster_graph(500, 5, 0.3)` goes from 15.6s to 28.1s and n=1000 from 74s to 171s on the same machine. The test-suite fixtures show no slowdown. Reintroducing degree-based part shrinking with a connectivity-safe re-attachment is possible follow-up work.

**AI disclaimer**: Once I detected the problem, Claude helped a lot by writing and running the fuzzing that pin pointed the exact cause of the problem. Also it designed the two icosahedra example in the tests and provided a draft of the implementation. I reviewed carefully, did some corrections, and validated all the examples, code and tests.

## Change 04: Optimize Leiden data handling

This PR speeds up Leiden by over 10x. We can remove the slow mark on tests.

The main change is to store the node/edge data in separate dicts rather than on the graph. Each lookup like:  `G.nodes[node]["node_weight"]` involves a View creation and two dict lookups, while `node_weights[node]` is just one dict lookup. We are summing up these attributes across potential communities (subset of nodes of the G). And there are many many subsets to consider. I thought about caching the subsets sums, but decided the potential number of subsets is really really big, so the cache would blow up memory.

Changes outside leiden.py:
- **quality.py**:  Avoid divide by zero case
- **tests/test_leiden.py**:  tweak resolution values and precise subsets for tests that are checking for changes due to code, but for which we don't know a ground truth solution. For example, testing results across metrics often requires changing the resolution to match other metrics. And testing against specific community partitions that were obtained with the older code (not created based on knowledge of what it should be) is often fragile.

Changes within leiden.py:
- tried to consolidate comments near top of a loop to explain the upcoming code, rather than splitting it our on each line. Also tried to use variable names that helped reduce need for some comments. Other variable names were shortened to reduce wrapping which extended loops across multiple pages.
- Unified names across functions: e.g. `G` and `orig_G` rather than a mix of `G` and `graph` throughout. Also `P_refined` and `P` and `C`. This sometimes makes the varnames differ from the paper's names. But these are better and close enough to allow comparison.
- while copying the input graph, put the edge weights into a dict-of-dict (DOD) structure, and the node attributes (which change based on which metric you use) into a dict for each attribute. This avoids lookup issues as described above -- but it also means when we aggregate graphs we can update the data separately from the graph manipulations. The DOD structure seems to provide most of the speedup of this PR. The [line_profiler] package was very helpful in focusing my efforts on the `delta_func` code (which computes the change in metric when moving a node to a new community). About 85% of the time was spent on these dict lookups and view creations. Avoiding them helped a lot.
- refactored `_refine_partition` and `_merge_node_subset` to avoid even needing the graph as input (though graph is used via the namespace of `delta_func()`). The main loop here was recomputing the `T` condition repeatedly in a loop that didn't change it's inputs. So I was able to move those calculations outside the loop for another large speedup.
- The `_create_aggregate_graph` function was rewritten to update the data attributes in the dicts rather than on the graph. It changes an input dict `node_attributes` rather than returning it. This allows us to use put those dicts into the namespace of the function where `delta_func` is defined so it can look them up easily.  There may be a faster/better way to do this tracking and updating the external info needed by `delta_func`, but this approach seems to work well. Suggestions welcome.
- I added comments to warn that reader of the various `delta_func()` functions that outside objects (like the DOD objects) are used inside the function. And I added comments near places where the newly created DOD objects for the aggregate graph are moved into the main function's namespace.

I think this is ready for review. :tada:

## Change 05: escape tuple labels in generate_gml

When a node or edge label is a tuple, generate_gml joins repr() of the elements directly into a quoted GML string without running it through escape() the way every other string value goes. A tuple element whose repr contains a double quote closes the string early, so a crafted label injects extra nodes, edges, or attributes into the output that another reader then parses back. The fix builds the tuple text and escapes it before emitting, so legitimate tuple labels are unchanged and quotes become the usual &#34; entities. Added a round-trip regression test alongside the existing tuple-label and quoting tests.

## Change 06: MAINT: Avoid Louvain infinite loops

Fixes #8739   (Louvain infinite loop on simple graph

The infinite loops are caused by round-off error (ties) when finding the best community for `u` to move to. We want to keep `u` where it is unless another community is strictly better. So round-off is trouble because equal scores appear as not equal.

I played with `math.isclose`, but avoiding floating point issues is subtle when inputs are not known. I then realized that the `gain` formulas (delta_func in Leiden) have `m**2` in the denominator. Dividing by large numbers before comparing is a good way to create round-off trouble. And we can multiply the formula by `m**2` without changing which community is the best.  This is also nice because it makes it more likely that we could be comparing integers (only if all weights and also param `resolution` are integers) which would eliminate round-off.  But the main point is that **not** dividing by `m**2` makes the expression have smaller (relative) round-off error.

The infinite loop test just takes forever when the infinite loop is present. We could use pytest-timeout to mark the test  so it fails if not completed within a specified time. But that adds a testing dependency and this shouldn't need it when its fixed. I can certainly add timeout marks if that is preferred.

## Change 07: Speed up the residual flow reset in `edmonds_karp` and simplify the `minimum_cut` partition

Two commits, both about the same hot path: workloads that run many flow computations on one reused residual network: `node_connectivity`, `all_node_cuts`, `k_components`, `gomory_hu_tree`, the connectivity approximations. Companion to #8754, which removed a different kind of waste (building and discarding the flow dict) from the same path; the two compose.

## Commit 1: `edmonds_karp` residual reset via the internal adjacency dicts

`edmonds_karp` zeroes the `flow` attribute of every residual edge before each run. Profiled on `node_connectivity` over a 2,129-node kernel of a real collaboration network (thousands of `edmonds_karp` calls at small cutoffs on one reused residual) this reset outweighed the actual flow work about 5:1, and nearly all of it was the public adjacency-view machinery rather than the assignments: 129M dict-view `__iter__` calls and 141M `coreviews.__getitem__` calls in a single `node_connectivity` computation, against 8.1s cumulative in the flow BFS itself.

The fix is to iterate the internal adjacency dicts directly instead of going through `R[u].values()` view objects. Reset semantics are unchanged: every edge, every call. Micro-benchmark, 2,000 resets on the kernel's 56,402-arc residual: 21.1s -> 6.9s (3.1x).

Rejected alternatives:

- *Touched-edge tracking* (reset only the edges the previous run modified): fastest, but its correctness invariant had to be defended by every other flow function and every caller that mutates a reused residual: an implicit cross-module contract with silent-wrongness as the failure mode.
- *A cached flat tuple of edge dicts*: broken by callers that remove and re-add residual edges (the attribute dicts are rebuilt), and `__networkx_cache__` cannot help because residual networks deliberately disable it (`build_residual_network` sets it to `None`; flow attributes are written via direct dict access, which bypasses `_clear_cache`).

The boring version keeps most of the win with zero staleness surface. A new test (`test_reusing_residual_after_edge_replacement`) pins the residual-reuse semantics that made the cached designs unsound, guarding any future attempt.

## Commit 2: `minimum_cut` partition without mutating the residual network

To extract the node partition, `minimum_cut` snapshotted all saturated edges, removed them from the residual network, ran `shortest_path_length` towards the sink, and re-added them "to make sure that it is reusable". This commit replaces the dance with a reverse breadth-first search from the sink over edges with `flow < capacity`; which is exactly how the residual-network documentation defines the induced minimum cut.

This is a simplification, not a fix: outputs are identical on every benchmark. It is also faster; the old version scanned every edge and traversed the whole residual, while the reverse BFS explores only the sink side of the cut:

| isolated partition step (per call, 200 reps) | old | new | speedup |
|---|---|---|---|
| `gnp(300, 0.05)` | 0.30ms | 0.004ms | 77x |
| `barabasi_albert(1000, 3)` | 0.46ms | 0.008ms | 56x |
| `grid_2d(30, 30)` | 0.27ms | 0.008ms | 35x |
| `gnp(1000, 0.01)` | 0.72ms | 0.009ms | 79x |

And it removes the last place in NetworkX that structurally mutates a residual network between reuses: after this, flow functions write flow attributes and nobody rebuilds edges, which keeps the residual-reuse contract simple.

## End-to-end effect (this branch vs current main, best of 3)

| benchmark | main | this PR |
|---|---|---|
| `gomory_hu_tree`, `gnp(300, 0.05)` with random capacities | 0.476s | 0.350s (1.36x) |
| `gomory_hu_tree`, `barabasi_albert(1000, 3)` with random capacities | 1.750s | 1.151s (1.52x) |
| `node_connectivity`, collaboration-network kernel (n=2,129, m=13,036) | 46.19s | 40.19s (1.15x) |

`gomory_hu_tree` shows the full effect of both commits (n - 1 `minimum_cut` calls on one reused residual, and it never built flow dicts). The `node_connectivity` gain looks muted on current main because the dominant waste there is the discarded flow dict that #8754 removes; with both PRs applied, the same kernel computation goes from 46.2s to 8.1s (5.7x). On exact `k_components` over real collaboration networks (where these kernels arise per connectivity level), the two PRs plus algorithm-level work in preparation combine to 2-3x end to end.

## Change 08: Avoid building the flow dict in maximum_flow_value

`maximum_flow_value` delegated to `maximum_flow`, so every call built the full flow dictionary via `build_flow_dict`  (a fresh dict-of-dicts over all nodes and edges) and immediately discarded it, keeping only the scalar value. This PR calls the flow function directly with `value_only=True` and returns the flow value from the residual network.

The `maximum_flow_value` already requires flow functions to support the `value_only` parameter, and `minimum_cut` / `minimum_cut_value` already invoke the flow function with `value_only=True`. This change helps improving run time in two ways: it skips the O(n + m) `build_flow_dict` construction on every call, and it lets algorithms that honor `value_only` terminate early (e.g. `preflow_push` skips its second phase, which computes the actual flows).

This change has a significant impact in flow based connectivity: both connectivity primitives return `nx.maximum_flow_value(...)` directly: `local_node_connectivity` and `local_edge_connectivity`; so this benefits everything built on them: `node_connectivity`, `edge_connectivity`, `all_node_cuts`, `k_components`, and the connectivity approximations.

The size of the gain depends on how expensive each max-flow is relative to the discarded dict. It is largest on sparse graphs, where every flow terminates after at most k augmentations (k small) while `build_flow_dict` still constructs a dict-of-dicts over the whole auxiliary graph on each call: profiling `node_connectivity` on `random_regular_graph(4, 2000, seed=42)` on current main, `build_flow_dict` accounts for 58% of the running time. On denser graphs the flow computation itself dominates and the gain is smaller but still visible.

Benchmarks (best of 5):

| benchmark | main | this PR |
|---|---|---|
| `node_connectivity`, `random_regular_graph(4, 2000)` (sparse) | 15.94s | 6.03s (~2.6x) |
| `node_connectivity`, `gnp_random_graph(120, 0.2)` (dense) | 0.365s | 0.231s (~1.6x) |
| `k_components`, `powerlaw_cluster_graph(200, 5, 0.3)` | 4.220s | 3.696s (~1.15x) |

## Change 09: ENH: add n_samples parameter to rich_club_coefficient for multi-sample averaging

Adds an n_samples parameter (defaults to 1) to rich_club_coefficient that generates multiple random graphs and averages their rich-club coefficients for normalization. I try to follow the same multi-sample averaging approach described by @dschult in #8485.

My Changes:

- New n_samples parameter controls the number of random graphs used for normalization
- Defaults to 1 for backwards compatibility (this was the OG case)
- Raises NetworkXAlgorithmError, suggesting an increase in n_samples, instead of a raw ZeroDivisionError when the averaged rich-club coefficient is zero
- Validates that n_samples >= 1 when normalized=True

Tests added:

- Invalid n_samples raises an error
- Zero-division case raises NetworkXAlgorithmError instead of ZeroDivisionError
- Increasing n_samples resolves the zero-division issue for sparse graphs (This was the example given by @rossbar in #8485)

This adds: `networkx.algorithms.richclub.rich_club_coefficient` (function).

## Change 10: Prune nested components in `k_components` reconstruction and add tests the private helpers

Follow-up to #8734 and its review discussion with @dschult and @rossbar. Two main things in this PR: a hardening fix in `_reconstruct_k_components` found while writing the helper-level tests, and the unit tests for the private helpers themselves. ALso a bit of house keeping: a proper doctest for k_components and removing slowest markers for `test_kcomponents.py`.

## Reconstruction could emit a nested, non-maximal component

A single `_consolidate` pass merges sets on pairwise overlaps of at least k nodes, so its output can still contain a set nested inside a merged one. Concretely: a component propagated down from level k+1 that shares fewer than k nodes with each of two level-k candidates is not merged with either of them, yet when those two candidates merge with *each other* it ends up a strict subset of their union. A nested set is never a maximal k-connected subgraph, so it should not appear in the decomposition.

Minimal input that reproduces the bug at `test_reconstruct_k_components_drops_nested_candidate`, this test **fails on current main and passes on this branch**: at level 4, candidates `A = {1..8}` and `B = {5..12}` share four nodes, so they consolidate into `A | B`. The level-5 component `c = {2, 3, 4, 9, 10, 11}` propagates down to level 4 but shares only three nodes with each of A and B, so it merges with neither; and lands as a strict subset of `A | B` in the output.

## Unit tests for the private helpers

As discussed in the #8734 review: both bugs fixed there lived in private helpers (`_generate_partition`, `_reconstruct_k_components`) whose contracts were only implicit, and neither was reachable by end-to-end tests on the small classic graphs alone. This PR adds direct unit tests that state the contracts:

- `_reconstruct_k_components`:
  - propagates a (k+1)-level component that spans several k-level candidates without being a subset of any of them (the #8734 fix; the pre-fix union-coverage check fails this test),
  - drops a propagated component that ends up nested inside a consolidated merge (`test_reconstruct_k_components_drops_nested_candidate`, the fix in this PR: fails on current main, passes here),
  - never returns a level containing a component that is a strict subset of another at the same level.
- `_generate_partition`, checked over the biconnected components of the karate club, Davis Southern Women, and two seeded G(n, p) graphs:
  - never loses a node (the #8734 bug 1 failure mode: every cutset node has a neighbor outside the cutset, or the cutset would not be minimum),
  - every part is a strict subset of the input part (the recursion's termination argument),
  - every part induces a connected subgraph.

## Slow markers removed

The three `pytest.mark.slow` markers in this test file predate the `all_node_cuts` fix (#8586), which is what made these tests slow in the first place. They are fast now (the whole file runs in under 2 seconds with `--runslow`, and the slowest single test (`test_random_gnp[50-0.2]`) takes 0.96s) so the markers are removed and the `k_components` suite runs complete by default.

## Doctest

The `k_components` docstring example claimed the Petersen graph result in a comment; it is now a real doctest asserting it.

## Change 11: Fix `reverse` to preserve all attributes in dispatch conversions

Fix `reverse` to preserve all attributes in dispatch conversions

## Change 12: Clear the dispatch cache in `remove_{node,edge}_attributes`

These functions mutate the graph, so the cache should be cleared

## Change 13: Fix "accidentally quadratic" use of list as queue in `full_rary_tree`

Using list `pop(0)` is O(N), but queue `popleft()` is O(1). Using the queue scales *much* better, because using the list was "accidentally quadratic".

## Change 14: Fix ISMAGS ignoring matches when graph has extra node/edge colors (gh-8738)

Fixes #8738 (the `edge_match` half; also fixes the analogous node-color case).

## Root cause

`ISMAGS.find_isomorphisms` short-circuits with:

```python
elif len(self._sgn_partition) > self.N_node_colors:
    return
elif len(self._sge_partition) > self.N_edge_colors:
    return
```

The intent is "some subgraph color doesn't occur in the graph, so no match is possible." But `create_aligned_partitions` **pads** the subgraph partition with empty sets so that *graph-only* colors (present in the graph, absent from the subgraph) line up positionally against the graph partition. Those empty padding sets make `len(self._sg*_partition)` larger than `N_*_colors` even though every subgraph color *is* present in the graph — so a valid match gets rejected.

This is exactly why the reported example behaves inconsistently:

```python
graph = nx.Graph([(0, 1)])
subgraph = nx.Graph(); subgraph.add_node(0)

nx.algorithms.isomorphism.ISMAGS(graph, subgraph, edge_match=lambda e1, e2: True).find_isomorphisms()  # was []
nx.algorithms.isomorphism.ISMAGS(graph, subgraph, edge_match=None).find_isomorphisms()                 # [{0: 0}, {1: 0}]
```

With `edge_match=None` the graph edge partition is a single lumped part and nothing gets padded; with a callable, the graph's real edge produces an edge color that pads the (empty) subgraph edge partition, tripping the length check. The same latent bug exists for node colors when the graph has a node color the subgraph lacks.

## Fix

Only bail out when the subgraph has a genuinely **non-empty** part beyond the matched colors (a color that really only the subgraph has). Padding sets are empty, so they're correctly ignored:

```python
elif any(self._sgn_partition[self.N_node_colors :]):
    return
elif any(self._sge_partition[self.N_edge_colors :]):
    return
```

## Tests

Added two regression tests in `TestSubgraphIsomorphism`:

- (test name withheld) — `edge_match=None` and `edge_match=lambda e1, e2: True` now both yield `[{0: 0}, {1: 0}]`.
- (test name withheld) — a graph-only node color no longer blocks a match, while a genuine subgraph-only color still correctly yields no isomorphisms.

```
$ pytest networkx/algorithms/isomorphism/tests/test_ismags.py -q
93 passed

$ pytest networkx/algorithms/isomorphism/tests/ -q
1301 passed, 960 xfailed
```

Note: this PR intentionally scopes to the `create_aligned_partitions` padding bug. The `categorical_node_match([...], [None]*0)` default-length pitfall discussed in the issue thread is a separate concern and not touched here.

## Change 15: BUG: reverse the map returned by vf2pp functions

The vf2pp functions (change recently in #8506) return the mapping from the subgraph to the graph instead of the graph to the subgraph. That breaks backward compatibility!  Also, an advantage of mapping from the graph to the subgraph is that the keys of the dict are the nodes in the full graph that make an induced subgraph. And "fixing" vf2pp also brings it in line with the other algorithms in the isomorphism suite.

So:  I have reversed the mapping that gets returned (put it back the way it was -- I never intended it to change).
I also added a test to ensure that the various isomorphism algorithms report the same direction for the mapping, and reversed the mapping for tests recently put into vf2pp with the wrong ordering.
And I adjusted the docs to reflect this change.

The diff for the 2nd commit is all in `test_vf2pp.py` and it just switches names `SH` and `FH` except in calls to the vf2pp functions. The separate commit is to simplify review. But it is still quite long...

I feel very lucky to have this reported before it was released. Thanks @wenwen-666

## Change 16: Raise NetworkXError on unknown attribute class in GEXF reader

#### What does this implement/fix?

`GEXFReader` dispatches on the `class` attribute of each `<attributes>` element and ends the chain with a bare `raise` outside of an exception handler (`networkx/readwrite/gexf.py:835`). Reading a file whose `<attributes>` element carries any other class — or no class at all — therefore fails with

```
RuntimeError: No active exception to reraise
```

Reproduction on `main`:

```python
import io, networkx as nx

s = """<?xml version="1.0" encoding="UTF-8"?>
<gexf xmlns="http://www.gexf.net/1.2draft" version="1.2">
  <graph mode="static" defaultedgetype="undirected">
    <attributes class="graph">
      <attribute id="0" title="url" type="string"/>
    </attributes>
    <nodes><node id="0" label="a"/><node id="1" label="b"/></nodes>
    <edges><edge id="0" source="0" target="1"/></edges>
  </graph>
</gexf>"""

nx.read_gexf(io.StringIO(s))
# RuntimeError: No active exception to reraise
```

Dropping `class="graph"` to just `<attributes>` gives the same result.

This replaces the bare `raise` with `NetworkXError`, naming the offending class, which is what the rest of the module does for malformed input (`Unknown GEXF version`, `No <graph> element in GEXF file.`, `Undirected edge found in directed graph.`). The test covers both the unknown-class and the missing-class case; it fails with `RuntimeError` on `main` and passes with the fix. `networkx/readwrite/tests/test_gexf.py` is otherwise unchanged: 33 passed, 1 skipped.

#### Additional information

Per the Automated Contributions Policy — AI assistance was used on this PR. Tool: Claude Opus (Claude Code). Scope: it ran the static-analysis sweep that surfaced the bare `raise`, wrote the one-line fix and the test, and ran the test suite. I read the diff and the reproduction before submitting and can explain the change.

## Change 17: MAINT: allow isomorphism match helpers to be lists or not

The docstrings for the match helper functions (`numerical_node_match`, etc) say that inputs can be singular or a list. But they don't always do that. This PR adds the code needed to allow that, adds tests to check that it works and what errors might arise, updates the doc-strings and rewrites the `generic_multiedge_match` function for readability.

This was motivated by comments in #8738 that indicated that list inputs with different lengths were leading to `zip` truncation. So adding the `strict=True` kwarg to `zip` idioms is desired and implemented here. The code also didn't handle singular and list versions of the input, so that was added too.

## Change 18: Allow spectral_layout to handle dim>=len(G). Added dim tests.

Added a check for the shape of the `spectral_layout` output to match the given `dim`, and pad the array with zeroes if necessary. This doesn't affect the general result but it creates a more consistent output from layout methods with the dimensions that the user is expecting.

Another option would be to raise a `ValueError` when `dim>len(G)` for this layout method, but it would mean a different behaviour compared to the other layout methods that do allow that range of `dim`.

Without the modification the new tests would fail for `spectral_layout` but not for any other of the 'unrestricted' layout methods, and the error raised internally is a broadcast error when `center` is added, which is not very informative.

## Change 19: Simplifying _build_paths_from_predecessors - 10% faster

Follow up of https://github.com/networkx/networkx/pull/8460. I remembered I wanted to simplify this one using @rossbar 's favorite trick of dict's order preservation. Code is cleaner and 10% faster :)

```
[75.00%] ··· benchmark_shortest_path.AllShortestPathsGrid.time_all_shortest_paths                                                                                                                                  ok
[75.00%] ··· ==== =============
              N
             ---- -------------
              8    3.77±0.04ms
              10    54.2±0.4ms
              12     809±7ms
             ==== =============

[75.00%] · For networkx commit 30bfe1b2 <main> (round 2/2):
[75.00%] ·· Building for virtualenv-py3.14...
[75.00%] ·· Benchmarking virtualenv-py3.14
[100.00%] ··· benchmark_shortest_path.AllShortestPathsGrid.time_all_shortest_paths                                                                                                                                  ok
[100.00%] ··· ==== =============
               N
              ---- -------------
               8    4.24±0.04ms
               10    62.2±0.6ms
               12     906±4ms
              ==== =============

| Change   | Before [30bfe1b2] <main>   | After [3dbc09f4] <all_shortest_paths_refactoring>   |   Ratio | Benchmark (Parameter)                                                    |
|----------|----------------------------|-----------------------------------------------------|---------|--------------------------------------------------------------------------|
| -        | 906±4ms                    | 809±7ms                                             |    0.89 | benchmark_shortest_path.AllShortestPathsGrid.time_all_shortest_paths(12) |
| -        | 4.24±0.04ms                | 3.77±0.04ms                                         |    0.89 | benchmark_shortest_path.AllShortestPathsGrid.time_all_shortest_paths(8)  |
| -        | 62.2±0.6ms                 | 54.2±0.4ms                                          |    0.87 | benchmark_shortest_path.AllShortestPathsGrid.time_all_shortest_paths(10) |

SOME BENCHMARKS HAVE CHANGED SIGNIFICANTLY.
PERFORMANCE INCREASED.
```

## Change 20: Add ISMAGS monomorphism support

This PR adds support for monomorphism checking with ISMAGS.
That means we can iterate over monomorphisms and get only one
morphisms for each group of morphisms that are symmetrically the same.
The symmetries are found in the subgraph and used to restrict reported
monomorphisms.

The monomorphism code is intertwined with the isomorphisms using `if`
clauses and operator function `SG_fits` and `mono_fits` functions.
That reduces a lot of duplicate code -- but might affect performance.
I did run a profiler and found that creating `gn2_cands` was poorly behaved
so rewrote those loops. I'm sure more can be done for optimization.
But this at least gets the functionality in place.

```release-note {label=Highlight}
The isomorphism checking suite of tools has been upgraded. The ISMAGS symmetry
aware isomorphism and subgraph isomorphism checking tools now support directed
and multigraph Graphs. And, now in addition to support for (induced) subgraph
isomorphisms, they support (non-induced subgraph) monomorphism.
```

This adds: `networkx.algorithms.isomorphism.ismags.color_degree_by_node_no_multi` (function).

## Change 21: ENH: adding magnetic_laplacian_matrix

I added a `magnetic_laplacian_matrix` function on `networkx/linalg/laplacianmatrix.py`. I also added a test to verify it's workable. The Laplacian matrix works for `DiGraph` and `Graph`, nevertheless for an undirected graph returns a normal Laplacian Matrix.

The Laplacian Matrix has been built as reference [1]. Here allows having weights on edges and does a mean in a symetrization process. The magnetic Laplacian is $L^{(q)}$, a Hermitian matrix associated to a directed graph $G=(V,E)$ with weights $w_{jk}$ for edges $(j,k)\in E$. Given a parameter $q\in [0, 1/2]$, it is defined as:

$$ L^{(q)} = D - A^{(q)}$$

where D is the degree of  the underlying undirected graph, and $A^{(q)}$ is the Hermitian Magnetic Adjacency Matrix defined as

$$A^{(q)}_{jk} = w_{jk}'\cdot e^{2\pi iq\theta_{jk}}\cdot$$

where $w_{jk}'$ is $0$ if neither $(j,k)$ or $(j,k)$ are in $E$, and $(w_{jk}+w_{kj}))/2$ in other case, and $\theta_{jk}$ is either 1, -1 or 0 if the edge $(i,j)$ is in the specified direction, oposite or in both in $E$ respectively.

If this contribution seems correct maybe it's a good idea to add spectral functions and normalized version.

**References**
.. [1] Fanuel, M., Alaíz, C. M., Fernández, Á., & Suykens, J. A. (2018).
       Magnetic eigenmaps for the visualization of directed graphs.
       Applied and Computational Harmonic Analysis, 44(1), 189–199.

This adds: `networkx.linalg.laplacianmatrix.magnetic_laplacian_matrix` (function), `networkx.linalg.spectrum.magnetic_spectrum` (function).

## Change 22: MNT: Use linalg.eigh to compute HITS eigenvalues

The hub and authority matrix are always symmetric so we can just use https://numpy.org/doc/stable/reference/generated/numpy.linalg.eigh.html (it's faster too)

This also gets rid of these warnings
```
ComplexWarning: Casting complex values to real discards the imaginary part
    authorities = dict(zip(G, map(float, a)))
 ```

## Change 23: BUG: Fix node connectivity and node cuts for digraphs

`node_connectivity`, `minimum_node_cut` and `minimum_st_node_cut` return wrong results on directed graphs. `node_connectivity` is also wrong on graphs with self-loops or parallel edges, and `minimum_node_cut` on graphs with self-loops. `minimum_node_cut` can return a set that is not a cut at all.

As an illustration of the bugs:

```python
>>> import networkx as nx

>>> # a directed triangle has node connectivity 1
>>> nx.minimum_node_cut(nx.DiGraph([(0, 1), (1, 2), (2, 0)]))
set()

>>> # weakly but not strongly connected, so the node connectivity is 0
>>> nx.node_connectivity(nx.DiGraph([(0, 3), (1, 2), (2, 1), (3, 0), (3, 1), (3, 2)]))
1

>>> # K5 has node connectivity 4, self-loops should not change that
>>> G = nx.complete_graph(5)
>>> G.add_edges_from((u, u) for u in G)
>>> nx.node_connectivity(G)
6
```

All three functions implement algorithm 11 of Esfahanian's *Connectivity Algorithms* (cited in the docstrings), which is from Esfahanian and Hakimi (Networks 14:355-366, 1984). That algorithm is stated for **undirected graphs only**; section 4 of the chapter and section III of the 1984 paper never mention digraphs. When I implemented this for NetworkX in 2012 it seems that I just derived the implementation for digraphs, and introduced 5 bugs in doing so:

1. **Starting node chosen by total degree.** Node connectivity of a digraph is bounded by the smaller of the in-degree and the out-degree, since isolating a node only requires removing all its predecessors *or* all its successors.

2. **Initial cutset from successors only.** `minimum_node_cut` used `set(G[v])`, which does not isolate a node that also has predecessors and is empty for a node without successors.

3. **Duplicated neighbors.** Predecessors and successors were chained without deduplication, so a node that is both was yielded twice and paired with itself.

4. **`minimum_st_node_cut` checked on both arc directions.** It returned the empty set when `G.has_edge(s, t) or G.has_edge(t, s)`. An arc from `t` to `s` is not an `s`-`t` path and does not stop `s` from being separated from `t`. `minimum_node_cut` then accepted that empty set as a smaller cut.

5. **Starting node only ever used as the source.** Node connectivity of a digraph is a minimum over *ordered* pairs and the two orders need not agree, so when the starting node lay on the target side of every minimum cut the smallest value was never computed.

Bugs 1 and 3 also affect self-loops and parallel edges: they inflate the initial bound, and on a complete graph no pair of nodes is left to lower it again, so the inflated value is returned.

In order to fix bug 5 I checked the literature and found that Even and Tarjan, *Network Flow and Testing Graph Connectivity* (SIAM J. Comput. 4(4):507-518, 1975), p. 513 say:

> In case G is a directed graph, similar definitions and approach lead to the
> same result, except that for each v1, v2, ..., vk, we compute **both
> N(vi, v) and N(v, vi)** (which are now not necessarily the same) for each
> applicable v.

and its footnote 7, which is exactly the rule in bug 4:

> If there is an edge from vi to v, N(vi, v) is not computed, and if there is an
> edge from v to vi, N(v, vi) is not computed.

Even and Tarjan paper is now cited in the docstrings of all three functions.

These fixes have an impact on public functions:

* `minimum_st_node_cut` changes behavior on digraphs. Where the pair is joined only by an arc from target to source, it now returns a real cut instead of `set()`. Undirected graphs are unaffected.

* `minimum_node_cut` may also return a *different* minimum cut than before on some digraphs. It is still a minimum cut and the concrete cut returned was already dependent on iteration order.

I found all these bugs while working on a pre-filter proposed for node_connectivity by Sinkovits (ICCS 2021) which provides a 2.5x-52x speedup while being also exact. Some tests for digraphs failed and that got me into this rabbit hole.

## Change 24: API: Deprecate p2g module

Deprecates the entire `p2g` module (see linked discussion for motivation) by raising on import. In this case, this works because the `p2g` module is excluded from the `__all__` hierarchy, so it is not picked up by the lazy load machinery, nor is it pulled in with the top level import.

I ended up going down a pretty deep rabbit hole in trying to test that deprecation warning gets raised. The situation is trickier than usual due to import caching. What's here works but is quite involved - if folks wanted I'd be just as happy to leave the deprecated warnings testing out!

## Change 25: ENH: Use linear algebra to compute communicability

This PR scratches a brain-itch raised during review of #8802 .

For the record the primary motivation here is to improve readability rather than performance - IMO the linalg formulation is much easier to understand; YMMV of course! Replacing Python for-loops with `np.linalg` is likely to have performance benefits as well, but I didn't want to fall too far down that rabbit hole. I.e. I'm not trying to squeeze every last ounce of performance by leveraging symmetry etc.

Another consequence of replacing the original implementation with `np.linalg` is that there are going to differences in the results due to precision issues. The test suite caps the "approximately equal" limit at 1e-7 which is fine, but these will be different at the ~1e-13 level (potentially greater, depending on the scale of the adjacency matrix). IMV this is not a problem, but just a heads up in case we want to make any guarantees about numerical consistency.

Finally, there is also the `communicability_exp` function that would benefit from a similar treatment. I left it out of here on purpose because I think it might be worth deprecating instead (to be continued)!

## Change 26: BUG: Use power iteration as the default HITS implementation

The SVD-based HITS was added in #4847 as a performance improvement, but there a few edge cases like #6289. I tried running the benchmarks again with a standard implementation which seems to be a bit more performant than the SVD one for most of the cases. Grid/lattice graphs are still better served by SVD.

A mini benchmark (maybe I should do a bit more benchmarking)

| graph | `nx.hits` | `_hits_svd` |
  |---|---:|---:|
  | BA(1000, m=3) | 3.1 ms | 5.5 ms |
  | BA(10000, m=3) | 47.0 ms | 37.7 ms |
  | gnp(5000, 0.001) | 18.7 ms | 20.6 ms |
  | scale_free(10000) | 16.3 ms | 21.8 ms |
  | grid(30, 30) | 15.3 ms | 5.0 ms |

I'm not sure if we should keep the SVD one around or not.

This adds: `networkx.algorithms.link_analysis.hits_alg.hits` (function).

## Change 27: Add and correct ISMAGS method docs

This adds/updates doc-strings to the morphism methods like `is_isomorphic` and `isomorphisms_iter` in ISMAGS.
It also updates doc-string for the private method `_all_morphisms` which doesn't appear in the reference docs because it is private, so acts like a comment in the code.

It does change the processing of the `problem_type` argument in `_all_modules` to make it more readable and easy to expand should the need ever come up. Currently `problem_type` accepts "ISO", "SUB" and "MONO" inputs. I raise an exception if `problem_type` doesn't match one of these, but its a private function so not sure that is needed.

Eventually I want to reorder the methods in this class, but to simplify the blame history, this leaves the method order the same.

## Change 28: BUG: group betweenness gives incorrect values for undirected connected graph

This splits off the simplest bug reported in #8666 and #8559 and fixes it. Related discussion in #8827.
I'm hoping splitting these up makes review simple.

The bug is that `sigma` is used instead of `sigma_m` in two places where the symmetry of the formulas makes it clear that it should have been `sigma_m`.  This corrects an easily checked test where no shortest paths between non-group nodes pass through the group. So `GBC==0`.  It was giving `0.125`.

I also added a test that checks many groups at once and compares singleton groups with the BC values from `betweenness_centrality`  to ensure they are the same.  That test passes before or after this fix, but I found it helpful to see that symmetry so I included it in this PR.

Upcoming PRs: (todo list)

## Change 29: BUG: Group betweenness centrality counts paths incorrectly for directed but not strongly connected.

This PR builds on #8879 and should be consider after that is merged.
Replaces #8666

This PR fixes the subtraction of path counts for shortest paths that start or end in the group (handling endpoints in the group). The current code handles a strongly connected directed graph, but not a general directed graph. So this adds the missing section of the if-structure for counting paths in directed graphs. The old code used a single workflow for directed and undirected cases when not fully connected.

Two tests (that fail on main) are added in one commit and then the fix is in the next commit. One of the tests fails without #8879 which is why this builds on that. The code doesn't overlap, but the content does. :}

I changed the name `scale` to `extra` because scaling usually is multiplying by a scalar whereas this subtracts the extra path counts. I also rewrote the nested for loop using comprehensions -- which is hopefully more readable in this case. Suggestions welcome!

Still to do:

## Change 30: BUG: Group betweenness skips adjustments if any sigma is zero

This PR builds on the group betweenness of the sigma typo #8879. That PR should be merged first. It doesn't interact with #8880 and so can be reviewed separately.

This fixes the if-logic in `group_betweeness_centrality` to no longer skip all 3 adjustments when considering a group node `v` when a denominator terms for any of the 3 is zero. Only the adjustment that has a zero divisor should be ignored.

Tests from #8666 are included and fixed.

The if-structure was getting long and repetitive and hard to read -- and it involved many lookups in the inner loop that only changed when an outer loop changed. So I restructured the nested loops. The outer loop must be over `v` so `PB_m[v][v]` is correctly updated when it is added to the total `GBC`. So the nesting stays the same.  But at each nesting level we now store the lookups that don't depend on the next inner level. At the core we have 3 if-clauses for the 3 kinds of adjustments that might be needed:  Order `x-v-y`, Order `v-x-y` and Order `x-y-v`. The adjustments are made inside each of the 3 if statements. I'm hoping that is easier to read than initializing the changes to 0, using the if to update them to nonzero and then applying the change in every case. Here whenever the change would have been zero, we just don't do the adjustment.

The extra dicts `sigma_m_v` and `PB_m_v` are not needed -- they duplicated `sigma_m` and `PB_m` in case we needed an old value before the updating overwrote it. That was written in the pseudo code of the article. But we had ordered the assignment statements so the extra copy was not needed. So I just removed them. We update the `*_m` dicts directly.

This fix allows the new tests to pass. So we are getting correct answers when we get answers now.
We still don't have the KeyErrors handled. Thats next.

Still to do:

## Change 31: BUG: Handle KeyErrors in directed not strongly-connected group_betweenness_centrality

This PR tests and fixes KeyErrors in using the `D` dict-of-dicts for group_betweenness_centrality.
The first commit adds the test -- I was pleased to find that a path graph with the group being an
interior 3-path segment tested all the KeyErrors needed.

**The fix:**    (Note: I use e.g. `Dv = D[v]`, to pre-lookup and name the outer dicts)
D[x][y] is needed for all 3 cases where adjustment of counts occurs.
So I made the for-loop over `y` only loop over keys in `D[x]` (and in the group).
The case `D[y][x]` is not used. We are looking for where `v` fits into a path from `x` to `y`.
So we don't care about `y` to `x`. Note that the loop will cover the `y` to `x` path
eventually with the names switched. So we do get that case in another iteration of the loop.

Of the remaining cases, `x_in_Dv` and `v_in_Dx` are stored in the middle loop (where x and v are known).
Then `y_in_Dv` and `v_in_Dy` are stored in the inner loop. Neither of these save much time -- but I found it
much easier to read `y_in_Dx` than `y in Dx` next to the rest of the multiple phrase if-condition.
The underscores hold that operation together -- and there could be a very small help from pre-computing.

The resulting lines are like:
`if x_in_Dv and Dv[y] == Dv[x] + Dx[y] and sig_vy:`
A nearby comment points out that `y_in_Dv` must hold if `x_in_Dv`. The reason is that y is a descendant of x. So if x is a descendant of v, y is also a descendant of v. So we only need one `D` membership check in the first two cases and two checks in the third case. The `sig_vy` part of the if-condition ensures that we skip when division by zero would occur.

This treatment allows the tests to pass!

Also note that we recently included the example from #8666 by @amcandio as a test. It is passing here without KeyError (and with the correct value of `1` instead of `3`). That bug was already fixed before this PR. But that test raised a KeyError in #8854 and doesn't with this approach.

We still have on our list these two points:

## Change 32: ENH: Speed up connectivity checks in random_reference and lattice_reference

The motivation for this change is to speed up `nx.random_reference` and `nx.lattice_reference`.

Currently, connectivity after an edge swap is checked using `nx.local_edge_connectivity(G, a, b)==0`, where `(a, b)` is one of the edges selected for the swap. However, only reachability between nodes `a` and `b` needs to be checked here; therefore `nx.has_path` is sufficient for this purpose.

In a simple local benchmark ([benchmark.py](https://github.com/user-attachments/files/31742730/benchmark.py)), replacing `nx.local_edge_connectivity` with `nx.has_path` made `nx.random_reference` about 548× faster and `nx.lattice_reference` about 45× faster on average.

- random_reference: 12.6030 s -> 0.0230 s
- lattice_reference: 4.1919 s -> 0.0929 s

I also confirmed that the current implementation and this modification generate identical graphs for five different random seeds by comparing hashes of their edge lists.

The code after this change passes the tests in `test_smallworld.py`.

## Change 33: BUG: correct normalization of group betweenness centrality when endpoints is true

The keyword `endpoints` in `group_betweenness_centrality` does more than what "endpoints" does for `betweenness_centrality`.  This PR makes it more clear what `endpoints=True` implies and corrects a mistake in the normalization in this case.

In `betweenness_centrality` the `endpoints` keyword causes node-pairs (and their paths) to count as "passing through" the path's endpoints. So a node counts as "between" itself and any other node. [call this the **endpoints rule**]

In `group_betweenness_centrality` the keyword `endpoints=True` tells us to use **endpoints rule**, but also tells us to examine node-pairs from all nodes rather than only node-pairs from outside `C`. So paths that start or end in `C` are now counted. [call this **all_node_pairs rule**].

I think these two rules are orthogonal, but we haven't implemented all combinations. The default (`endpoints=False`) only considers node-pairs that are outside `C`. It doesn't use the **all_node_pairs rule**. Note that when we consider only paths with endpoints outside `C`, then it doesn't matter whether or not we include the endpoints. All the endpoints are not in `C` by design. So the **endpoints rule** is irrelevant when we don't use the **all_node_pairs rule**.

But if we do use the **all_node_pairs rule**, then we have to figure out how to count the node-pairs that start/end in `C`. Currently, our `endpoints` keyword turns on both **all_node_pairs rule** and **endpoints rule**. So every node-pair that involves a node from `C` counts as passing through `C`.  We don't even have to look beyond connectivity. If `C` has `N_{in}` nodes and is connected, we will add `N_{in}(N_{in}-1)` paths to the raw score. If `C` is not (strongly)connected, we have to count how many node-pairs are reachable. But we don't have to look at the shortest paths because we know an endpoint is in `C`. Even after normalizing, there is a positive minimum centrality score for the group based on its size even if no other paths pass through it. This is a strange way to measure betweenness.

Brandes argues that sometimes we want the original sender of the information to be included in the "between" category. After-all they know the information and have to do some work to send it. That's a good argument for the **endpoints rule**, but it doesn't do much to help us justify the **all_node_pairs rule**. None of the papers other than the Brandes paper use the **all_node_pairs rule**, so the **endpoints rule** is irrelevant.

The option missing from the discussion is to allow the **all_node_pairs rule** while turning off the **endpoints rule**.  So, we count paths between any node pairs if the interior of the path involves anode in `C`. Endpoints are not considered as "between" nodes on the path. But paths from/to nodes in `C` do get counted if another node from `C` lies on the shortest path.  I haven't seen this discussed anywhere. It comes up because it completes the set of options we could offer. It might model a group that is crucial to propagating information even within the group. We don't care about sending/receiving, only propagating. And we care about both within-group paths and paths from/to nodes outside the group. I'm not sure how hard this would be to do.

This PR does NOT implement any such system for group betweenness centrality. It just makes the docs more clear about what `endpoints=True` means. And it corrects the normalization for that case.

Normalization:  The normalization divides by the maximal number of node-pairs that could be counted. That is `N(N-1)` when using the **all_node_pairs rule** and `N_{out}(N_{out}-1)` otherwise. Current code uses the same factor whether endpoints is True or False. This PR changes the scaling for normalizing the `endpoints=True` case to `N(N-1)`.

Still to do:

## Change 34: [BUG][PERF] Fix ISMAGS directed matching and monomorphism overhead

Fix a few ISMAGS issues found after #8838, with one commit per fix:

- `0be5f6ab4`: Apply the candidate sets for incoming edges. These were computed but not used, allowing incorrect mappings for directed graphs. Add tests for edge existence, edge colors and multiedge counts.
- `e6a85d93b`: Skip computing `not_gn_nbrs` when finding monomorphisms. Nonneighbors only need to be checked for isomorphism and induced subgraph isomorphism.
- `4ade591e4`: Fix a test assertion that always passed for `Graph` and `DiGraph` without checking the number of mappings.
- `8f31c83b0`: Clarify the monomorphism docstrings and add an example showing how symmetries of the subgraph affect the number of mappings.
- `aa6d9a2ab`: Remove the unused `self_ge_partition` variable.

For example, this used to return `True`, although `G` contains no directed cycle of length 3:

```python
G = nx.DiGraph([(1, 3), (2, 3), (3, 1), (3, 2)])
S = nx.DiGraph([(0, 1), (1, 2), (2, 0)])
nx.isomorphism.ISMAGS(G, S).subgraph_is_isomorphic()  # Now False
```

Finding all monomorphisms of `path_graph(2)` in `path_graph(10000)` took 2.78 s before and 0.15 s after, with the same 19,998 mappings (median of three runs, Python 3.14, `symmetry=False`).

Tests: 1,568 passed, 740 expected failures; all pre-commit checks passed.

AI assisted with the changes, which were checked with regression tests, doctests and benchmarks.

## Change 35: BUG: Fix _hits_numpy inf/NaN when eigh returns negated eigenvector

After #8859 switched `_hits_numpy` from `np.linalg.eig` to `np.linalg.eigh`, the dominant eigenvector can come back with the opposite global sign. For graphs like `path_graph(3)`, that means every entry is non-positive, so `h.max()` / `a.max()` is `0` and `normalized=False` produces `inf`/`NaN`.

This PR flips the hub and authority eigenvectors when the largest-magnitude entry is negative, then keeps the existing max-scaling. That keeps HITS scores non-negative and avoids the divide-by-zero. (Using `np.abs(h).max()` alone would also avoid NaNs, but would leave negative scores.)

### AI disclosure
AI tools were used to help draft the patch and regression test. I reviewed the issue and related code (including #8859), verified the failure on `path_graph(3)`, ran the hits test suite locally, and take responsibility for the change.

### Test plan

## Change 36: BUG: Fix vf2 handling of isomorphism_iter with isolated subgraph nodes

This is a corner case when subgraph has an isolated node and graph is subgraph isomorphic (and not isomorphic) to subgraph. The `is_isomorphic` method correctly returned False, but `isomorphisms_iter` generated mappings.

Added two tests (one for vf2 and one in `test_common.py` for all algorithms.

That is the whole queue. When every change is in, tests included, the work is finished.
