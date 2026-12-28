#!/usr/bin/env python3
"""Call Vicky's calling MCP via SSH; token stays on server, never printed."""
import argparse, json, shlex, subprocess, sys

SERVER = "root@SERVER_IP"
REMOTE = r'''
import json, sys, urllib.request, pathlib
token = REDACTED"/root/calling-agent/muse-mcp/token").read_text().strip()
tool = sys.argv[1]
args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
def post(payload, session=None):
    req = urllib.request.Request("http://127.0.0.1:8791/mcp",
        data=json.dumps(payload).encode(),
        headers={"Content-Type":"application/json",
                 "Accept":"application/json, text/event-stream",
                 "Authorization":"Bearer "+token,
                 **({"Mcp-Session-Id":session} if session else {})})
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read().decode()
        return r.headers.get("Mcp-Session-Id"), body
sid, body = post({"jsonrpc":"2.0","id":1,"method":"initialize","params":{
    "protocolVersion":"2025-06-18","capabilities":{},
    "clientInfo":{"name":"muse-ssh-client","version":"1.0"}}})
try:
    post({"jsonrpc":"2.0","method":"notifications/initialized"}, sid)
except Exception:
    pass
if tool == "list-tools":
    payload = {"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}
else:
    payload = {"jsonrpc":"2.0","id":2,"method":"tools/call",
               "params":{"name":tool,"arguments":args}}
sid, body = post(payload, sid)
# strip SSE framing if present
lines = [l[5:].strip() for l in body.splitlines() if l.startswith("data:")]
print("\n".join(lines) if lines else body)
'''
ALLOWED = {"list-tools", "gateway_status", "start_call", "call_status", "hang_up", "call_result"}

def main():
    p = argparse.ArgumentParser()
    p.add_argument("tool", choices=sorted(ALLOWED))
    p.add_argument("--arguments", default="{}")
    a = p.parse_args()
    json.loads(a.arguments)
    remote_cmd = " ".join(shlex.quote(x) for x in ["python3", "-", a.tool, a.arguments])
    cmd = ["ssh", "-i", "/home/hatch/.ssh/id_ed25519", "-o", "StrictHostKeyChecking=no",
           SERVER, remote_cmd]
    r = subprocess.run(cmd, input=REMOTE, text=True, capture_output=True, timeout=60)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    return r.returncode

if __name__ == "__main__":
    raise SystemExit(main())
