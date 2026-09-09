// Smart Capture on Azure: everything the app needs, in one resource group.
// Deploy with `azd up` (see README), or:
//   az deployment sub create -l eastus -f infra/main.bicep -p environmentName=smartcapture location=eastus
targetScope = 'subscription'

@minLength(1)
@maxLength(40)
@description('Name of the environment; used for the resource group and resource names.')
param environmentName string

@minLength(1)
@description('Primary region for all resources.')
param location string

@description('Region for Azure OpenAI. Model availability differs by region.')
param openAiLocation string = location

@description('Azure AI Search tier. Only one free search service is allowed per subscription.')
@allowed(['free', 'basic'])
param searchSku string = 'free'

@description('Document Intelligence tier. F0 is free (500 pages/month); one F0 per subscription.')
@allowed(['F0', 'S0'])
param documentIntelligenceSku string = 'F0'

@description('Speech tier. F0 is free (5 audio hours/month); one F0 per subscription.')
@allowed(['F0', 'S0'])
param speechSku string = 'F0'

param chatModelName string = 'gpt-5-mini'
param chatModelVersion string = '2025-08-07'
param chatDeploymentSku string = 'GlobalStandard'
@description('Chat model capacity in thousands of tokens per minute.')
param chatCapacity int = 20

param embeddingModelName string = 'text-embedding-3-small'
param embeddingModelVersion string = '1'
param embeddingDeploymentSku string = 'GlobalStandard'
param embeddingCapacity int = 20

@secure()
@description('Optional code the web app asks for before calling the API. Leave empty for no check.')
param appAccessCode string = ''

var tags = { 'azd-env-name': environmentName }

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: 'rg-${environmentName}'
  location: location
  tags: tags
}

module resources 'resources.bicep' = {
  name: 'smartcapture-resources'
  scope: rg
  params: {
    location: location
    openAiLocation: openAiLocation
    tags: tags
    resourceToken: toLower(uniqueString(subscription().id, environmentName, location))
    searchSku: searchSku
    documentIntelligenceSku: documentIntelligenceSku
    speechSku: speechSku
    chatModelName: chatModelName
    chatModelVersion: chatModelVersion
    chatDeploymentSku: chatDeploymentSku
    chatCapacity: chatCapacity
    embeddingModelName: embeddingModelName
    embeddingModelVersion: embeddingModelVersion
    embeddingDeploymentSku: embeddingDeploymentSku
    embeddingCapacity: embeddingCapacity
    appAccessCode: appAccessCode
  }
}

output AZURE_LOCATION string = location
output AZURE_RESOURCE_GROUP string = rg.name
output FUNCTION_APP_NAME string = resources.outputs.functionAppName
output WEB_APP_URL string = '${resources.outputs.functionAppUrl}/api/ui'
