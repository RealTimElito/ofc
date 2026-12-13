# Integration review record

The execution brief's work packets were split between a corpus author, UI owner,
hybrid owner, and integration/backend owner. The UI owner independently reviewed
backend/API changes read-only; this is agent code review, not organizational security
sign-off. The corpus author froze labels without executing the ranker.

Findings preserved before corrections:

| Finding | Evidence | Correction and regression |
| --- | --- | --- |
| P2 validation could escape retrieval capacity and grow quadratically with repeated citations | One-source body `42 [S1]` repeated 4,000 times (32,000 bytes) took 1.5073 s in review probe | All direct/metadata/search+validation now share two admission slots; byte, per-line citation and nested comparison-work budgets reject pathological requests before validation. `test_pathological_validation_is_bounded_before_work` |
| P3 final revision digest compared two aliases of one refreshed ORM object | Read-only probe changed digest/body on the second load and returned changed content | Preserve initial digest as an immutable string; changed stored revision returns409. `test_revision_change_and_revocation_during_ranking_withheld` |
| Integration gap: adapter eviction had no call site | Adapter cannot check database grants itself | Both pre/post retrieval access/integrity failures evict the revision cache. Mid-ranking grant-revocation test verifies denial and eviction. |

Additional review covered exact POST route authorization behind session+CSRF,
scoped identity-map refresh, frozen factual bindings, snapshot integrity, SQL types,
real adjacent locators, safe text rendering, metadata-only logs, and no editorial
writes. Missing/reordered/stale vector tests guard against Helix's upstream mapping
bug. Future independent human review must assess authorization, operator deployment
configuration, artifact provenance, dependency exposure and usability.

Follow-up review found P2 cross-workspace cache eviction: a denied request used
only the global revision ID. Eviction now requires the authenticated principal's
workspace plus the revision ID. test_outsider_denial_cannot_evict_other_workspace_cache
preserves another workspace's cached entry on outsider denial, while own-workspace
revocation still removes it. Cache unit tests verify the same isolation.

The independent code reviewer rechecked all three corrections and reported them
resolved. The integration targeted suite passed 39 tests after these corrections;
the final release suite and exact candidate evidence are recorded separately.

Packaging review found that the API image did not include the Helix permission
notice referenced by the adapter. The Docker build now copies third_party into
/app/third_party. The offline bundle also includes that directory and recursively
copies the pilot documentation. Application and fixture bytes are unchanged;
image/license presence, release checks and sealed installation are reverified.
