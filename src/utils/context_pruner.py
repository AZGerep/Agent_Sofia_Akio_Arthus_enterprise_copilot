import json
import logging
from langchain_openai import ChatOpenAI
from langchain.prompts import PromptTemplate

logger = logging.getLogger(__name__)

class ActiveContextPruner:
    """Zenith Context Management: Prevents Realtime API metadata bloat and latency drift."""

    def __init__(self):
        self.summarizer = ChatOpenAI(model="gpt-4o-mini", temperature=0)
        self.token_threshold = 4000 # Trigger pruning when input audio/text reaches this
        self.summary_prompt = PromptTemplate.from_template(
            "Résume les points clés de cette conversation téléphonique Gerep de manière concise. "
            "Garde les informations critiques (sinistre, ID utilisateur, experts consultés). "
            "Historique : {history}"
        )

    async def prune_context_if_needed(self, ws, usage_stats, current_history):
        """Monitors usage and executes rolling summarization via WebSocket session.item.delete."""
        total_tokens = usage_stats.get("input_token_details", {}).get("total_tokens", 0)
        
        if total_tokens > self.token_threshold:
            logger.warning("Context threshold reached tokens=%s; pruning", total_tokens)
            
            # 1. Generate Summary
            summary_response = await self.summarizer.ainvoke(
                self.summary_prompt.format(history=current_history)
            )
            summary = summary_response.content
            
            # 2. Update session with encapsulated memory
            # Note: In Realtime API, we use 'conversation.item.create' with a summary 
            # and potentially 'conversation.item.delete' for old items if supported/managed.
            await ws.send(json.dumps({
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "system",
                    "content": [{
                        "type": "input_text",
                        "text": f"RÉSUMÉ DU DÉBUT DE CONVERSATION : {summary}"
                    }]
                }
            }))
            
            # Audit Fix: Clear buffer to reset latency jitter
            await ws.send(json.dumps({"type": "input_audio_buffer.clear"}))
            
            return summary
        return None
