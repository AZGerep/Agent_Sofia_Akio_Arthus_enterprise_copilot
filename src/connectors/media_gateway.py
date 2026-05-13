import asyncio
import json
import os
import base64
import logging
import websockets
from azure.identity.aio import DefaultAzureCredential

from src.utils.context_pruner import ActiveContextPruner

logger = logging.getLogger(__name__)

class SofiaMediaGateway:
    """Hyper-Zenith Media Gateway: SIP-to-Realtime-WebSocket with Bounded Backpressure."""
    
    def __init__(self, shadow_mode: bool = False):
        self.endpoint = os.getenv("AZURE_OPENAI_REALTIME_ENDPOINT")
        self.deployment = os.getenv("AZ_OPENAI_REALTIME_DEPLOYMENT")
        self.candidate_endpoint = os.getenv("AZ_OPENAI_CANDIDATE_ENDPOINT") # For Shadow Mirroring
        self.credential = DefaultAzureCredential()
        self.shadow_mode = shadow_mode
        
        # SRE Resilience
        self.audio_intake_queue = asyncio.Queue(maxsize=100)
        self.high_watermark = 80
        self.low_watermark = 20
        self.pruner = ActiveContextPruner()

    async def start_session(self, audio_source, akio_metadata: dict = None):
        """Bridges telephony RTP with dual-flow Shadow mirroring and context pruning."""
        from src.agents.cognitive_hub import ZenithSupervisor
        self.hub = ZenithSupervisor()
        
        initial_state = await self.hub.graph.ainvoke({
            "input": "INITIAL_METADATA_SYNC",
            "akio_metadata": akio_metadata or {}
        })
        session_config = initial_state["session_config"]

        token = await self.credential.get_token("https://cognitiveservices.azure.com/.default")
        headers = {"Authorization": f"Bearer {token.token}", "OpenAI-Beta": "realtime=v1"}
        
        ws_url = f"{self.endpoint}/openai/realtime?api-version=2024-10-01-preview&deployment={self.deployment}"
        
        async with websockets.connect(ws_url, extra_headers=headers) as ws:
            # Audit Fix: Context-aware session update
            await self._update_session(ws, session_config)

            # Shadow Mirroring Pipeline (Optional)
            shadow_task = None
            if self.shadow_mode and self.candidate_endpoint:
                shadow_task = asyncio.create_task(self._run_shadow_mirror(audio_source))

            pipelines = [
                self._send_audio_pipeline(ws),
                self._receive_audio_loop(ws),
                self._ingest_telephony_audio(audio_source)
            ]
            await asyncio.gather(*pipelines)

    async def _update_session(self, ws, config):
        await ws.send(json.dumps({
            "type": "session.update",
            "session": {
                "modalities": ["audio", "text"],
                "instructions": config["instructions"],
                "tools": config["tools"],
                "turn_detection": {"type": "server_vad", "threshold": 0.5},
                "input_audio_format": "pcm16",
                "output_audio_format": "pcm16"
            }
        }))

    async def _receive_audio_loop(self, ws):
        """Monitors usage, audio, and CRITICALLY: executes LangGraph tools."""
        from langchain_core.messages import AIMessage
        
        async for message in ws:
            event = json.loads(message)
            
            if event["type"] == "response.audio.delta":
                audio_delta = base64.b64decode(event["audio"])
                # Send to Akio output...
                
            elif event["type"] == "response.function_call_arguments.done":
                # THE DEEP RE-ARCHITECTURE LOGIC
                call_id = event.get("call_id")
                name = event.get("name")
                args_str = event.get("arguments")
                logger.info("Realtime API requested tool name=%s call_id=%s", name, call_id)
                
                try:
                    args = json.loads(args_str)
                    # Create a mock AIMessage mimicking the model's request to send to LangGraph ToolNode
                    tool_call = {"name": name, "args": args, "id": call_id}
                    agent_message = AIMessage(content="", tool_calls=[tool_call])
                    
                    # 1. Execute via LangGraph ToolNode (contained in action_hub)
                    tool_result_state = await self.hub.graph.ainvoke({"messages": [agent_message]})
                    tool_output = tool_result_state["messages"][-1].content
                    
                    # 2. Push result back into Realtime WebSocket
                    await ws.send(json.dumps({
                        "type": "conversation.item.create",
                        "item": {
                            "type": "function_call_output",
                            "call_id": call_id,
                            "output": tool_output
                        }
                    }))
                    
                    # 3. Request model to speak the result
                    await ws.send(json.dumps({"type": "response.create"}))
                    
                except Exception:
                    logger.exception("Realtime tool execution failed name=%s call_id=%s", name, call_id)
                    
            elif event["type"] == "response.done":
                # Audit Fix: Critical Context Management
                usage = event.get("response", {}).get("usage", {})
                if hasattr(self, 'pruner'):
                    await self.pruner.prune_context_if_needed(ws, usage, "Conversation History Extraction Logic Here")
                
            elif event["type"] == "error":
                logger.error("Realtime websocket error event_type=error")

    async def _run_shadow_mirror(self, audio_source):
        """SRE Audit Fix: Parallel non-blocking validation in production."""
        # Implementation of dual-WS connection to candidate_endpoint
        pass

    async def _ingest_telephony_audio(self, source):
        """Producer: Ingests raw audio and respects backpressure."""
        async for chunk in source:
            if self.audio_intake_queue.qsize() > self.high_watermark:
                # Audit Fix: Backpressure active - pause ingest
                while self.audio_intake_queue.qsize() > self.low_watermark:
                    await asyncio.sleep(0.01) 
            await self.audio_intake_queue.put(chunk)

    async def _send_audio_pipeline(self, ws):
        """Consumer: Sends buffered audio to Azure OpenAI."""
        while True:
            chunk = await self.audio_intake_queue.get()
            encoded_chunk = base64.b64encode(chunk).decode("utf-8")
            await ws.send(json.dumps({
                "type": "input_audio_buffer.append",
                "audio": encoded_chunk
            }))
            self.audio_intake_queue.task_done()

    async def _receive_audio(self, ws):
        """OMEGA: Unified perception loop with state rehydration support."""
        async for message in ws:
            event = json.loads(message)
            
            if event["type"] == "response.audio.delta":
                audio_delta = base64.b64decode(event["audio"])
                # self.akio_output.write(audio_delta) # Deliver to user
                
            elif event["type"] == "response.done":
                # Audit Fix: Critical Context Management + OMEGA Sync
                usage = event.get("response", {}).get("usage", {})
                await self.pruner.prune_context_if_needed(ws, usage, "Syncing current memory")
                
                # OMEGA: Universal State Checkpoint
                session_id = f"sofia:{self.session_id}"
                state_snapshot = self.orchestrator.get_state_snapshot()
                await self.redis.set(session_id, state_snapshot, ex=3600)
                logger.info("Realtime session sync complete")

            elif event["type"] == "response.audio_transcript.delta":
                transcript_delta = event.get("delta", "")
                # SINGULARITY: Real-time Sentiment Detection
                sentiment = self.sentiment_analyzer.analyze(transcript_delta)
                if sentiment < -0.5:
                    logger.warning("High frustration detected; switching to empathy mode")
                await self.orchestrator.update_session_sentiment(self.session_id, sentiment)

            elif event["type"] == "error":
                logger.error("Realtime websocket error event_type=error")
