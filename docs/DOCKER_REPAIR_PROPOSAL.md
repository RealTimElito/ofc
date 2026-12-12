# Docker repair proposal — approval required, not applied

Container-level `no-new-privileges:true` is mandatory per the operator decision. The tested entrypoint workaround is diagnostic and cannot close this gate. No host configuration, daemon, firewall, AppArmor policy or existing workload has been changed.

## Observed failure and scope

Spock runs Snap Docker Engine 29.8.0 on Linux 6.17.0-41-generic, with Docker data under `/var/snap/docker/common/var-lib-docker`. The strict migration container exits 255 with `exec /usr/local/bin/python: operation not permitted`. Kernel audit identifies an AppArmor transition from `snap.docker.dockerd` to `docker-default` denied because of NNP. The same constraint applies to API and UI launches. See the minimal matrix, Compose error and kernel records under `evidence/followup/` and `SPOCK_QUALIFICATION.md`.

Tested corrections: disabling other restrictions does not repair NNP; stacking profiles starts a tiny Python process but breaks SQLite locking and nginx IPC/stop in the full stack. Entry-point NNP after the transition works for the application but does not meet the container-level requirement. No tested container-only change satisfies the production requirement. Loading or weakening host AppArmor policy was not attempted.

## Proposed supported correction

Move the Docker runtime from the Snap confinement path to the vendor-supported native Docker Engine package, retaining docker-default AppArmor and OCI container-level NNP. This addresses the observed confinement transition without weakening OFC's production security options. It is the proposed packaging correction, **not yet installed or validated on this host**. Obtain operator approval and a maintenance window before any package/service change. Review the current [Docker Ubuntu installation instructions](https://docs.docker.com/engine/install/ubuntu/) and exact supported host/package versions at execution time.

1. Rehearse native Docker on an isolated prepared replacement host/VM first. Load the preserved candidate images and synthetic fixture; run the unmodified production Compose with NNP true, no Snap overlay. Require migrate/API/UI startup, `/proc/1/status` NNP=1, `HostConfig.SecurityOpt` true, UID/caps/seccomp/AppArmor verification, parser subprocesses, restart, stop and recovery. Archive evidence and package versions. Do not repair Spock as a side effect of this rehearsal.
2. Before a Spock change, inventory **all** existing containers, mounts, images, networks, restart policies, Compose/systemd owners, daemon configuration and dependent clients. Selected read-only inventory is already captured in `evidence/followup/docker-repair-inventory.json`; recheck at execution time. Export needed images and tested backups. Snapshot or preserve the Snap data directory offline; never let a new daemon adopt it in-place.
3. In the approved outage, stop only inventoried Docker-managed workloads through their owners, then stop/disable the Snap Docker service. Preserve its packages, configuration and data for rollback. Install the approved native Engine package and use a **new data root**; do not operate two daemons against the same socket, network rules, volumes or data directory. Recreate only approved workloads from reviewed definitions and restored copies. Do not copy opaque storage-engine state between versions.
4. Review the daemon's proposed network-chain changes alongside the separate OFC firewall plan before starting it on Spock. Existing MicroK8s/libvirt/other forwarding rules must be preserved. Neither Docker-generated rules nor a blanket firewall flush are pre-approved. Do not bind OFC's final TCP 443 listener over an existing ingress; its owner must approve routing.
5. Repeat the strict trial, final /32 client tests, default-deny egress, isolated DB and intended-model destination checks, reboot persistence, backup/restore and independent review. Only then consider the separate production-deployment decision.

Affected services: OFC `migrate`, `api`, `ui`; a host packaging change also affects **every Docker workload and Docker client on Spock**, not merely OFC. Healthy non-Docker services, production data and Spockify must remain under their existing owners' control. The proposal does not authorize stopping them.

## Rollback

If native runtime qualification fails, stop its recreated workloads and daemon, preserve new logs/data, restore the saved network policy under operator control, and re-enable the preserved Snap service with its original socket/data/configuration. Restore inventoried workloads from their unchanged definitions or verified backups. Do not run both engines on the original data. Verify each owner's service before ending the outage. OFC remains undeployed/blocked because returning to Snap also returns the strict-NNP failure. No rollback path relies on disabling NNP in production.

Approval needed: a prepared rehearsal host, named host/network operator, approved native package version, inventory/backup acceptance, maintenance and rollback window, and explicit authorization for the listed package/service/network changes. No approval is implied by supplying qualification targets.
