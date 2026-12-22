# Container runtime trial

**22 December 2026 · Public summary.** The operator used the [official Docker repository for Ubuntu](https://docs.docker.com/engine/install/ubuntu/) and verified package origin and the proposed dependency transaction. The approved trial used Docker Engine and CLI 29.10.2, Compose 5.8.1, Buildx 0.39.1 and containerd 2.4.3. These are historical test versions. Review security updates before deployment.

Automatic starts were blocked during installation. The daemon configuration passed validation before the first controlled start. The test disabled the default bridge, retained Docker firewall management and preserved the existing forwarding policy. The daemon remained local. Services were enabled and active. Startup after an actual host reboot was not tested.

The initial registry request returned HTTP 429. Official Hello World and BusyBox images from an alternative official distribution channel ran successfully. The host network namespace matched in host mode and differed with networking disabled. Temporary containers and images were removed. Docker created its own filter and NAT chains. Existing routes, forwarding settings, listeners and unrelated services passed comparison with the baseline.

For rollback, preserve workloads and data, verify recovery access and check for other runtime consumers. Stop only the approved units, review the simulated package removal and verify network and service behavior again. Do not flush host firewall rules or prune unrelated data. See the [initial application trial](VPS_OFFICEBRIDGE_REPORT.md).
