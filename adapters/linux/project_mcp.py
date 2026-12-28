"""Private stdio MCP server; mounted alone with a read-only copy and a fixed proposal slot."""
import json
from pathlib import Path
import sys


def schema(name, description, **fields):
    return {"name": name, "description": description,
            "inputSchema": {"type": "object", "properties": fields,
                            "required": list(fields), "additionalProperties": False}}


TEXT = {"type": "string"}
PROJECT = [schema("list", "List all project paths"),
           schema("search", "Find literal text across project files", query=TEXT),
           schema("read", "Read one listed relative path", path=TEXT),
           schema("propose", "Stage one complete file, read existing file first. No deletion.",
                  path=TEXT, content=TEXT)]


class Tree:
    """Never open a model-selected path; look it up in the mounted file index."""
    def __init__(self):
        root = Path("/work")
        self.index = {str(p.relative_to(root)): p for p in root.rglob("*") if p.is_file()}
        self.seen = set()
        self.changes = {}

    def call(self, tool, args):
        path = args.get("path")
        if tool == "list" and not args:
            return False, "\n".join(sorted(self.index)) or "(empty)"
        if tool == "search" and set(args) == {"query"} and 0 < len(args["query"]) <= 100:
            hits = [f"{name}:{i} {line[:180]}" for name, file in self.index.items()
                    for i, line in enumerate(file.read_text().splitlines(), 1) if args["query"] in line]
            return False, "\n".join(hits[:30]) or "(no matches)"
        if tool == "read" and set(args) == {"path"} and path in self.index:
            self.seen.add(path)
            return False, self.index[path].read_text()
        if (tool == "propose" and set(args) == {"path", "content"} and isinstance(path, str)
                and 0 < len(path) <= 180 and path not in self.changes and len(self.changes) < 6
                and (path not in self.index or path in self.seen)
                and isinstance(args["content"], str) and args["content"].strip()
                and len(args["content"].encode()) <= 65536):
            self.changes[path] = args["content"]
            Path("/out/changes.json").write_text(json.dumps(self.changes))
            return False, "Proposed only, pending owner approval"
        return True, "Denied"


def serve(name, mode):
    source = Path("/work") / name
    destination = Path("/out/proposal")
    read = False
    tools = [{"name": "write", "description": "Propose complete new UTF-8 content of " + name,
              "inputSchema": {"type": "object", "properties": {"content": {"type": "string"}},
                              "required": ["content"], "additionalProperties": False}}]
    if mode == "edit":
        tools.append({"name": "read", "description": "Read existing " + name + " before writing",
                      "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}})
    if mode == "tree":
        tree = Tree()
        tools = PROJECT
    for line in sys.stdin:
        request = json.loads(line)
        if "id" not in request:
            continue
        method = request["method"]
        params = request.get("params", {})
        reply = {"jsonrpc": "2.0", "id": request["id"]}
        if method == "initialize":
            reply["result"] = {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}},
                               "serverInfo": {"name": "project", "version": "1.0.0"}}
        elif method == "tools/list":
            reply["result"] = {"tools": tools}
        elif method == "tools/call":
            tool, args = params.get("name"), params.get("arguments", {})
            error, value = True, "Denied"
            if mode == "tree":
                error, value = tree.call(tool, args)
            elif tool == "read" and mode == "edit" and args == {}:
                value, error, read = source.read_text(), False, True
            elif tool == "write" and (read or mode == "create") and set(args) == {"content"}:
                content = args["content"]
                if (isinstance(content, str) and content.strip() and len(content.encode()) <= 16384
                        and not destination.exists()):
                    with destination.open("x") as out:
                        out.write(content)
                    value, error = "Staged for independent verification", False
            reply["result"] = {"isError": error, "content": [{"type": "text", "text": value}]}
        elif method == "ping":
            reply["result"] = {}
        else:
            reply["error"] = {"code": -32601, "message": "Unsupported"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    serve(*sys.argv[1:])
