---
title: 'Runbook: ci-runners - raising cloud quota and draining runners'
doc_type: runbooks
allowed_roles:
- engineering
facts:
  service: ci-runners
  topic: raising cloud quota and draining runners
  slack_channel: '#oncall-ci'
  escalation: page the secondary after 15 minutes
---

## Runbook: ci-runners - Raising Cloud Quota and Draining Runners

### Purpose
This runbook is designed to guide engineers through the process of raising the cloud quota for the `ci-runners` service and safely draining the runners. This is a critical task that ensures the CI/CD pipelines remain operational and that resources are properly managed.

### When to Use This Runbook
Use this runbook when:
- You notice that the current cloud quota for the `ci-runners` service is nearing its limits.
- CI/CD pipeline jobs are failing due to insufficient resources.
- You need to safely drain runners for maintenance or scaling purposes.

### Prerequisites
- Ensure you have access to the cloud management console.
- You must have the necessary permissions to modify cloud quotas.
- Familiarity with the CLI commands for managing `ci-runners`.
- Be logged into the relevant cloud account with sufficient privileges.

### Step-by-Step Commands

1. **Check Current Quota**
   ```bash
   ci-quotas check --service ci-runners
   ```

2. **Identify Runners to Drain**
   ```bash
   ci-runners list --status active
   ```

3. **Begin Draining Runners**
   For each runner you wish to drain:
   ```bash
   ci-runners drain --runner <runner_id>
   ```
   Replace `<runner_id>` with the actual ID of the runner.

4. **Monitor Drain Status**
   ```bash
   ci-runners status --runner <runner_id>
   ```
   Ensure each runner changes to a "draining" status before proceeding.

5. **Request Increase in Cloud Quota**
   If current quota is insufficient, raise a request:
   ```bash
   ci-quotas increase --service ci-runners --amount <desired_amount>
   ```
   Replace `<desired_amount>` with the amount of quota increase required.

6. **Verify Quota Change**
   After the request has been submitted:
   ```bash
   ci-quotas check --service ci-runners
   ```

### Verification
- Ensure that all necessary runners have been drained successfully and are no longer processing jobs.
- Confirm that the cloud quota has been increased by running the quota check command again.
- Check the CI/CD pipelines to ensure they are functioning as expected without errors related to quota.

### Rollback
If there are issues after raising the cloud quota or draining runners:
- **Re-enable any drained runners (if applicable)**:
  ```bash
  ci-runners enable --runner <runner_id>
  ```
- Revert the quota increase request if necessary by contacting the cloud provider's support team.

### Escalation
If the issue persists after following the steps above:
- Page the secondary on-call engineer after 15 minutes if the problem is not resolved.
  - Use the following command in the Slack channel:
    ```bash
    /page @secondary-oncall
    ```
- Provide a detailed explanation of the situation and the steps taken so far.

### Conclusion
Following this runbook will ensure that the `ci-runners` service can efficiently manage its cloud resources while minimizing disruptions to the CI/CD pipelines. Always refer back to this document for a structured approach to raising cloud quotas and draining runners. For any further assistance, please reach out in the Slack channel `#oncall-ci`.
