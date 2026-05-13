import re
import logging
import spacy
from typing import Dict, List, Tuple

logger = logging.getLogger(__name__)

class PIIAnonymizer:
    """
    'Diamond Grade' Anonymizer using a Hybrid approach:
    1. Regular Expressions for specific formats (NIR, Emails, Phones, Policy numbers).
    2. Named Entity Recognition (NER) via SpaCy for Entities (Persons, Organizations, Locations).
    """

    PATTERNS = {
        "EMAIL": r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
        "PHONE": r"(?:(?:\+|00)33|0)\s*[1-9](?:[\s.-]*\d{2}){4}",
        "NIR": r"[12]\s*\d{2}\s*\d{2}\s*(?:\d{2}|2[AB])\s*\d{3}\s*\d{3}\s*(?:\d{2})?",
        "POLICY_NUMBER": r"\b[A-Z]{2}\d{6,10}\b",
    }

    def __init__(self, model_name: str = "fr_core_news_sm"):
        self.token_map: Dict[str, str] = {}
        self.reverse_map: Dict[str, str] = {}
        self._token_counter = 0
        
        try:
            self.nlp = spacy.load(model_name)
            logger.info("Loaded SpaCy model=%s", model_name)
        except Exception:
            logger.exception("Failed to load SpaCy model=%s; NER disabled", model_name)
            self.nlp = None

    def anonymize(self, text: str) -> str:
        """
        Anonymizes text using a non-overlapping one-pass replacement strategy.
        """
        if not text:
            return text

        # 1. Identify all candidates (offset, end_offset, original_text, pii_type)
        candidates = []

        # Regex candidates
        for pii_type, pattern in self.PATTERNS.items():
            for m in re.finditer(pattern, text):
                candidates.append((m.start(), m.end(), m.group(), pii_type))

        # NER candidates
        if self.nlp:
            doc = self.nlp(text)
            for ent in doc.ents:
                if ent.label_ in ["PER", "LOC", "ORG"]:
                    candidates.append((ent.start_char, ent.end_char, ent.text, ent.label_))

        # 2. Resolve Overlaps (Prefer longer matches)
        candidates.sort(key=lambda x: (x[0], -(x[1] - x[0])))
        
        final_candidates = []
        last_end = -1
        for start, end, original, pii_type in candidates:
            if start >= last_end:
                final_candidates.append((start, end, original, pii_type))
                last_end = end

        # 3. Build anonymized text from back to front to avoid offset shifts
        final_candidates.sort(key=lambda x: x[0], reverse=True)
        anonymized_text = text
        
        for start, end, original, pii_type in final_candidates:
            if original not in self.reverse_map:
                token = f"[TOKEN_{pii_type}_{self._token_counter}]"
                self.token_map[token] = original
                self.reverse_map[original] = token
                self._token_counter += 1
            
            token = self.reverse_map[original]
            anonymized_text = anonymized_text[:start] + token + anonymized_text[end:]

        return anonymized_text

    def deanonymize(self, text: str) -> str:
        """Restores PII from tokens."""
        restored_text = text
        for token, original in sorted(self.token_map.items(), reverse=True):
            restored_text = restored_text.replace(token, original)
        return restored_text

    def clear(self):
        """Clears the mapping for a new session."""
        self.token_map.clear()
        self.reverse_map.clear()
        self._token_counter = 0
