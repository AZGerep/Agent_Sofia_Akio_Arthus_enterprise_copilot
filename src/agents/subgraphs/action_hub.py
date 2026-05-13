"""
Action Hub Sub-graph.
Specialized in executing external actions via MCP connectors with extreme safety.
"""

import logging
from typing import Dict, Any, List, Annotated
from langgraph.graph import StateGraph, END
from langgraph.prebuilt import ToolNode
from langchain_core.tools import tool

logger = logging.getLogger(__name__)

# Re-importing tools from experts to aggregate them in the Hub
from src.agents.experts.health_expert import check_claim_status, find_partner_optician
from src.agents.experts.retirement_expert import calculate_retirement_projection, simulate_arbitrage

ALL_TOOLS = [
    check_claim_status,
    find_partner_optician,
    calculate_retirement_projection,
    simulate_arbitrage
]

# The ToolNode handles tool execution natively
tool_node = ToolNode(ALL_TOOLS)

class ActionState(Dict):
    messages: list
    results: List[Dict[str, Any]]

async def execute_mcp_action(state: ActionState):
    """Wrapper around ToolNode to add SRE logging."""
    logger.info(f"Sub-graph [Action]: Executing tools via ToolNode")
    # Actually hand off to LangGraph ToolNode
    return await tool_node.ainvoke(state)

def build_action_graph():
    builder = StateGraph(ActionState)
    builder.add_node("execute_tools", execute_mcp_action)
    
    builder.set_entry_point("execute_tools")
    builder.add_edge("execute_tools", END)
    
    return builder.compile()

action_hub = build_action_graph()
