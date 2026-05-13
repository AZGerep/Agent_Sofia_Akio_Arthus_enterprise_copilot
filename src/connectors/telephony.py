import logging
import os

from azure.communication.callautomation import CallAutomationClient, RecognizeOptions, SpeechRecognizer, SsmlSource

logger = logging.getLogger(__name__)


class SofiaAkioConnector:
    """Gateway for Akio CCaaS integration."""

    def __init__(self):
        self.client = CallAutomationClient.from_connection_string(os.getenv("ACS_CON_STR"))
        self.logger = logging.getLogger("Sofia.Akio")

    async def on_incoming_call_from_akio(self, event):
        """Identify caller context from Akio X-headers without leaking client identifiers."""
        custom_headers = event.get("customContext", {})
        client_id = custom_headers.get("X-MS-Custom-Gerep-ClientID", "Unknown")
        self.logger.info("Incoming Akio call received has_client_id=%s", client_id != "Unknown")
        await self.greet_and_identify(event["callConnectionId"], client_id)

    async def process_voice_logic(self, call_id, transcription, confidence):
        """Decision logic with confidence and sentiment checks."""
        if confidence < 0.7:
            return await self.speak_professional(
                call_id,
                "Je n'ai pas bien saisi. Pourriez-vous répéter votre demande de remboursement ?",
            )

        response = await self.brain.graph.ainvoke({"input": transcription})
        ans = response["messages"][-1].content
        sentiment = response.get("metadata", {}).get("sentiment_score", 0.5)

        if sentiment < 0.3:
            return await self.escalate_to_human(
                call_id,
                "Je détecte une urgence. Je vous transfère immédiatement à un conseiller Gerep.",
            )

        await self.speak_professional(call_id, ans)

    async def escalate_to_human(self, call_id, farewell_text):
        """Transfer the call back to Akio's queue."""
        await self.speak_professional(call_id, farewell_text)
        transfer_destination = os.getenv("AKIO_AGENT_SIP_URI")
        self.client.get_call_connection(call_id).transfer_call_to_participant(target_participant=transfer_destination)
        self.logger.warning("Call escalated to human agent")
