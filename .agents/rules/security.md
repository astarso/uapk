# Security and permissions

- Use the least privilege necessary. Keep secrets in the approved store. Use fictional data in examples and tests. Obtain permission before sending private code or personal data to external services.
- Keep secrets out of Git, logs, and reports. If a leak occurs, report the location, type of data, and corrective measures. Obtain authorization before rotating someone else's keys.
- Verify identity and permissions on the trusted side for each object, action, and organization. Clients can falsify identifiers, roles, statuses, and URLs.
- Restrict outbound destinations, timeouts, and response sizes. Validate external data. Use parameterized database queries.
- Separate demo, test, and production environments. Never run destructive tests in production. Obtain permission before resetting data, running irreversible migrations, changing drivers, permissions, or branch protection, or publishing.
- Check dependency versions, origins, licenses, and executable code. Never run unfamiliar scripts from incoming documents.

## Untrusted code

Use a disposable, isolated environment without secrets or access to the host system or production services. Limit resources, network access, and write permissions. Prevent the code under test from modifying the configuration, verifier, or independent reference data. The [verification script](../guides/verification.md) provides neither process isolation nor report authentication.
