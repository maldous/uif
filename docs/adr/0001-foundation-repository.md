# ADR 0001: Separate UIF foundation repository

Status: current scoped foundation decision.

UIF maintains shared infrastructure, policy and delivery integration in
`maldous/uif`. Each product retains its own repository, instructions,
dependency contracts, data custody and delivery authority. Each product can
build and run independently of UIF. The assigned Cloud infrastructure role
retains its own repository and provider obligations under the
[environment profiles](../agents/environment-profiles.json).

UIF uses native Linear for intake and GitHub for source integration. The
[architecture](../architecture.md) defines the coordinator and its acceptance
boundaries. Preserve reviewed Git history and historical operations in their
original custody. Keep private product histories, datasets, credentials and
provider details with their respective owners.

Use current authorized source and an isolated branch or checkout for changes.
Verify publication, installation, actual use and destination acceptance
separately.
