import os
import json
import time
import hmac
import hashlib
import threading
import datetime
import logging
import requests
import pytz
import uuid

from flask import Flask, request, jsonify, abort
from slack_sdk import WebClient
from slack_sdk.errors import SlackApiError
from dotenv import load_dotenv

from llama_stack_client import LlamaStackClient, Agent,AgentEventLogger
from llama_stack_client.lib.agents.react.agent import ReActAgent
from llama_stack_client.lib.agents.react.tool_parser import ReActOutput

# Setup
app = Flask(__name__)
load_dotenv()
logging.basicConfig(level=logging.INFO)

slack_token = os.getenv("SLACK_BOT_TOKEN","xoxb-")
signing_secret = os.getenv("SLACK_SIGNING_SECRET","be-")
channel_id = os.getenv("CHANNEL_ID","C09MR306YAW")                     # Slack Channel Id not Channel Name
mcp_endpoint = os.getenv("MCP_ENDPOINT","https://ocp-mcp-server-remediate-agent.apps.cluster-tbc82.tbc82.sandbox1805.opentlc.com/sse")                 # MCP Server endpoint
model_id = os.getenv("INFERENCE_MODEL","vllm-inference/Llama-4-Scout-17B-16E-W4A16")
llama_stack_url = os.getenv("LLAMA_STACK_ENDPOINT","https://lsd-llama-milvus-service-llamastack.apps.cluster-tbc82.tbc82.sandbox1805.opentlc.com")

# Validate critical env vars
for var in [slack_token, signing_secret, channel_id, mcp_endpoint, model_id, llama_stack_url]:
    if not var:
        raise EnvironmentError(f"Missing required environment variable: {var}")

# Clients
slack_client = WebClient(token=slack_token)
client = None

def initialize_client():
    global client
    if client is None:
        client = LlamaStackClient(base_url=llama_stack_url)
        try:
            client.toolgroups.register(
                toolgroup_id="mcp::ocp-mcp-server",
                provider_id="model-context-protocol",
                mcp_endpoint={"uri": mcp_endpoint},
            )
            tools = client.tools.list(toolgroup_id="mcp::ocp-mcp-server")
            logging.info(f"Registered MCP toolgroup with tools: {[t.identifier for t in tools]}")
        except Exception as e:
            logging.warning(f"Toolgroup registration may already exist: {e}")

def verify_slack_request(req):
    timestamp = req.headers.get("X-Slack-Request-Timestamp")
    slack_signature = req.headers.get("X-Slack-Signature")
    if not timestamp or not slack_signature:
        abort(400, "Missing Slack headers")

    if abs(time.time() - int(timestamp)) > 300:
        abort(400, "Request timestamp too old")

    sig_basestring = f"v0:{timestamp}:{req.get_data(as_text=True)}"
    my_signature = "v0=" + hmac.new(signing_secret.encode(), sig_basestring.encode(), hashlib.sha256).hexdigest()

    if not hmac.compare_digest(my_signature, slack_signature):
        abort(400, "Invalid Slack signature")

def slack_post(message: str):
    try:
        slack_client.chat_postMessage(channel=channel_id, text=message)
    except SlackApiError as e:
        logging.error(f"Slack API error: {e.response['error']}")

@app.route("/slack/interactions", methods=["POST"])
def slack_interactions():
    #verify_slack_request(request)
    payload = json.loads(request.form["payload"])
    logging.info(payload)
    response_url = payload.get("response_url")
    user = payload.get("user", {}).get("username", "unknown")
    action = payload.get("actions", [{}])[0]
    action_id = action.get("action_id")
    remediation = json.loads(action.get("value", "{}"))

    cluster_name = remediation["body"]["cluster_name"]
    action_name = remediation["body"]["action_name"]
    action_params = remediation["body"]["action_params"]["guide"]
    timestamp = remediation["body"]["timestamp"]
    ist = pytz.timezone('Asia/Kolkata')
    timestamp_dt = datetime.datetime.fromtimestamp(timestamp, ist)
    current_time = datetime.datetime.now(ist)
    time_diff = (current_time - timestamp_dt).total_seconds()

    logging.info(f"User {user} triggered {action_name} on {cluster_name} at {timestamp_dt}, action: {action_params}")

    if action_name == "remediate_action":
        threading.Thread(target=run_remediation, args=(action_params, user)).start()
        requests.post(response_url, json={
            "replace_original": True,
            "text": f"⏳ Remediation for *{action_params}* triggered by *{user}*."
        }, headers={"Content-Type": "application/json"})
    else:
        requests.post(response_url, json={
            "replace_original": True,
            "text": "❌ This action is not applicable or expired."
        }, headers={"Content-Type": "application/json"})

    return jsonify(status=200)

def run_remediation(action_params, user):
    logging.info(f"Running remediation for user {user}: {action_params}")
    try:
        tools = client.tools.list(toolgroup_id="mcp::ocp-mcp-server")
        tool_ids = [t.identifier for t in tools]
        logging.info(f"Available tools: {tool_ids}")
    except Exception as e:
        logging.error(f"Error listing tools: {e}")
        return

    agent = Agent(
        client,
        model=model_id,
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
""",
        tools=["mcp::ocp-mcp-server"],
        max_infer_iters=100,
        # response_format={"type": "json_schema", "json_schema": ReActOutput.model_json_schema()},
        # sampling_params = {
        #     "strategy": {"type": "top_p", "temperature": 0.95, "top_p": 0.95},
        #     "max_tokens": 4096,
        # }
    )

    session_id = agent.create_session(session_name=f"s{uuid.uuid4().hex}")
    #prompt = remediation["body"]["action_params"]["guide"]
    #prompt = remediation  # Replace with actual prompt logic if needed
    enhanced_prompt = f"{action_params} namespace"
    logging.info(f"Enhanced prompt: {enhanced_prompt}")
    prompts = [enhanced_prompt]
    for prompt in prompts:
        try:
            response = agent.create_turn(
                messages=[{"role": "user", "content": prompt}],
                session_id=session_id,
                stream=True,
            )
            for log in AgentEventLogger().log(response):
                log.print()
        except Exception as e:
            logging.error(f"Agent error: {e}")

@app.route("/", methods=["GET"])
def health_check():
    return "OK", 200

if __name__ == "__main__":
    initialize_client()
    app.run(host="0.0.0.0", port=8000)
