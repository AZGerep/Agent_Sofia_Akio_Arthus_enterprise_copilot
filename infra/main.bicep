@description('Resource naming prefix.')
param prefix string = 'sofia'

@description('Primary Azure region. Keep France Central for data residency unless governance approves another region.')
param location string = 'francecentral'

@description('Deployment environment.')
@allowed([
  'dev'
  'staging'
  'prod'
])
param environment string = 'staging'

@description('Container image, for example myacr.azurecr.io/agent-sofia:1.0.0')
param containerImage string

@description('Publisher email for operational contact metadata.')
param ownerEmail string = 'admin@gerep.fr'

@description('Optional subnet id for private endpoints. Leave empty only for non-private pilot deployments.')
param privateEndpointSubnetId string = ''

@description('Optional subnet id for App Service VNet integration.')
param appSubnetId string = ''

var name = '${prefix}-${environment}'
var tags = {
  application: 'agent-sofia'
  environment: environment
  owner: ownerEmail
}

resource logAnalytics 'Microsoft.OperationalInsights/workspaces@2022-10-01' = {
  name: '${name}-law'
  location: location
  tags: tags
  properties: {
    sku: {
      name: 'PerGB2018'
    }
    retentionInDays: environment == 'prod' ? 90 : 30
  }
}

resource appInsights 'Microsoft.Insights/components@2020-02-02' = {
  name: '${name}-appi'
  location: location
  tags: tags
  kind: 'web'
  properties: {
    Application_Type: 'web'
    WorkspaceResourceId: logAnalytics.id
  }
}

resource uami 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${name}-uami'
  location: location
  tags: tags
}

resource keyVault 'Microsoft.KeyVault/vaults@2023-07-01' = {
  name: take(replace('${name}-kv', '-', ''), 24)
  location: location
  tags: tags
  properties: {
    tenantId: tenant().tenantId
    sku: {
      family: 'A'
      name: 'standard'
    }
    enableRbacAuthorization: true
    enableSoftDelete: true
    softDeleteRetentionInDays: 90
    enablePurgeProtection: environment == 'prod'
    publicNetworkAccess: empty(privateEndpointSubnetId) ? 'Enabled' : 'Disabled'
    networkAcls: {
      bypass: 'AzureServices'
      defaultAction: empty(privateEndpointSubnetId) ? 'Allow' : 'Deny'
      ipRules: []
      virtualNetworkRules: []
    }
  }
}

resource redisCache 'Microsoft.Cache/redis@2023-08-01' = {
  name: '${name}-redis'
  location: location
  tags: tags
  properties: {
    sku: {
      name: environment == 'prod' ? 'Premium' : 'Standard'
      family: environment == 'prod' ? 'P' : 'C'
      capacity: environment == 'prod' ? 1 : 0
    }
    enableNonSslPort: false
    minimumTlsVersion: '1.2'
    publicNetworkAccess: empty(privateEndpointSubnetId) ? 'Enabled' : 'Disabled'
    redisConfiguration: {
      'maxmemory-policy': 'allkeys-lru'
    }
  }
}

resource redisPrivateEndpoint 'Microsoft.Network/privateEndpoints@2023-05-01' = if (!empty(privateEndpointSubnetId)) {
  name: '${name}-pe-redis'
  location: location
  tags: tags
  properties: {
    subnet: {
      id: privateEndpointSubnetId
    }
    privateLinkServiceConnections: [
      {
        name: 'redis'
        properties: {
          privateLinkServiceId: redisCache.id
          groupIds: [
            'redisCache'
          ]
        }
      }
    ]
  }
}

resource openAi 'Microsoft.CognitiveServices/accounts@2023-05-01' = {
  name: '${name}-openai'
  location: location
  tags: tags
  kind: 'OpenAI'
  sku: {
    name: 'S0'
  }
  properties: {
    customSubDomainName: '${name}-openai'
    publicNetworkAccess: empty(privateEndpointSubnetId) ? 'Enabled' : 'Disabled'
    disableLocalAuth: environment == 'prod'
    networkAcls: {
      defaultAction: empty(privateEndpointSubnetId) ? 'Allow' : 'Deny'
      virtualNetworkRules: []
      ipRules: []
    }
  }
}

resource appPlan 'Microsoft.Web/serverfarms@2023-12-01' = {
  name: '${name}-plan'
  location: location
  tags: tags
  sku: {
    name: environment == 'prod' ? 'P1v3' : 'B1'
    tier: environment == 'prod' ? 'PremiumV3' : 'Basic'
  }
  kind: 'linux'
  properties: {
    reserved: true
  }
}

resource webApp 'Microsoft.Web/sites@2023-12-01' = {
  name: '${name}-api'
  location: location
  tags: tags
  kind: 'app,linux,container'
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${uami.id}': {}
    }
  }
  properties: {
    serverFarmId: appPlan.id
    httpsOnly: true
    virtualNetworkSubnetId: empty(appSubnetId) ? null : appSubnetId
    siteConfig: {
      linuxFxVersion: 'DOCKER|${containerImage}'
      alwaysOn: environment == 'prod'
      ftpsState: 'Disabled'
      minimumTlsVersion: '1.2'
      healthCheckPath: '/health/liveness'
      appSettings: [
        {
          name: 'ENVIRONMENT'
          value: environment == 'prod' ? 'production' : environment
        }
        {
          name: 'AUTH_MODE'
          value: environment == 'prod' ? 'entra_jwt' : 'api_key'
        }
        {
          name: 'KEY_VAULT_URL'
          value: keyVault.properties.vaultUri
        }
        {
          name: 'APPINSIGHTS_INSTRUMENTATIONKEY'
          value: appInsights.properties.InstrumentationKey
        }
        {
          name: 'APPLICATIONINSIGHTS_CONNECTION_STRING'
          value: appInsights.properties.ConnectionString
        }
        {
          name: 'REDIS_HOST'
          value: redisCache.properties.hostName
        }
        {
          name: 'REDIS_PORT'
          value: string(redisCache.properties.sslPort)
        }
        {
          name: 'REDIS_SSL'
          value: 'true'
        }
        {
          name: 'ALLOW_MOCKS'
          value: environment == 'prod' ? 'false' : 'true'
        }
        {
          name: 'USE_MOCK_CONNECTORS'
          value: environment == 'prod' ? 'false' : 'true'
        }
        {
          name: 'ALLOW_DEV_FALLBACKS'
          value: environment == 'prod' ? 'false' : 'true'
        }
      ]
    }
  }
}

resource keyVaultSecretsUser 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(keyVault.id, uami.id, 'Key Vault Secrets User')
  scope: keyVault
  properties: {
    principalId: uami.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', '4633458b-17de-408a-b874-0445c86b69e6')
  }
}

output webAppName string = webApp.name
output webAppDefaultHostName string = webApp.properties.defaultHostName
output managedIdentityClientId string = uami.properties.clientId
output keyVaultUri string = keyVault.properties.vaultUri
output redisHost string = redisCache.properties.hostName
output openAiEndpoint string = openAi.properties.endpoint
