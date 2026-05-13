import os
import sys
import logging

# Setup logging to see SpaCy messages
logging.basicConfig(level=logging.INFO)

# Ensure parallel structure imports work
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from src.utils.anonymization import PIIAnonymizer

def test_ner_anonymization():
    print("=== Testing Diamond Grade NER Anonymizer ===")
    
    # Initialize (should load fr_core_news_sm)
    anonymizer = PIIAnonymizer()
    
    test_cases = [
        "Je m'appelle Sophie Martin et j'habite à Lyon.",
        "Mon conseiller chez Gerep est Jean-Luc Picard.",
        "L'entreprise Entreprise Alpha a envoyé un dossier pour l'assuré Marc Durant.",
        "Cédric Vial travaille à Marseille pour la société Allianz.",
        "Voici mon NIR: 1 85 02 75 123 456 78 et mon mail sophie.martin@gmail.com"
    ]
    
    for i, text in enumerate(test_cases):
        print(f"\nTest {i+1} Original: {text}")
        anonymized = anonymizer.anonymize(text)
        print(f"Test {i+1} Anonymized: {anonymized}")
        
        # Verify deanonymization
        restored = anonymizer.deanonymize(anonymized)
        print(f"Test {i+1} Restored:   {restored}")
        
        if text == restored:
            print("Status: SUCCESS (Integrity preserved)")
        else:
            print("Status: FAILURE (Integrity lost)")
            
    # Check tokens
    print(f"\nTotal unique tokens generated: {len(anonymizer.token_map)}")
    for token, original in anonymizer.token_map.items():
        print(f"  {token} -> {original}")

if __name__ == "__main__":
    test_ner_anonymization()
