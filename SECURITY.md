# Security

## Reporting a problem

Please report security issues privately through GitHub's
[private vulnerability reporting](../../security/advisories/new) rather than a public issue. Include the steps to
reproduce and what an attacker could do. You should hear back within a week.

## Scope

PayFlow is a portfolio project that runs on synthetic data. Useful reports include:

- a way to get an invoice approved or paid that the rules should hold or reject (including through text inside a
  document, or by bypassing the two-approver rule or the re-check before payment);
- a way for an agent or a client to write to the ERP through MCP;
- authentication or authorisation flaws in the approval API or the A2A service;
- leaks of secrets, tokens or uploaded files.

Please do not run load tests or automated scanners against the public demo, and do not upload real invoices to it.

## How the project protects itself

- Agents reach the ERP only through read tools backed by a read-only database role.
- The policy service requires a bearer token; the coordinator verifies every answer against a versioned contract.
- Approver tokens are HMAC-signed and expire; a person cannot approve the same invoice twice.
- Uploads are checked for type, size, page count and content before anything reads them; files are served back with
  a sandboxing content-security policy.
- Logs mask bank account numbers, GSTINs, PANs and email addresses.
- Secrets live in environment variables or Secret Manager; CI runs gitleaks over the full history.
