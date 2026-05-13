param prefix string
param appServiceHostName string

resource frontDoorProfile 'Microsoft.Cdn/profiles@2023-05-01' = {
  name: '${prefix}-frontdoor'
  location: 'Global'
  sku: {
    name: 'Standard_AzureFrontDoor'
  }
}

resource endpoint 'Microsoft.Cdn/profiles/endpoints@2023-05-01' = {
  parent: frontDoorProfile
  name: '${prefix}-endpoint'
  location: 'Global'
  properties: {
    enabledState: 'Enabled'
  }
}

resource wafPolicy 'Microsoft.Network/FrontDoorWebApplicationFirewallPolicies@2022-05-01' = {
  name: '${prefix}waf'
  location: 'Global'
  sku: {
    name: 'Standard_AzureFrontDoor'
  }
  properties: {
    policySettings: {
      enabledState: 'Enabled'
      mode: 'Prevention'
    }
    managedRules: {
      managedRuleSets: [
        {
          ruleSetType: 'DefaultRuleSet'
          ruleSetVersion: '2.1'
        }
      ]
    }
  }
}

output frontDoorUri string = endpoint.properties.hostName
