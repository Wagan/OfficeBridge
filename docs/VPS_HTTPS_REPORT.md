# Restricted HTTPS and Internet transfer trials

**22 December 2026 · Accepted within the tested scope.** Nginx proxied HTTPS to OfficeBridge Server 0.1.0 rc2 on Ubuntu. The public certificate chain and hostname passed verification from Windows. The internal TLS connection also required certificate verification. HTTP redirected to HTTPS except for certificate validation. Unknown hosts were rejected. Direct external access to the application listener was not available.

Certbot obtained a Let's Encrypt certificate. Automatic renewal was enabled. A dry run including the deployment hook succeeded and Nginx reloaded after configuration validation. Renewal of the internal certificate is a separate maintenance task.

## Access and browser behavior

The restricted source policy allowed the approved test address and rejected other sources. Windows Edge passed login, reload and logout. Anonymous data access was denied. Failed login attempts triggered rate limiting. The authenticated compatibility endpoint returned Server 0.1.0, API generation 1 and schema 1.

A separate two-browser comparison explained an HTTP 403 response. The author confirmed that Chrome used a VPN for the application domain. Nginx saw a different source address and correctly denied access. The issue is closed. No access rule was broadened. Temporary diagnostic logging was disabled after verification. No addresses, client identifiers or raw logs are included here.

## Transfer evidence

| Scenario | Result |
|---|---|
| Windows upload and download through public HTTPS, 64 MiB | Passed in 55.81 s up and 64.23 s down. The client and server SHA-256 values matched. |
| Verified internal upload followed by public HTTPS download to Windows, 128 MiB | Download passed in 123.94 s with matching SHA-256. Only the download crossed the Internet. |
| Windows upload through public HTTPS, 128 MiB | Two attempts ended near the 90-second deadline. Neither published a partial file. |
| Controlled incomplete upload | HTTP 503 after 90.03 s with a misleading storage error. Usage stayed unchanged. |
| Declared body length of 128 MiB plus one byte | HTTP 413 before the body was needed. No new entry or revision. |

The server applies a 90-second total read deadline to uploads. At the observed rate, 128 MiB would take about 112 seconds. The incomplete-request experiment supports the deadline as the likely explanation for the failures. The two full attempts ended before an HTTP response could be read. Increasing proxy timeouts alone would leave the server deadline unchanged.

**Remaining acceptance.** Review server, browser and Windows agent timeouts together, then repeat the 128 MiB Internet round trip, stalled transfer, cleanup and over-limit checks. No timeout was changed. The installed agent was outside this trial. Existing data, backups and other services passed post-trial checks.
