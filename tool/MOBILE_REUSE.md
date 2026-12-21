# Mobile release reuse

Successful `release.yml` dispatches retain the final SDK and a lightweight
`mobile-reuse-manifest-<run_id>` for seven days. Releases search successful
dispatches in **neug-ai/neug-dart**, matching the resolved core commit, pinned
Dart workflow commit and core version. Expired, incomplete, mismatched or
unreadable candidates fall back to the normal native builds.

The workflow is called from **alibaba/neug**, so its `github.token` belongs to
the caller repository. To enable cross-repository artifact reads, the caller
must pass the optional `MOBILE_REUSE_TOKEN` secret: a token with Actions read
access to **neug-ai/neug-dart**. Declaring `actions: read` on the caller's token
does not grant it access to another repository. Without access, lookup fails
closed to a fresh build. No credentials are stored in the manifest.

On a match, native compilation and assembly are skipped. Both verification
runners download the original SDK, validate it and execute the existing mobile
runtime smoke tests. Only successful verification permits publishing the same
original artifact, retaining the existing checksum and public download checks.
If a selected artifact disappears after lookup, verification fails rather than
publishing an unverified replacement.
