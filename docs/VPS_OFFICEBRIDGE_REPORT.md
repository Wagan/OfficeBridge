# Initial OfficeBridge Server deployment

**22 December 2026 · Public summary.** The original unsigned Server 0.1.0 package was deployed on an Ubuntu VPS for a restricted loopback trial. Both the [archive digest](STAGE_3_1_REPORT.md#server-rc2) and all internal checksums matched after transfer. Import used the local image without a registry pull or an independent Dockerfile build.

Docker reported the OCI manifest digest while the original manager expected the configuration digest. The manager stopped. The operator independently verified the manifest, configuration, layer digests and ordered uncompressed layer identities before starting with Compose. The original database and key also required tighter initial permissions. Both findings led to [rc2 corrections](STAGE_3_1_REPORT.md#local-corrections-after-the-linux-trial).

The trial verified non-root execution, a read-only container root, isolated persistent storage, TLS verification, administrator initialization, authentication, session revocation and authenticated compatibility metadata. The server reported version 0.1.0, API generation 1 and schema 1. Anonymous requests for protected data were refused. The external environment selected 5 GiB total storage and 128 MiB per file.

A synthetic 64 KiB file survived rename, trash, restore, container restart and an offline backup. Its downloaded bytes matched the original. A separate isolated restoration verified manifests, SQLite integrity, object checksums, TLS and login. A reduced 2 MiB test quota accepted an exact fill and refused a one-byte overrun. The full operational quota was not filled. Existing services remained available.

The [update trial](VPS_UPDATE_REPORT.md) and [restricted HTTPS trial](VPS_HTTPS_REPORT.md) describe subsequent results.
