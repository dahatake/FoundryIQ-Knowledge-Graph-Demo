param environmentName string
param location string
param tags object
param principalId string
param principalType string
param chatSkuName string
param chatCapacity int
param decisionCapacity int
param allowedClientCidr string
param monthlyBudgetAmount int
param budgetStartDate string
param webImageName string
param authClientId string
param authTenantId string
param allowedEmailDomain string

var token = toLower(uniqueString(subscription().id, resourceGroup().id, environmentName))
var chatModel = 'gpt-6.2-sol'
var chatModelVersion = '2026-11-17'
var embeddingModel = 'text-embedding-3-small'
var decisionModel = 'Microsoft-Decision-1.1'
var iqModel = 'gpt-6.1-sol'
var iqModelVersion = '2026-09-29'
var iqCapacity = 150
var corpusContainer = 'corpus'
var knowledgeSourceName = 'ks-supplychain-graph'
var knowledgeBaseName = 'kb-supplychain-graph'
var graphName = 'supplychain'
var useEntraAuth = !empty(authClientId)
var ipRules = [for (cidr, i) in split(allowedClientCidr, ','): {
  name: 'demo-presenter-${i}'
  action: 'Allow'
  ipAddressRange: trim(cidr)
  description: 'Only the demo network may invoke the paid inference APIs.'
}]

resource budget 'Microsoft.Consumption/budgets@2024-08-01' = {
  name: 'demo-monthly'
  properties: {
    amount: monthlyBudgetAmount
    category: 'Cost'
    timeGrain: 'Monthly'
    timePeriod: { startDate: budgetStartDate }
    notifications: {
      actual80: {
        enabled: true
        operator: 'GreaterThanOrEqualTo'
        threshold: 80
        thresholdType: 'Actual'
        contactRoles: ['Owner']
        contactEmails: []
      }
      forecast100: {
        enabled: true
        operator: 'GreaterThanOrEqualTo'
        threshold: 100
        thresholdType: 'Forecasted'
        contactRoles: ['Owner']
        contactEmails: []
      }
    }
  }
}

// ---------- 監視 ----------
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: 'log-${token}'
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    workspaceCapping: { dailyQuotaGb: 1 }
  }
}

// ---------- ストレージ（ナレッジソースの原本） ----------
resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: 'st${token}'
  location: location
  tags: tags
  kind: 'StorageV2'
  sku: { name: 'Standard_LRS' }
  properties: {
    accessTier: 'Hot'
    allowBlobPublicAccess: false
    allowSharedKeyAccess: false
    isHnsEnabled: false // エンティティグラフは HNS 無効が必須
    minimumTlsVersion: 'TLS1_2'
    // 組織ポリシーで公開アクセスは禁止されるため、ネットワーク セキュリティ境界（NSP）で保護する
    publicNetworkAccess: 'SecuredByPerimeter'
  }
}

// ---------- ネットワーク セキュリティ境界（Storage を保護。受信は同一サブスクリプションのマネージド ID と、デプロイ実行者の IP のみ） ----------
resource nsp 'Microsoft.Network/networkSecurityPerimeters@2024-07-01' = {
  name: 'nsp-${token}'
  location: location
  tags: tags
  properties: {}
}

resource nspProfile 'Microsoft.Network/networkSecurityPerimeters/profiles@2024-07-01' = {
  parent: nsp
  name: 'default'
  properties: {}
}

resource nspAllowSubscription 'Microsoft.Network/networkSecurityPerimeters/profiles/accessRules@2024-07-01' = {
  parent: nspProfile
  name: 'allow-subscription-mi'
  properties: {
    direction: 'Inbound'
    subscriptions: [{ id: subscription().id }]
  }
}

resource nspStorage 'Microsoft.Network/networkSecurityPerimeters/resourceAssociations@2024-07-01' = {
  parent: nsp
  name: 'storage'
  properties: {
    privateLinkResource: { id: storage.id }
    profile: { id: nspProfile.id }
    accessMode: 'Enforced'
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
  properties: {
    // エンティティグラフは「初回インデックス前にネイティブ Blob 論理削除が有効」かつ「バージョン管理が無効」が必須
    deleteRetentionPolicy: { enabled: true, days: 7 }
    isVersioningEnabled: false
  }
}

resource corpus 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: corpusContainer
  properties: { publicAccess: 'None' }
}

// ---------- Microsoft Foundry（AI Services + Project + モデル） ----------
resource foundry 'Microsoft.CognitiveServices/accounts@2025-06-01' = {
  name: 'aif-${token}'
  location: location
  tags: tags
  kind: 'AIServices'
  sku: { name: 'S0' }
  identity: { type: 'SystemAssigned' }
  properties: {
    customSubDomainName: 'aif-${token}'
    allowProjectManagement: true
    disableLocalAuth: true
    publicNetworkAccess: 'Enabled'
  }
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2025-06-01' = {
  parent: foundry
  name: 'proj-kgdemo'
  location: location
  identity: { type: 'SystemAssigned' }
  properties: {
    displayName: 'Foundry IQ ナレッジグラフ デモ'
    description: 'サプライチェーン・リコール調査で通常検索とエンティティグラフを比較するデモ'
  }
  dependsOn: [iqDeployment]
}

