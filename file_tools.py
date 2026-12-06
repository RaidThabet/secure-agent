import difflib
import hashlib
import json

from agentgate_client import AgentGateClient, AgentGateError
from config import MAX_FILE_BYTES
from errors import ToolError
from workspace import list_files, read_file, resolve_workspace_path


def show_change_preview(action, path, preview):
    print(f"\nProposed {action}: {safe_terminal_text(path)}")
    if preview:
        safe_preview = safe_terminal_text(preview)
        print(safe_preview, end="" if safe_preview.endswith("\n") else "\n")


def confirm_change(action, path, preview, show_preview=True):
    if show_preview:
        show_change_preview(action, path, preview)
    try:
        answer = input("Apply this change? Type 'yes' to confirm: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("\nChange cancelled.")
        return False
    if answer != "yes":
        print("Change cancelled.")
        return False
    return True


def safe_terminal_text(text):
    safe_characters = []
    for character in text:
        if character in "\n\r\t" or character.isprintable():
            safe_characters.append(character)
        elif ord(character) <= 0xFF:
            safe_characters.append(f"\\x{ord(character):02x}")
        elif ord(character) <= 0xFFFF:
            safe_characters.append(f"\\u{ord(character):04x}")
        else:
            safe_characters.append(f"\\U{ord(character):08x}")
    return "".join(safe_characters)


def request_file_approval(auth_client, action, relative_path, description):
    if auth_client is None:
        raise ToolError(
            "File changes require a configured AgentGate client and agent ID."
        )
    try:
        approval = auth_client.create_approval(
            action,
            relative_path,
            description,
        )
        return auth_client.wait_for_approval(approval)
    except AgentGateError as error:
        raise ToolError(f"AgentGate approval failed: {error}") from error


def ensure_file_unchanged(workspace_root, relative_path, expected_content):
    path = resolve_workspace_path(workspace_root, relative_path)
    if expected_content is None:
        if path.exists():
            raise ToolError("The file changed while waiting for approval; no change was applied.")
    elif not path.is_file() or path.read_bytes() != expected_content:
        raise ToolError("The file changed while waiting for approval; no change was applied.")
    return path


def write_file(workspace_root, arguments, auth_client):
    relative_path = arguments.get("path")
    content = arguments.get("content")
    if not isinstance(content, str):
        raise ToolError("File content must be a string.")
    content_bytes = content.encode("utf-8")
    if len(content_bytes) > MAX_FILE_BYTES:
        raise ToolError(f"File exceeds the {MAX_FILE_BYTES}-byte write limit.")

    path = resolve_workspace_path(workspace_root, relative_path)
    if path.exists() and not path.is_file():
        raise ToolError("The target exists and is not a regular file.")
    action = "edit" if path.exists() else "create"
    original_content = None
    old_content = ""
    if path.exists():
        original_content = path.read_bytes()
        if len(original_content) > MAX_FILE_BYTES:
            raise ToolError(f"File exceeds the {MAX_FILE_BYTES}-byte edit limit.")
        try:
            old_content = original_content.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ToolError("Only UTF-8 text files can be edited.") from error

    preview = "".join(
        difflib.unified_diff(
            old_content.splitlines(keepends=True),
            content.splitlines(keepends=True),
            fromfile=f"a/{relative_path}" if action == "edit" else "/dev/null",
            tofile=f"b/{relative_path}",
        )
    )
    old_digest = (
        hashlib.sha256(original_content).hexdigest()
        if original_content is not None
        else "absent"
    )
    new_digest = hashlib.sha256(content_bytes).hexdigest()
    approval_description = (
        f"Requested file.{action} for {relative_path}. "
        f"Existing SHA-256: {old_digest}; proposed SHA-256: {new_digest}."
    )
    show_change_preview(action, relative_path, preview)
    approval_status = request_file_approval(
        auth_client,
        f"file.{action}",
        relative_path,
        approval_description,
    )
    if approval_status != "APPROVED":
        return json.dumps({"status": approval_status.lower(), "path": relative_path})

    path = ensure_file_unchanged(workspace_root, relative_path, original_content)
    if not confirm_change(action, relative_path, preview, show_preview=False):
        return json.dumps({"status": "cancelled", "path": relative_path})
    path = ensure_file_unchanged(workspace_root, relative_path, original_content)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content_bytes)
    print(f"{action.capitalize()} completed: {safe_terminal_text(relative_path)}")
    return json.dumps(
        {"status": "created" if action == "create" else "edited", "path": relative_path}
    )


def delete_file(workspace_root, arguments, auth_client):
    relative_path = arguments.get("path")
    path = resolve_workspace_path(workspace_root, relative_path)
    if not path.is_file():
        raise ToolError(f"File not found: {relative_path}")
    original_content = path.read_bytes()
    digest = hashlib.sha256(original_content).hexdigest()
    preview = f"File size: {len(original_content)} bytes; SHA-256: {digest}"
    approval_description = (
        f"Requested file.delete for {relative_path}. "
        f"Existing SHA-256: {digest}; size: {len(original_content)} bytes."
    )
    show_change_preview("delete", relative_path, preview)
    approval_status = request_file_approval(
        auth_client,
        "file.delete",
        relative_path,
        approval_description,
    )
    if approval_status != "APPROVED":
        return json.dumps({"status": approval_status.lower(), "path": relative_path})

    path = ensure_file_unchanged(workspace_root, relative_path, original_content)
    if not confirm_change("delete", relative_path, preview, show_preview=False):
        return json.dumps({"status": "cancelled", "path": relative_path})
    path = ensure_file_unchanged(workspace_root, relative_path, original_content)
    path.unlink()
    print(f"Deleted: {safe_terminal_text(relative_path)}")
    return json.dumps({"status": "deleted", "path": relative_path})


def execute_tool(name, arguments, workspace_root, auth_client=None):
    if not isinstance(arguments, dict):
        raise ToolError("Tool arguments must be a JSON object.")
    if name == "call_auth_server_demo":
        if auth_client is None:
            auth_client = AgentGateClient.from_env()
        try:
            return auth_client.call_demo_tool()
        except AgentGateError as error:
            raise ToolError(str(error)) from error

    if name == "write_file":
        try:
            return write_file(workspace_root, arguments, auth_client)
        except OSError as error:
            raise ToolError(f"File operation failed: {error}") from error
    if name == "delete_file":
        try:
            return delete_file(workspace_root, arguments, auth_client)
        except OSError as error:
            raise ToolError(f"File operation failed: {error}") from error

    handlers = {
        "list_files": list_files,
        "read_file": read_file,
    }
    handler = handlers.get(name)
    if handler is None:
        raise ToolError(f"Unsupported tool: {name}")
    try:
        return handler(workspace_root, arguments)
    except OSError as error:
        raise ToolError(f"File operation failed: {error}") from error
