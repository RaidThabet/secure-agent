import os

from config import DEFAULT_BASE_URL, DEFAULT_MODEL, load_environment
from conversation import run_chat
from workspace import select_workspace


def main():
    load_environment()
    base_url = os.environ.get("OLLAMA_BASE_URL", DEFAULT_BASE_URL)
    model = os.environ.get("OLLAMA_MODEL", DEFAULT_MODEL)
    default_workspace = os.environ.get("AGENT_DEFAULT_WORKSPACE", "")
    workspace_root = select_workspace(default_workspace)
    run_chat(base_url, model, workspace_root)


if __name__ == "__main__":
    main()