resource chatDeployment 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = {
  parent: foundry
  name: chatModel
  sku: { name: chatSkuName, capacity: chatCapacity }
  properties: {
    model: { format: 'OpenAI', name: chatModel, version: chatModelVersion }
    versionUpgradeOption: 'NoAutoUpgrade'
  }
}

resource embeddingDeployment 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = {
  parent: foundry
  name: embeddingModel
  sku: { name: 'GlobalStandard', capacity: 150 }
  properties: {
    model: { format: 'OpenAI', name: embeddingModel, version: '1' }
  }
  dependsOn: [chatDeployment]
}

resource decisionDeployment 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = {
  parent: foundry
  name: 'decision-1-1'
  sku: { name: 'GlobalStandard', capacity: decisionCapacity }
  properties: {
    model: { format: 'Microsoft', name: decisionModel, version: '1' }
  }
  dependsOn: [embeddingDeployment]
}

// Foundry IQ 内部（グラフ抽出・クエリ計画）用。ナレッジソース/ベースは現時点で gpt-6.2-sol を受け付けないため、対応最新の gpt-6.1-sol を使う
resource iqDeployment 'Microsoft.CognitiveServices/accounts/deployments@2025-06-01' = {
  parent: foundry
  name: iqModel
  sku: { name: 'GlobalStandard', capacity: iqCapacity }
  properties: {
    model: { format: 'OpenAI', name: iqModel, version: iqModelVersion }
    versionUpgradeOption: 'NoAutoUpgrade'
  }
  dependsOn: [decisionDeployment]
}

// ---------- Foundry IQ（Azure AI Search Serverless） ----------
#disable-next-line BCP081
resource search 'Microsoft.Search/searchServices@2026-11-01' = {
  name: 'srch-${token}'
  location: location
  tags: tags
  sku: { name: 'serverless' }
  identity: { type: 'SystemAssigned' }
  properties: {
    hostingMode: 'Default'
    knowledgeRetrieval: 'free'
    publicNetworkAccess: 'Enabled'
    authOptions: { aadOrApiKey: { aadAuthFailureMode: 'http401WithBearerChallenge' } }
  }
}

// ---------- コンテナー実行基盤 ----------
resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' = {
  name: 'cr${token}'
  location: location
  tags: tags
  sku: { name: 'Basic' }
  properties: { adminUserEnabled: false }
}

resource appIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: 'id-web-${token}'
  location: location
  tags: tags
}

resource containerEnv 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: 'cae-${token}'
  location: location
  tags: tags
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
  }
}

resource web 'Microsoft.App/containerApps@2024-03-01' = {
  name: 'ca-web-${token}'
  location: location
  tags: union(tags, { 'azd-service-name': 'web' })
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: { '${appIdentity.id}': {} }
  }
  properties: {
    managedEnvironmentId: containerEnv.id
    configuration: {
      ingress: {
        external: true
        targetPort: 80
        transport: 'auto'
        allowInsecure: false
        // Entra 認証を有効にしたら、IP ではなくサインイン済みの許可ドメインのユーザーで制限する
        ipSecurityRestrictions: useEntraAuth ? [] : ipRules
      }
      registries: [{ server: registry.properties.loginServer, identity: appIdentity.id }]
    }
    template: {
      containers: [
        {
          name: 'web'
          image: empty(webImageName) ? 'mcr.microsoft.com/azuredocs/containerapps-helloworld:latest' : webImageName
          resources: { cpu: json('0.5'), memory: '1Gi' }
          env: [
            { name: 'AZURE_CLIENT_ID', value: appIdentity.properties.clientId }
            { name: 'SEARCH_ENDPOINT', value: 'https://${search.name}.search.windows.net' }
            { name: 'OPENAI_ENDPOINT', value: 'https://${foundry.name}.openai.azure.com' }
            { name: 'FOUNDRY_ENDPOINT', value: 'https://${foundry.name}.services.ai.azure.com' }
            { name: 'CHAT_DEPLOYMENT', value: chatDeployment.name }
            { name: 'CHAT_MODEL', value: chatModel }
            { name: 'EMBEDDING_DEPLOYMENT', value: embeddingDeployment.name }
            { name: 'DECISION_DEPLOYMENT', value: decisionDeployment.name }
            { name: 'IQ_MODEL', value: iqModel }
            { name: 'KNOWLEDGE_SOURCE_NAME', value: knowledgeSourceName }
            { name: 'KNOWLEDGE_BASE_NAME', value: knowledgeBaseName }
            { name: 'GRAPH_NAME', value: graphName }
            { name: 'ALLOWED_EMAIL_DOMAIN', value: useEntraAuth ? allowedEmailDomain : '' }
          ]
        }
      ]
      scale: { minReplicas: 0, maxReplicas: 2 }
    }
  }
  dependsOn: [acrPull]
}

