---
title: 'Runbook: payments-api - restart and failover procedure'
doc_type: runbooks
allowed_roles:
- engineering
facts:
  service: payments-api
  topic: restart and failover procedure
  slack_channel: '#oncall-payments'
  escalation: page the secondary after 15 minutes
---

## Runbook: payments-api - Restart and Failover Procedure

### Purpose
This runbook outlines the procedure for restarting the payments-api service and executing the failover process in case of service disruption. It is intended for on-call engineers to restore service functionality efficiently and effectively.

### When to Use This Runbook
This runbook should be used when:
- The payments-api service is unresponsive or experiencing significant performance issues.
- There are indications of service degradation that cannot be resolved through normal troubleshooting.
- The service must be restarted or failed over to a secondary instance to ensure continued operation.

### Prerequisites
Before initiating the restart or failover procedure, ensure the following:
- Access to the service's command line interface (CLI).
- Appropriate permissions to restart services.
- Awareness of the current service health and any ongoing incidents.
- Communication with the on-call team via the Slack channel `#oncall-payments`.

### Procedure
1. **Assess the Situation**
   - Check the current status of the payments-api using the command:
     ```bash
     cli payments-api status
     ```
   - Review logs for any error messages or warnings that could indicate the cause of disruption.

2. **Notify the Team**
   - Post a message in the Slack channel `#oncall-payments` to inform other team members of the issue.

3. **Initiate the Restart**
   - Restart the payments-api service using the following command:
     ```bash
     cli payments-api restart
     ```
   - Monitor the output for any errors during the restart process.

4. **Verify Service Status**
   - After restarting, verify that the payments-api is running correctly:
     ```bash
     cli payments-api status
     ```
   - Confirm that the service is responsive by checking the latest payment requests.

5. **Check for Performance Issues**
   - Use the command to fetch performance metrics:
     ```bash
     cli payments-api metrics
     ```
   - Ensure that response times and error rates are within acceptable thresholds.

6. **Failover to Secondary Instance (if needed)**
   - If the payments-api is still unresponsive after the restart, initiate a failover to the secondary instance:
     ```bash
     cli payments-api failover
     ```
   - Monitor the failover process and check for any issues.

7. **Final Verification**
   - After failover, ensure the new instance of payments-api is operational:
     ```bash
     cli payments-api status
     ```
   - Again, check the performance metrics to confirm stability.

### Rollback Procedure
In case the restart or failover does not resolve the issue:
1. **Rollback Failover**
   - If the failover to the secondary instance leads to further issues, revert to the primary instance:
     ```bash
     cli payments-api rollback
     ```
2. **Inform the Team**
   - Communicate the rollback in the Slack channel `#oncall-payments`, detailing the actions taken and current status.

### Escalation
If the payments-api is still experiencing issues after following the restart and failover procedure, escalate the situation by:
1. **Paging the Secondary Engineer**
   - After 15 minutes of unsuccessful attempts to restore the service, page the secondary engineer.
   - Use the following command to trigger the escalation:
     ```bash
     cli escalate --to secondary-engineer
     ```

2. **Provide Context**
   - Include a summary of the actions taken and the current service status in the escalation message.

### Conclusion
Following this runbook will ensure that the payments-api service is managed effectively during disruptions. Always document any anomalies or learnings after the incident for future reference and improvement.
