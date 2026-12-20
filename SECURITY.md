# Security Policy

## Reporting a vulnerability

Please **do not** open a public issue.

Use GitHub's private vulnerability reporting on this repository: **Security** tab → *Report a vulnerability*. That opens a private advisory only the maintainer can see.

Include what you did, what happened, and the version or commit. If the issue involves a credential, report the **location** (file and line), never the value.

## Scope

In scope: anything that lets an attacker read another user's data, execute code, or reach a network resource they should not. For the iOS client that includes Keychain handling, request signing and command authorisation. For the automation tools it includes command execution and file handling.

Out of scope: rate limits of third-party services, missing hardening headers on static pages, and reports produced only by a scanner with no demonstrated impact.

## What this project does not store

No credentials are committed to these repositories, and no maintainer-operated server receives user data. If you find something that looks like a key in a commit, treat it as compromised and report it privately — it will be rotated, not deleted quietly.
