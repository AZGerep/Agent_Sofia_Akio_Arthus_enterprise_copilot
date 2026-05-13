"""
Azure AI Search Index Setup Script.
Defines the 'Diamond Grade' schema for insurance contracts.
"""

import os
from azure.core.credentials import AzureKeyCredential
from azure.search.documents.indexes import SearchIndexClient
from azure.search.documents.indexes.models import (
    SearchIndex,
    SearchField,
    SearchFieldDataType,
    SimpleField,
    SearchableField,
    VectorSearch,
    HnswAlgorithmConfiguration,
    VectorSearchProfile,
    SemanticConfiguration,
    SemanticPrioritizedFields,
    SemanticField,
    SemanticSearch
)

def create_gerep_index():
    endpoint = os.getenv("AZURE_SEARCH_ENDPOINT")
    key = os.getenv("AZURE_SEARCH_KEY")
    index_name = "gerep-contracts-v1"

    if not endpoint or not key:
        print("AZURE_SEARCH_ENDPOINT or KEY not set. Skipping Azure index creation.")
        return

    client = SearchIndexClient(endpoint, AzureKeyCredential(key))

    # Define Fields
    fields = [
        SimpleField(name="id", type=SearchFieldDataType.String, key=True, sortable=True, filterable=True, facetable=True),
        SearchableField(name="content", type=SearchFieldDataType.String, analyzer_name="fr.microsoft"),
        SearchField(name="content_vector", type=SearchFieldDataType.Collection(SearchFieldDataType.Single),
                    searchable=True, vector_search_dimensions=3072, vector_search_profile_name="myHnswProfile"),
        SearchableField(name="source", type=SearchFieldDataType.String, filterable=True, facetable=True),
        SimpleField(name="page", type=SearchFieldDataType.Int32, filterable=True),
    ]

    # Vector Search Configuration
    vector_search = VectorSearch(
        algorithms=[HnswAlgorithmConfiguration(name="myHnsw")],
        profiles=[VectorSearchProfile(name="myHnswProfile", algorithm_configuration_name="myHnsw")]
    )

    # Semantic Configuration (Vibranium Grade)
    semantic_config = SemanticConfiguration(
        name="my-semantic-config",
        prioritized_fields=SemanticPrioritizedFields(
            title_field=SemanticField(field_name="source"),
            content_fields=[SemanticField(field_name="content")]
        )
    )

    # Create Index object
    index = SearchIndex(
        name=index_name,
        fields=fields,
        vector_search=vector_search,
        semantic_search=SemanticSearch(configurations=[semantic_config])
    )

    print(f"Creating index {index_name}...")
    client.create_or_update_index(index)
    print("Index created successfully.")

if __name__ == "__main__":
    create_gerep_index()
