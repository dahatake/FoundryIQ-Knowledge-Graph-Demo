targetScope = 'subscription'

@minLength(1)
@maxLength(64)
@description('azd 環境名（リソース名の一意化に使用）')
param environmentName string

@minLength(1)
@description('すべてのリソースを配置するリージョン（Search Serverless / gpt-6.2-sol / Decision が利用可能な japaneast を推奨）')
param location string

@description('azd を実行するユーザー（またはサービスプリンシパル）のオブジェクトID。postprovision スクリプトのデータ投入に使用')
param principalId string = ''

@allowed(['User', 'ServicePrincipal'])
param principalType string = 'User'

@description('gpt-6.2-sol のデプロイ SKU。GlobalStandard のクォータが不足する場合は DataZoneStandard を使用')
@allowed(['GlobalStandard', 'DataZoneStandard'])
param chatSkuName string = 'DataZoneStandard'

@description('gpt-6.2-sol の容量（1 = 1,000 TPM）')
param chatCapacity int = 150

@description('Microsoft-Decision-1.1 の容量')
param decisionCapacity int = 20

@description('デモ端末のアクセス許可 CIDR。preprovision フックが現在の IP を設定')
@minLength(3)
param allowedClientCidr string

@description('請求通貨建ての月額警告予算。USD 等の想定で保守的に50。請求通貨がJPYなら10000に設定可能。強制停止ではない')
param monthlyBudgetAmount int = 50

param budgetStartDate string = utcNow('yyyy-MM-01')

@description('azd deploy 済みのアプリイメージ。空の場合（初回）は公開の初期イメージを使用。再 provision でアプリが初期画面に戻るのを防ぐ')
param webImageName string = ''

@description('Entra 認証用アプリ登録の clientId。空なら認証を使わず allowedClientCidr の IP 制限だけで保護')
param authClientId string = ''

@description('サインインに使う Entra テナント ID。空ならデプロイ先テナント。Microsoft 本社テナントは 72f988bf-86f1-41af-91ab-2d7cd011db47')
param authTenantId string = ''

@description('認証有効時にアプリ側でも許可するメールドメイン')
param allowedEmailDomain string = 'microsoft.com'

var tags = { 'azd-env-name': environmentName, scenario: 'foundry-iq-knowledge-graph-demo' }

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: 'rg-${environmentName}'
  location: location
  tags: tags
}

module resources 'resources.bicep' = {
  name: 'resources'
  scope: rg
  params: {
    environmentName: environmentName
    location: location
    tags: tags
    principalId: principalId
    principalType: principalType
    chatSkuName: chatSkuName
    chatCapacity: chatCapacity
    decisionCapacity: decisionCapacity
    allowedClientCidr: allowedClientCidr
    monthlyBudgetAmount: monthlyBudgetAmount
    budgetStartDate: budgetStartDate
    webImageName: webImageName
    authClientId: authClientId
    authTenantId: empty(authTenantId) ? tenant().tenantId : authTenantId
    allowedEmailDomain: allowedEmailDomain
  }
}

output AZURE_LOCATION string = location
output AZURE_TENANT_ID string = tenant().tenantId
output AZURE_RESOURCE_GROUP string = rg.name
output AZURE_CONTAINER_REGISTRY_ENDPOINT string = resources.outputs.containerRegistryEndpoint
output SEARCH_ENDPOINT string = resources.outputs.searchEndpoint
output SEARCH_SERVICE_NAME string = resources.outputs.searchServiceName
output STORAGE_ACCOUNT_NAME string = resources.outputs.storageAccountName
output STORAGE_RESOURCE_ID string = resources.outputs.storageResourceId
output NSP_PROFILE_ID string = resources.outputs.nspProfileId
output CORPUS_CONTAINER string = resources.outputs.corpusContainer
output FOUNDRY_ACCOUNT_NAME string = resources.outputs.foundryAccountName
output FOUNDRY_ENDPOINT string = resources.outputs.foundryEndpoint
output OPENAI_ENDPOINT string = resources.outputs.openAiEndpoint
output CHAT_DEPLOYMENT string = resources.outputs.chatDeployment
output CHAT_MODEL string = resources.outputs.chatModel
output EMBEDDING_DEPLOYMENT string = resources.outputs.embeddingDeployment
output EMBEDDING_MODEL string = resources.outputs.embeddingModel
output DECISION_DEPLOYMENT string = resources.outputs.decisionDeployment
output IQ_DEPLOYMENT string = resources.outputs.iqDeployment
output IQ_MODEL string = resources.outputs.iqModel
output KNOWLEDGE_SOURCE_NAME string = resources.outputs.knowledgeSourceName
output KNOWLEDGE_BASE_NAME string = resources.outputs.knowledgeBaseName
output GRAPH_NAME string = resources.outputs.graphName
output WEB_URI string = resources.outputs.webUri
output WEB_RESOURCE_ID string = resources.outputs.webResourceId
output WEB_IDENTITY_PRINCIPAL_ID string = resources.outputs.webIdentityPrincipalId
