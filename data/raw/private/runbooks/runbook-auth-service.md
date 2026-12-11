---
title: 'Runbook: auth-service - rotating signing keys safely'
doc_type: runbooks
allowed_roles:
- engineering
facts:
  service: auth-service
  topic: rotating signing keys safely
  slack_channel: '#oncall-identity'
  escalation: page the secondary after 15 minutes
---

## Runbook: auth-service - Rotating Signing Keys Safely

### Purpose
This runbook provides detailed instructions for safely rotating signing keys in the `auth-service`. It is intended to be used by on-call engineers when there is a need to enhance security by updating signing keys.

### When to Use This Runbook
- When it is time to rotate signing keys as part of routine security practices.
- When a signing key has been compromised or is suspected to be compromised.
- When instructed to do so by a security audit or compliance report.

### Prerequisites
- Access to the `auth-service` deployment environment.
- Necessary permissions to execute CLI commands related to key management.
- Familiarity with the company's security policies and key management practices.
- Access to the Slack channel `#oncall-identity` for coordination with the on-call team.

### Step-by-Step Commands

1. **Notify the Team**  
   Send a message to `#oncall-identity` informing them of the scheduled key rotation.

   ```bash
   slack send "#oncall-identity" "Starting the signing key rotation for auth-service."
   ```

2. **Backup Current Signing Keys**  
   Create a backup of the current signing keys to ensure that you can revert if necessary.

   ```bash
   auth-service backup-keys --output backup_keys_$(date +%Y%m%d%H%M%S).json
   ```

3. **Generate New Signing Keys**  
   Generate new signing keys for the `auth-service`.

   ```bash
   auth-service generate-keys --output new_signing_keys.json
   ```

4. **Update the Service Configuration**  
   Update the service configuration to use the new signing keys.

   ```bash
   auth-service update-config --key-file new_signing_keys.json
   ```

5. **Deploy Changes**  
   Deploy the changes to the authentication service to ensure it uses the new keys.

   ```bash
   auth-service deploy --config new_config.json
   ```

6. **Verify Deployment**  
   Verify that the `auth-service` is running with the new signing keys by checking the service status.

   ```bash
   auth-service status
   ```

7. **Test Functionality**  
   Perform a series of tests to ensure that the authentication process is functioning correctly with the new keys.

   ```bash
   auth-service test-auth --key-file new_signing_keys.json
   ```

8. **Notify Completion**  
   Once verification is complete, notify the team in the `#oncall-identity` channel that the key rotation has been successfully completed.

   ```bash
   slack send "#oncall-identity" "Signing key rotation for auth-service completed successfully."
   ```

### Verification
- Confirm that the service status indicates it is healthy and operational.
- Ensure that test authentication requests succeed without errors.
- Check logs for any anomalies during the transition to the new signing keys.

### Rollback
If any issues arise during the key rotation process, execute the following steps to rollback:

1. **Restore Previous Signing Keys**  
   Restore the previous signing keys from the backup created earlier.

   ```bash
   auth-service restore-keys --input backup_keys_<timestamp>.json
   ```

2. **Update the Service Configuration**  
   Revert the service configuration back to use the old signing keys.

   ```bash
   auth-service update-config --key-file backup_keys_<timestamp>.json
   ```

3. **Redeploy Changes**  
   Redeploy the service with the reverted configuration.

   ```bash
   auth-service deploy --config reverted_config.json
   ```

4. **Notify Team of Rollback**  
   Inform the team in the `#oncall-identity` channel of the rollback.

   ```bash
   slack send "#oncall-identity" "Rollback to previous signing keys completed for auth-service due to issues with new keys."
   ```

### Escalation
If problems persist after the rollback or if any critical issues arise:

- Page the secondary on-call engineer after 15 minutes for assistance.
- Provide details about the actions taken and any error messages encountered.
  
```bash
pagerduty page --user secondary --message "Assistance needed for auth-service signing key rotation issues."
```

### Conclusion
Follow these steps to safely rotate signing keys in the `auth-service`. Always ensure clear communication with the on-call team and adhere to security policies throughout the process.
