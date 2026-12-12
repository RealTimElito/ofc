# Spock startup and network qualification

Reference commit and artifacts are preserved in `/home/tim/gigglebyte/ofc-hardening`. Follow-up work is on `codex/qualification-followup` in a separate worktree. No host firewall, Docker daemon, AppArmor policy or production service was changed.

## Startup failure and smallest working correction

With the reference `compose.production.yml`, the first affected service is the one-shot `migrate` service. It exits 255 before Python starts:

```
exec /usr/local/bin/python: operation not permitted
```

A minimal `docker run --network none --user 10001:10001 --security-opt no-new-privileges:true ofc-api:e99ef658b89ec75b5f21875a87385216251925f5 python -c 'print(123)'` reproduces it. The kernel records `apparmor="DENIED" operation="exec" info="no new privs" profile="snap.docker.dockerd" target="docker-default"`. Non-root, read-only and capability-drop controls independently work. Disabling AppArmor for that container also fails the NNP transition. The restriction affects starting API/UI processes too; migration encounters it first.

This is the [documented Snap Docker AppArmor limitation](https://github.com/canonical/docker-snap), rather than an application migration failure. The [kernel NNP documentation](https://docs.kernel.org/userspace-api/no_new_privs.html) explains why security-profile transitions can be constrained.

Stacking the existing Snap profile with docker-default allowed a minimal Python process to start, with both profiles enforced and NNP=1. It failed the full application: Snap denies SQLite locks at `/data`, and nginx/BusyBox Unix-socket IPC. Relocating SQLite into a permitted home path resolved only the first problem. **The stacked-profile experiment is rejected**, preserved in `evidence/followup/rejected-stacked-profile.yml` and kernel logs. Its disposable containers required direct termination after the stacked profile also impeded Docker stop; no production container was involved.

The follow-up `compose.snap.yml` instead allows Docker's ordinary transition to docker-default, then uses the existing `setpriv --no-new-privs` utility before executing each application process. It wraps migration, API, nginx and their health checks. Capabilities, UID, seccomp, read-only root and networks remain as in the production profile. The trial checks `/proc/1/status`, `/proc/1/attr/current`, the migration process, image IDs and port bindings. Descendants inherit NNP, which cannot be unset.

**Security distinction:** Docker inspect reports `no-new-privileges:false` for this overlay. The workload and wrapped probes report `NoNewPrivs: 1`. An unwrapped administrative `docker exec` bypasses the entrypoint and will not automatically receive NNP; use `docker compose exec -T api setpriv --no-new-privs -- ...` (UI: `/bin/busybox setpriv --no-new-privs ...`). Docker administrators already control container launch. The operator now requires container-level NNP; this process-level workaround is diagnostic only and cannot be used to qualify production. The original strict production Compose is unchanged. Container-level NNP is mandatory, so the remaining action is a separately planned Docker packaging/host-policy repair and a repeat of strict qualification; no such change has been applied.

## Firewall proposal — not applied

At inspection, `DOCKER-USER` had no rules and UFW was inactive. API has no published host port and the default internal network denies its Internet probe. UI has a normal ingress bridge so replies to published HTTPS work; that bridge also permits unsolicited egress unless the host filters it. The evidence records a UI HTTPS egress probe. Application destination validation does not substitute for host enforcement.

| Direction | Required rule | Qualification |
|---|---|---|
| Approved client CIDR → Spock published HTTPS | Allow TCP to the selected LAN address and port (TCP 443 at the approved HTTPS ingress); reject other source networks for that mapping | Disposable random HTTPS port tested from Spark `192.168.3.106`, on current flat `192.168.3.0/24`; confirmed test-client /32s, production CIDR, TCP 443 ingress and denied-client tests remain open |
| UI → API | Allow only private-bridge TCP 8000 and required Docker DNS | No backend host port; HTTPS workflow exercises private proxy |
| UI ingress bridge → external networks | Allow ESTABLISHED/RELATED replies; deny NEW egress | Required rule is absent; not qualified |
| API egress bridge → model | Allow only approved endpoint IP and TCP port, after endpoint verification | `compose.egress.yml` reserves API `172.30.96.2/29`; do not enable before policy approval |
| API egress bridge → database | Allow exact approved DB IP:port, with source-side read-only account | Final destinations require owner inventory |
| API → DNS | Only operator resolver if names are needed; otherwise use fixed approved addresses | Do not permit arbitrary external DNS |
| External clients → API/DB/internal bridge | Deny; no API port publication | Inspect confirms no published API port; routed/other-VLAN denial trial remains open |

Proposed implementation for review: allocate a non-overlapping ingress subnet and fixed UI address; add an OFC-specific chain reached from `DOCKER-USER` before permissive rules. Scope inbound rules using conntrack original destination/address/port (Docker DNAT already occurred), permit approved client sources, then drop other sources for that mapping. Match the fixed UI ingress source for its NEW-egress deny. Match `172.30.96.2` for exact model/DB destination allows followed by a deny. Preserve established replies. Apply equivalent IPv6 policy or explicitly keep this deployment IPv4-only; test final listener exposure. Check existing Docker/MicroK8s/libvirt chains before insertion, save a rollback ruleset, and qualify persistence after reboot. Do not blanket-drop traffic for other workloads. This is a proposal, not an installed firewall.

Supply confirmed test-client /32s, production CIDR and destinations, and approve the TCP 443 ingress integration and maintenance window before an operator renders/applies concrete rules. Then test allowed and disallowed clients, UI/API arbitrary egress, model/DB allowlist access, HTTPS/restart and firewall persistence. An actual denied-source host/VLAN was not available in this session.
