---
title: 'Runbook: postgres-primary - promoting a replica to primary'
doc_type: runbooks
allowed_roles:
- engineering
facts:
  service: postgres-primary
  topic: promoting a replica to primary
  slack_channel: '#oncall-db'
  escalation: page the secondary after 15 minutes
---

## Runbook: postgres-primary - Promoting a Replica to Primary

### Overview
This runbook outlines the steps required to promote a PostgreSQL replica to primary in the event of a failure of the primary database instance. This procedure is critical to ensure the continuity of database services and minimize downtime.

### When to Use This Runbook
Use this runbook when:
- The primary PostgreSQL instance is down or unreachable.
- You have confirmed that the primary cannot be recovered in a reasonable timeframe.

### Prerequisites
1. Access to the PostgreSQL cluster management tools.
2. Appropriate permissions to execute commands on the database instances.
3. Ensure that you are familiar with the architecture of the PostgreSQL instances and their respective roles.
4. Be prepared to monitor the database system and services post-promotion.

### Step-by-Step Commands

1. **Check the Status of the Primary Instance**
   ```bash
   pg_ctl status -D /var/lib/postgres/data
   ```

2. **Verify the Replica is Up-to-Date**
   ```bash
   psql -U admin -c "SELECT pg_last_wal_receive_lsn() AS last_received, pg_current_wal_lsn() AS current FROM pg_stat_replication;"
   ```

3. **Promote the Replica to Primary**
   Identify the replica server's data directory. Then execute:
   ```bash
   pg_ctl promote -D /var/lib/postgres/replica_data
   ```

4. **Verify the Promotion**
   Check the status to confirm the promotion.
   ```bash
   pg_ctl status -D /var/lib/postgres/replica_data
   ```

5. **Update Configuration**
   Modify the database connection settings to point to the new primary. This may involve updating environment variables in your application or configuration files.

6. **Notify Teams**
   Post a notification in the Slack channel `#oncall-db` to inform the team about the promotion and any expected impacts.

### Verification
After promoting the replica:
- Run the following command to verify that the database is functioning correctly:
  ```bash
  psql -U admin -c "SELECT now();"
  ```
- Monitor for any errors in the logs:
  ```bash
  tail -f /var/lib/postgres/data/pg_log/postgresql-*.log
  ```

### Rollback
If the primary cannot be brought back online or the promotion fails:
1. Revert any application connections back to the previous primary, if it becomes available.
2. If the original primary comes back online, consider:
   - Rebuilding it as a replica of the new primary.
   - Ensure data consistency between the two instances.

### Escalation
If the situation does not improve or if you encounter issues during the promotion:
- Page the secondary after 15 minutes if the issues persist and no resolution seems forthcoming. Utilize the established escalation processes to involve senior engineers or database administrators for further assistance.
