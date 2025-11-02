import os
import json
import logging
import uuid

from requests import Response
from dotenv import load_dotenv

from llama_stack_client import LlamaStackClient, Agent, AgentEventLogger
from llama_stack_client.lib.agents.react.agent import ReActAgent
from llama_stack_client.lib.agents.react.tool_parser import ReActOutput

load_dotenv()

logging.basicConfig(level=logging.INFO)

model_id = os.getenv("INFERENCE_MODEL","vllm-inference/Llama-4-Scout-17B-16E-W4A16")
llama_stack_url = os.getenv("LLAMA_STACK_ENDPOINT","https://lsd-llama-milvus-service-llamastack.apps.cluster-tbc82.tbc82.sandbox1805.opentlc.com/")
client = None
# Validate critical env vars
for var in [model_id, llama_stack_url]:
    if not var:
        raise EnvironmentError(f"Missing required environment variable: {var}")


def initialize_client():
    #instructions = """You are a helpful assistant. When you are asked to execute something you must use a tool. 
    #            Whenever a tool is called, be sure return the response after executing mcp tool.
    #            """
    
    instructions = """You are a Kubernetes executor. Call tools directly without any explanation or commentary.

TASK: Increase CPU limits in test namespace
STEPS (execute exactly in this order, then STOP):
1. Call: resources_list(apiVersion="v1", kind="ResourceQuota", namespace="test")
2. Find the ResourceQuota name from the result (e.g., "cpu-quota")
3. Call: resources_get(apiVersion="v1", kind="ResourceQuota", name="<found-name>", namespace="test")
4. Read current CPU values from the result
5. Call: resources_delete(apiVersion="v1", kind="ResourceQuota", name="<found-name>", namespace="test")
6. Call: resources_create_or_update with this EXACT format (replace <name> and values):

resources_create_or_update(resource="apiVersion: v1\\nkind: ResourceQuota\\nmetadata:\\n  name: <found-name>\\n  namespace: test\\nspec:\\n  hard:\\n    requests.cpu: '200m'\\n    limits.cpu: '200m'")

7. After successful creation, STOP immediately. Do NOT call any more tools.

CRITICAL:
- 'resource' parameter MUST be a YAML string with \\n for newlines
- Double the CPU values from step 4
- NEVER call resources_delete after resources_create_or_update
- STOP after creation succeeds
"""

    client = LlamaStackClient(base_url=llama_stack_url)
    models = client.models.list()
    model_id = next(m for m in models if m.model_type == "llm").identifier
    tools = client.tools.list(toolgroup_id="mcp::ocp-mcp-server")
    logging.info(f"Selected model: {model_id}, tools: {tools}") 

    agent = Agent(
        client,
        model=model_id,
        instructions=instructions,
        tools=["mcp::ocp-mcp-server"],
        tool_config={"tool_choice": "required"},
        sampling_params = {
            "max_tokens": 4096,
            "strategy": {"type": "top_p", "temperature": 0.3, "top_p": 0.9}
        },
        max_infer_iters=10,
        )

    prompts = [
            #"list all the pod in remediate-agent namespace",
            #"list all the objects in test namespace",
            #"create a resourcequota in the namespace \"test\"",
            "increase CPU limits in atiwari namespace"
            ]
    for prompt in prompts:
        session_id = agent.create_session(session_name=f"s{uuid.uuid4().hex}")
        response = agent.create_turn(
                messages=[{"role": "user", "content": prompt}],
                session_id=session_id,
                stream=True,
        )

        for log in AgentEventLogger().log(response):
            log.print()

if __name__ == "__main__":
    initialize_client()