resource webAuth 'Microsoft.App/containerApps/authConfigs@2024-03-01' = if (useEntraAuth) {
  parent: web
  name: 'current'
  properties: {
    platform: { enabled: true }
    globalValidation: {
      unauthenticatedClientAction: 'RedirectToLoginPage'
      redirectToProvider: 'azureactivedirectory'
      excludedPaths: ['/health']
    }
    identityProviders: {
      azureActiveDirectory: {
        registration: {
          clientId: authClientId
          openIdIssuer: '${environment().authentication.loginEndpoint}${authTenantId}/v2.0'
        }
        validation: { allowedAudiences: [authClientId] }
      }
    }
  }
}

// ---------- RBAC ----------
var roles = {
  storageBlobDataReader: '2a2b9908-6ea1-4ae2-8e65-a410df84e7d1'
  storageBlobDataContributor: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
  cognitiveServicesOpenAIUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
  cognitiveServicesUser: 'a97b65f3-24c7-4388-baec-2e87135dc908'
  searchIndexDataReader: '1407120a-92aa-4202-b7e9-c0e197c71c8f'
  searchIndexDataContributor: '8ebe5a00-799e-43f5-93ac-243d3dce84a7'
  searchServiceContributor: '7ca78c08-252a-4471-8644-bb5ff32d4ba0'
  acrPull: '7f951dda-4ed3-4680-a7ca-43fe172d538d'
}

resource acrPull 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: registry
  name: guid(registry.id, appIdentity.id, roles.acrPull)
  properties: {
    principalId: appIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.acrPull)
  }
}

// Search のマネージド ID：Blob 読み取り + 抽出/埋め込みモデル呼び出し
resource searchToStorage 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: storage
  name: guid(storage.id, search.id, roles.storageBlobDataReader)
  properties: {
    principalId: search.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageBlobDataReader)
  }
}

resource searchToFoundry 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for r in [roles.cognitiveServicesOpenAIUser, roles.cognitiveServicesUser]: {
  scope: foundry
  name: guid(foundry.id, search.id, r)
  properties: {
    principalId: search.identity.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', r)
  }
}]

// アプリのマネージド ID：検索・グラフ照会 + モデル呼び出し
resource appToSearch 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for r in [roles.searchIndexDataReader, roles.searchServiceContributor]: {
  scope: search
  name: guid(search.id, appIdentity.id, r)
  properties: {
    principalId: appIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', r)
  }
}]

resource appToFoundry 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for r in [roles.cognitiveServicesOpenAIUser, roles.cognitiveServicesUser]: {
  scope: foundry
  name: guid(foundry.id, appIdentity.id, r)
  properties: {
    principalId: appIdentity.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', r)
  }
}]

// デプロイ実行者：postprovision でのデータ投入・ナレッジソース作成・ローカル実行用
resource userToSearch 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for r in [roles.searchServiceContributor, roles.searchIndexDataContributor]: if (!empty(principalId)) {
  scope: search
  name: guid(search.id, principalId, r)
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', r)
  }
}]

resource userToStorage 'Microsoft.Authorization/roleAssignments@2022-04-01' = if (!empty(principalId)) {
  scope: storage
  name: guid(storage.id, principalId, roles.storageBlobDataContributor)
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roles.storageBlobDataContributor)
  }
}

resource userToFoundry 'Microsoft.Authorization/roleAssignments@2022-04-01' = [for r in [roles.cognitiveServicesOpenAIUser, roles.cognitiveServicesUser]: if (!empty(principalId)) {
  scope: foundry
  name: guid(foundry.id, principalId, r)
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', r)
  }
}]

output containerRegistryEndpoint string = registry.properties.loginServer
output searchEndpoint string = 'https://${search.name}.search.windows.net'
output searchServiceName string = search.name
output storageAccountName string = storage.name
output storageResourceId string = storage.id
output nspProfileId string = nspProfile.id
output corpusContainer string = corpus.name
output foundryAccountName string = foundry.name
output foundryEndpoint string = 'https://${foundry.name}.services.ai.azure.com'
output openAiEndpoint string = 'https://${foundry.name}.openai.azure.com'
output chatDeployment string = chatDeployment.name
output chatModel string = chatModel
output embeddingDeployment string = embeddingDeployment.name
output embeddingModel string = embeddingModel
output decisionDeployment string = decisionDeployment.name
output iqDeployment string = iqDeployment.name
output iqModel string = iqModel
output knowledgeSourceName string = knowledgeSourceName
output knowledgeBaseName string = knowledgeBaseName
output graphName string = graphName
output webUri string = 'https://${web.properties.configuration.ingress.fqdn}'
output webResourceId string = web.id
output webIdentityPrincipalId string = appIdentity.properties.principalId
