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
process = subprocess.Popen([str(exe), "--no-open", "--bind", "0.0.0.0", "--port", str(port)])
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
    networks=info.get("networks",[])
    assert networks, "No local network adapters discovered"
    assert info["address"]==networks[0]["address"]
    if os.name=="nt":
        assert any(n["label"] not in ("Локальная сеть","Дополнительный адрес") for n in networks), "Windows adapter discovery failed"
    preferred=next((n for n in networks if n["physical"] and n["gateway"]),None)
    if preferred:
        assert networks[0]["physical"] and networks[0]["gateway"]
    from urllib.request import build_opener, ProxyHandler
    opener=build_opener(ProxyHandler({}))
    with opener.open(info["address"]+"/api/info",timeout=10) as response:
        lan_info=json.load(response)
    assert lan_info["address"]==info["address"]
    print("Selected LAN adapter:",networks[0]["label"],info["address"])
    assert b"/app.js" in get("/")
    assert b"renderTvSetup" in get("/app.js")
    assert b".television" in get("/style.css")
    tv=post("/api/create",{"mode":"auto"})
    room=tv["room"]
    assert b"<svg" in get("/api/qr?room="+room)
    a=post("/api/join",{"room":room,"name":"Player1"})
    b=post("/api/join",{"room":room,"name":"Player2"})
    def state(token=""):
        return json.loads(get(f"/api/state?room={room}&token={token}"))
    def action(token,cmd,**kwargs):
        return post("/api/action",{"room":room,"token":token,"action":cmd,"turn":state(token)["turn"],**kwargs})
    assert state(tv["token"])["automatic"] and not state()["hostReady"]
    screen_state=state(tv["token"])
    assert len(screen_state["presetOptions"])==3 and screen_state["presetId"]
    action(tv["token"],"preset",preset="newyear_1")
    assert state(tv["token"])["title"]=="Новогодний эфир · Классика"
    action(tv["token"],"start")
    action(a["token"],"choose",category=0,question=0)
    assert "answer" not in state()["question"]
    for _ in range(50):
        if state()["phase"]=="buzz":break
        time.sleep(.25)
    else:raise RuntimeError("Button did not open")
    action(b["token"],"buzz")
    action(b["token"],"show_answer")
    assert state(b["token"])["question"]["answer"]=="Снегурочка"
    assert "answer" not in state(a["token"])["question"]
    assert "answer" not in state(tv["token"])["question"]
    action(b["token"],"self_judge",correct=True)
    result=state()
    assert result["phase"]=="reveal" and result["attempts"][0]["correct"]
    assert next(p["score"] for p in result["players"] if p["id"]==b["id"])==100
    print("Portable executable HTTP, embedded frontend, QR and self-judged gameplay OK.")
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
