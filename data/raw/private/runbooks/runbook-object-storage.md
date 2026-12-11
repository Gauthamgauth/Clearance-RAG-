---
title: 'Runbook: object-storage - restoring from backup'
doc_type: runbooks
allowed_roles:
- engineering
facts:
  service: object-storage
  topic: restoring from backup
  slack_channel: '#oncall-storage'
  escalation: page the secondary after 15 minutes
---

## Runbook: object-storage - restoring from backup

### Purpose
This runbook provides detailed instructions for restoring the object-storage service from backup. It is designed for on-call engineers to efficiently recover from incidents where object-storage data is lost or corrupted.

### When to Use This Runbook
Use this runbook when:
- There is evidence that data in object-storage has been lost or corrupted.
- A user reports missing files or data inconsistencies that cannot be resolved through standard troubleshooting.
- You have exhausted all other recovery options available in the company handbook.

### Prerequisites
- Access to the object-storage CLI.
- Necessary permissions to initiate restore operations.
- Familiarity with the backup and restore process of the object-storage service.
- Ensure you are connected to the appropriate network and the service is in a stable state before proceeding with restoration.

### Step-by-Step Commands
1. **Check Current Status**
   - Use the following command to assess the current status of the object-storage service:
     ```
     object-storage status
     ```

2. **Identify the Backup**
   - Determine the most recent valid backup available for restoration:
     ```
     object-storage list-backups
     ```

3. **Initiate Restore Process**
   - Start the restoration process with the identified backup:
     ```
     object-storage restore --backup <backup_id>
     ```

4. **Monitor Restoration Progress**
   - Check the status of the restoration to ensure it is proceeding as expected:
     ```
     object-storage restore-status --backup <backup_id>
     ```

5. **Confirm Restoration Completion**
   - Once the restoration is completed, verify that the restoration was successful:
     ```
     object-storage verify --backup <backup_id>
     ```

6. **Notify Stakeholders**
   - After successful verification, notify relevant stakeholders via the Slack channel:
     ```
     /msg #oncall-storage Restoration of object-storage from backup <backup_id> was successful.
     ```

### Verification
To verify that the restoration has been completed successfully:
- Check the integrity and availability of the restored data by accessing a few key objects within the object-storage.
- Use the following command to validate specific objects:
  ```
  object-storage validate --object <object_key>
  ```

### Rollback
In the case where the restoration does not resolve the issue or causes further complications:
1. **Initiate Rollback**
   - If a rollback is required, revert to the previous state using:
     ```
     object-storage rollback --to <previous_backup_id>
     ```

2. **Verify Rollback Completion**
   - Once the rollback is initiated, verify its success:
     ```
     object-storage verify --backup <previous_backup_id>
     ```

3. **Notify Stakeholders**
   - Inform the team of the rollback status:
     ```
     /msg #oncall-storage Rollback of object-storage to <previous_backup_id> has been completed.
     ```

### Escalation
If the restoration fails or if issues persist beyond the initial recovery attempts:
- Escalate the issue by paging the secondary on-call engineer after 15 minutes of troubleshooting:
  ```
  /page @secondary-oncall
  ```

### Conclusion
This runbook serves as a guide for restoring the object-storage service from backup. Follow the steps closely, and ensure to escalate promptly if issues arise. Always communicate with your team through the designated Slack channel #oncall-storage for updates on the restoration process.
