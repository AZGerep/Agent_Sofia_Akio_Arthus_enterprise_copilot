// Phase 11: Deep Health Monitoring - Azure Monitor Alert Rules
// Alert configuration for runtime metrics and health checks

param prefix string = 'sofia'
param location string = 'francecentral'

// Existing Application Insights resource ID (from main.bicep)
// reference: output from main.bicep would be linked here in real deployment
param appInsightsId string = ''

// Resource ID for the API App (Sofia)
param apiAppId string = ''


// --- LATENCY p95 ALERT ---
// Alert when p95 latency exceeds 2 seconds (2000ms)
resource latencyP95Alert 'Microsoft.Insights/scheduledQueryRules@2021-08-01' = {
  name: '${prefix}-latency-p95-alert'
  location: location
  properties: {
    displayName: 'Sofia Latency p95 > 2s'
    description: 'Alert when cognitive hub p95 latency exceeds 2 seconds'
    severity: 2  // Warning
    enabled: true
    windowSize: 'PT5M'  // 5 minutes
    evaluationFrequency: 'PT1M'  // Every 1 minute
    criteria: {
      allOf: [
        {
          query: 'customMetrics | where name startswith "latency." | summarize p95=percentile(value, 95) by bin(timestamp, 1m) | where p95 > 2000'
          timeAggregation: 'Average'
          operator: 'GreaterThan'
          threshold: 2000
        }
      ]
    }
    autoMitigate: true
    skipMediaValidation: false
  }
}

// --- ERROR RATE ALERT ---
// Alert when error rate exceeds 5%
resource errorRateAlert 'Microsoft.Insights/scheduledQueryRules@2021-08-01' = {
  name: '${prefix}-error-rate-alert'
  location: location
  properties: {
    displayName: 'Sofia Error Rate > 5%'
    description: 'Alert when error rate exceeds 5% over 5 minutes'
    severity: 2  // Warning
    enabled: true
    windowSize: 'PT5M'
    evaluationFrequency: 'PT1M'
    criteria: {
      allOf: [
        {
          query: 'customMetrics | where name == "error.count" | summarize error_count=sum(value) by bin(timestamp, 5m) | join kind=outer (customMetrics | where name == "request.count" | summarize total_requests=sum(value) by bin(timestamp, 5m)) on timestamp | extend error_rate=error_count/total_requests | where error_rate > 0.05'
          timeAggregation: 'Total'
          operator: 'GreaterThan'
          threshold: 0.05
        }
      ]
    }
    autoMitigate: true
  }
}

// --- HEALTH CHECK FAILURE ALERT ---
// Alert when /health/deep returns non-200
resource healthCheckFailureAlert 'Microsoft.Insights/scheduledQueryRules@2021-08-01' = {
  name: '${prefix}-health-check-failure'
  location: location
  properties: {
    displayName: 'Sofia Health Check Failed'
    description: 'Alert when health endpoint returns degraded or unhealthy status'
    severity: 1  // High
    enabled: true
    windowSize: 'PT5M'
    evaluationFrequency: 'PT1M'
    criteria: {
      allOf: [
        {
          query: 'requests | where name == "GET /health/deep" | where success == false or resultCode >= 300 | summarize count() by bin(timestamp, 5m) | where count > 0'
          timeAggregation: 'Count'
          operator: 'GreaterThan'
          threshold: 0
        }
      ]
    }
    autoMitigate: false  // Keep alerting until manual intervention
  }
}

// --- LATENCY p99 CRITICAL ALERT ---
// Critical alert when p99 latency exceeds 5 seconds
resource latencyP99CriticalAlert 'Microsoft.Insights/scheduledQueryRules@2021-08-01' = {
  name: '${prefix}-latency-p99-critical'
  location: location
  properties: {
    displayName: 'Sofia Latency p99 > 5s (Critical)'
    description: 'Critical alert when p99 latency exceeds 5 seconds'
    severity: 0  // Critical
    enabled: true
    windowSize: 'PT5M'
    evaluationFrequency: 'PT1M'
    criteria: {
      allOf: [
        {
          query: 'customMetrics | where name startswith "latency." | summarize p99=percentile(value, 99) by bin(timestamp, 1m) | where p99 > 5000'
          timeAggregation: 'Average'
          operator: 'GreaterThan'
          threshold: 5000
        }
      ]
    }
    autoMitigate: false
  }
}

// --- COST THRESHOLD ALERT ---
// Alert when daily cost exceeds $10
resource costThresholdAlert 'Microsoft.Insights/scheduledQueryRules@2021-08-01' = {
  name: '${prefix}-cost-threshold'
  location: location
  properties: {
    displayName: 'Sofia Daily Cost > $10'
    description: 'Alert when daily accumulated cost exceeds $10'
    severity: 2
    enabled: true
    windowSize: 'PT24H'
    evaluationFrequency: 'PT1H'
    criteria: {
      allOf: [
        {
          query: 'customMetrics | where name == "cost_usd" | summarize sum(value) by bin(timestamp, 24h) | where sum > 10'
          timeAggregation: 'Sum'
          operator: 'GreaterThan'
          threshold: 10
        }
      ]
    }
    autoMitigate: true
  }
}


// --- ACTION GROUP FOR EMAIL NOTIFICATIONS ---
resource emailActionGroup 'Microsoft.Insights/actionGroups@2023-01-01' = {
  name: '${prefix}-sre-alerts'
  location: location
  properties: {
    groupKind: 'Collection'
    enabled: true
    emailReceivers: [
      {
        name: 'SRE Team'
        emailAddress: 'sre-alerts@gerep.fr'
        useCommonAlertSchema: true
      }
    ]
  }
}

// Link action group to alerts
resource linkLatencyAlertToAction 'Microsoft.Insights/scheduledQueryRules/actionGroups@2021-08-01' = {
  parent: latencyP95Alert
  name: 'linkToSRE'
  properties: {
    actionGroupId: emailActionGroup.id
  }
}

resource linkErrorAlertToAction 'Microsoft.Insights/scheduledQueryRules/actionGroups@2021-08-01' = {
  parent: errorRateAlert
  name: 'linkToSRE'
  properties: {
    actionGroupId: emailActionGroup.id
  }
}

resource linkHealthAlertToAction 'Microsoft.Insights/scheduledQueryRules/actionGroups@2021-08-01' = {
  parent: healthCheckFailureAlert
  name: 'linkToSRE'
  properties: {
    actionGroupId: emailActionGroup.id
  }
}

resource linkCriticalAlertToAction 'Microsoft.Insights/scheduledQueryRules/actionGroups@2021-08-01' = {
  parent: latencyP99CriticalAlert
  name: 'linkToSRE'
  properties: {
    actionGroupId: emailActionGroup.id
  }
}

resource linkCostAlertToAction 'Microsoft.Insights/scheduledQueryRules/actionGroups@2021-08-01' = {
  parent: costThresholdAlert
  name: 'linkToSRE'
  properties: {
    actionGroupId: emailActionGroup.id
  }
}


// --- OUTPUTS ---
output latencyAlertName string = latencyP95Alert.name
output errorRateAlertName string = errorRateAlert.name
output healthCheckAlertName string = healthCheckFailureAlert.name
output criticalAlertName string = latencyP99CriticalAlert.name
output actionGroupName string = emailActionGroup.name