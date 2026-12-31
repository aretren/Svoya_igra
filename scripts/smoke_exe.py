"""Start the distributed Windows executable and exercise its embedded resources and roles."""
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import Request, urlopen

exe = Path(sys.argv[1]).resolve()
with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
base = f"http://127.0.0.1:{port}"
process = subprocess.Popen([str(exe), "--no-open", "--bind", "127.0.0.1", "--port", str(port)])
def get(path):
    with urlopen(base+path, timeout=3) as response:
        return response.read()
def post(path, body):
    with urlopen(Request(base+path,data=json.dumps(body).encode(),headers={"Content-Type":"application/json"}),timeout=5) as response:
        return json.load(response)
try:
    for attempt in range(60):
        try:
            info=json.loads(get("/api/info"))
            break
        except (OSError,ValueError):
            if process.poll() is not None:
                raise RuntimeError(f"Executable stopped with {process.returncode}")
            time.sleep(.5)
    else:
        raise RuntimeError("Executable did not start")
    assert b"/app.js" in get("/")
    assert b"renderTvSetup" in get("/app.js")
    assert b".television" in get("/style.css")
    tv=post("/api/create",{"mode":"tv"})
    room=tv["room"]
    assert b"<svg" in get("/api/qr?room="+room)
    claim=post("/api/request-host",{"room":room,"name":"Host"})
    player=post("/api/join",{"room":room,"name":"Player"})
    screen=json.loads(get(f"/api/state?room={room}&token={tv['token']}"))
    assert screen["role"]=="screen" and len(screen["hostRequests"])==1
    post("/api/action",{"room":room,"token":tv["token"],"action":"approve_host","request":screen["hostRequests"][0]["id"],"turn":screen["turn"]})
    host=json.loads(get(f"/api/state?room={room}&token={claim['token']}"))
    assert host["role"]=="host" and host["pack"]["rounds"]
    post("/api/action",{"room":room,"token":claim["token"],"action":"start","turn":host["turn"]})
    public=json.loads(get(f"/api/state?room={room}"))
    assert public["phase"]=="board" and len(public["players"])==1
    print("Portable executable HTTP, embedded frontend, question pack, QR and pairing OK.")
finally:
    if process.poll() is None:
        if os.name=="nt":
            subprocess.run(["taskkill","/PID",str(process.pid),"/T","/F"],check=False,capture_output=True)
        else:
            process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
