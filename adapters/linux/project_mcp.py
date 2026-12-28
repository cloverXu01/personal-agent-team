"""Private stdio MCP server; mounted alone with one input and one output slot."""
import json
from pathlib import Path
import sys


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
            if tool == "read" and mode == "edit" and args == {}:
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
