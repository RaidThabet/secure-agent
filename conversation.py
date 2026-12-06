import json
import sys

from agentgate_client import AgentGateClient
from config import MAX_TOOL_ROUNDS_PER_TURN
from errors import ToolError
from file_tools import execute_tool
from ollama_client import SYSTEM_PROMPT, ask_ollama


def process_tool_calls(
    messages,
    response,
    base_url,
    model,
    workspace_root,
    auth_client=None,
):
    tool_rounds = 0
    while True:
        messages.append(response)
        tool_calls = response.get("tool_calls", [])
        if not tool_calls:
            return response.get("content", "")
        if tool_rounds >= MAX_TOOL_ROUNDS_PER_TURN:
            raise RuntimeError(
                f"Ollama exceeded the {MAX_TOOL_ROUNDS_PER_TURN}-round tool limit."
            )
        tool_rounds += 1

        for tool_call in tool_calls:
            if not isinstance(tool_call, dict):
                tool_name = "unknown"
                result = json.dumps({"error": "Invalid tool call."})
            else:
                function = tool_call.get("function")
                if not isinstance(function, dict):
                    tool_name = "unknown"
                    result = json.dumps({"error": "Invalid tool call."})
                else:
                    tool_name = function.get("name", "")
                    arguments = function.get("arguments", {})
                    try:
                        if not isinstance(tool_name, str):
                            raise ToolError("Tool name must be a string.")
                        result = execute_tool(
                            tool_name,
                            arguments,
                            workspace_root,
                            auth_client,
                        )
                    except ToolError as error:
                        result = json.dumps({"error": str(error)})
            messages.append(
                {
                    "role": "tool",
                    "tool_name": tool_name,
                    "content": result,
                }
            )
        response = ask_ollama(messages, base_url, model)


def run_chat(base_url, model, workspace_root, auth_client=None):
    if auth_client is None:
        auth_client = AgentGateClient.from_env()
    messages = [
        {
            "role": "system",
            "content": SYSTEM_PROMPT
            + f"\nSelected workspace: {workspace_root}\n"
            + "Tool paths must be relative to this workspace.",
        }
    ]
    print(f"Using Ollama at {base_url} with model {model}.")
    print(f"Workspace: {workspace_root}")
    agentgate_status = "configured" if auth_client.is_configured else "not configured"
    print(f"AgentGate: {agentgate_status}")
    approval_status = (
        "ready"
        if auth_client.is_approval_configured
        else "requires AGENTGATE_AGENT_ID"
    )
    print(f"File approval gate: {approval_status}")
    print("Type /reset to clear the conversation or /quit to exit.")

    while True:
        try:
            user_text = input("you> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            return

        if not user_text:
            continue
        if user_text == "/quit":
            print("Goodbye.")
            return
        if user_text == "/reset":
            messages = messages[:1]
            print("Conversation cleared.")
            continue

        turn_start = len(messages)
        messages.append({"role": "user", "content": user_text})
        try:
            response = ask_ollama(messages, base_url, model)
            answer = process_tool_calls(
                messages,
                response,
                base_url,
                model,
                workspace_root,
                auth_client,
            )
        except RuntimeError as error:
            del messages[turn_start:]
            print(f"Error: {error}", file=sys.stderr)
            continue
        print(f"assistant> {answer}")
