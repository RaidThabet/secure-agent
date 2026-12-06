import json
import os
import sys
from pathlib import Path

from config import MAX_FILE_BYTES, MAX_LISTING_ENTRIES
from errors import ToolError


def select_workspace(default_path=""):
    while True:
        prompt = "Workspace folder"
        if default_path:
            prompt += f" [{default_path}]"
        prompt += ": "
        entered_path = input(prompt).strip()
        selected_path = entered_path or default_path
        if not selected_path:
            print("Enter a workspace folder path.", file=sys.stderr)
            continue
        workspace_path = Path(selected_path).expanduser()
        try:
            resolved_path = workspace_path.resolve(strict=True)
        except OSError as error:
            print(f"Cannot access that folder: {error}", file=sys.stderr)
            continue
        if not resolved_path.is_dir():
            print("The workspace path must be an existing directory.", file=sys.stderr)
            continue
        return resolved_path


def resolve_workspace_path(workspace_root, relative_path, allow_root=False):
    if not isinstance(relative_path, str):
        raise ToolError("The path must be a string.")
    if not relative_path.strip():
        if allow_root:
            return workspace_root
        raise ToolError("A workspace-relative file path is required.")
    if any(not character.isprintable() for character in relative_path):
        raise ToolError("Control characters are not allowed in file paths.")

    requested_path = Path(relative_path)
    if requested_path.is_absolute() or requested_path.drive:
        raise ToolError("Absolute paths are not allowed; use a workspace-relative path.")
    if ".." in requested_path.parts:
        raise ToolError("Parent-directory components are not allowed in file paths.")
    if os.name == "nt" and ":" in relative_path:
        raise ToolError("Colon characters are not allowed in Windows file paths.")
    if os.name == "nt":
        reserved_names = {"CON", "PRN", "AUX", "NUL"}
        reserved_names.update(f"COM{number}" for number in range(1, 10))
        reserved_names.update(f"LPT{number}" for number in range(1, 10))
        for part in requested_path.parts:
            device_name = part.split(".", 1)[0].rstrip(" .").upper()
            if device_name in reserved_names:
                raise ToolError("Windows device names are not allowed in file paths.")

    candidate_path = workspace_root
    for part in requested_path.parts:
        candidate_path = candidate_path / part
        if candidate_path.is_symlink():
            raise ToolError("Symbolic links are not allowed in file paths.")

    resolved_path = candidate_path.resolve()
    try:
        resolved_path.relative_to(workspace_root)
    except ValueError as error:
        raise ToolError("That path is outside the selected workspace.") from error
    if resolved_path == workspace_root and not allow_root:
        raise ToolError("The workspace root is not a file path.")
    return resolved_path


def list_files(workspace_root, arguments):
    relative_path = arguments.get("path")
    path = resolve_workspace_path(workspace_root, relative_path, allow_root=True)
    if not path.is_dir():
        raise ToolError(f"Folder not found: {relative_path}")
    all_entries = sorted(path.iterdir(), key=lambda item: item.name.lower())
    truncated = len(all_entries) > MAX_LISTING_ENTRIES
    entries = []
    for entry in all_entries[:MAX_LISTING_ENTRIES]:
        if entry.is_symlink():
            entry_type = "symbolic link"
        elif entry.is_dir():
            entry_type = "directory"
        else:
            entry_type = "file"
        entries.append({"name": entry.name, "type": entry_type})
    return json.dumps({"entries": entries, "truncated": truncated})


def read_file(workspace_root, arguments):
    relative_path = arguments.get("path")
    path = resolve_workspace_path(workspace_root, relative_path)
    if not path.is_file():
        raise ToolError(f"File not found: {relative_path}")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ToolError(f"File exceeds the {MAX_FILE_BYTES}-byte read limit.")
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError as error:
        raise ToolError("Only UTF-8 text files can be read.") from error
