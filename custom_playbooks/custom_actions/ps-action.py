from typing import Any
from robusta.api import *
from robusta.core.model.k8s_operation_type import K8sOperationType
import requests
from pydantic import BaseModel
import os
import re

REMEDIATE_AGENT_URL = os.getenv("REMEDIATE_AGENT_URL")

REMEDIATION_MAP = {
    "must specify limits.cpu": "Increase CPU limits",
    "must specify limits.memory": "Increase memory limits",
}

class RemediationParams(BaseModel):
    guide: str

@action
def remediate_action(event: ExecutionBaseEvent):
    print(f"Remediating action: {event}")
    MarkdownBlock(f"*📚 An action has been performed:*\n{event}")

@action
def ps_action(event: ExecutionBaseEvent):
    #print("Oh No....", event)

    k8s_event = event.obj
    k8_operation = event.operation
    # Extract event details safely
    event_reason = getattr(k8s_event, 'reason', 'Unknown')
    event_message = getattr(k8s_event, 'note', 'No message available')
    event_type = getattr(k8s_event, 'type', 'Warning')
    involved_obj = getattr(k8s_event, 'regarding', None)
    metadata = getattr(k8s_event, 'metadata', None)
    namespace = getattr(metadata, 'namespace', 'Unknown') if metadata else 'Unknown'

    print(
        f"Event reason: {event_reason}, "
        f"Event Message: {event_message}, "
        f"Event Type: {event_type}, "
        f"Object Type: {involved_obj}, "
        f"Namespace: {namespace}",
        f"Operation: {k8_operation}",
        f"k8_operation type: {type(k8_operation)}"
    )

    # Case-insensitive remediation match
    event_message_lower = event_message.lower()
    remediation_guide = next(
        (guide for keyword, guide in REMEDIATION_MAP.items() if keyword.lower() in event_message_lower),
        None
    )

    # Add remediation callback if applicable    
    if remediation_guide and k8_operation == K8sOperationType.CREATE and namespace != 'Unknown':
        prompt = f"{remediation_guide} in {namespace}"
        
        alert_message = MarkdownBlock(
        f"*🚨 Resource Quota Issue Detected*\n"
        f"• *Event:* `{event_reason}`\n"
        f"• *Namespace:* `{namespace}`\n"
        f"• *Issue:* {event_message}\n"
        f"• *Recommended Action:* {prompt}"
        )

        #event.add_enrichment([alert_message])
        params = RemediationParams(guide=prompt)

        callback_block = CallbackBlock(
            choices={
                "Run Remediation": CallbackChoice(
                    action=remediate_action,
                    action_params=params
                )
            }
        )
        event.add_enrichment([alert_message, DividerBlock(),callback_block])
    else:
        print("Action not applicable")