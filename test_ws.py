import asyncio, json
try:
    import websockets
except ImportError:
    print("Installing websockets...")
    import subprocess, sys
    subprocess.check_call([sys.executable, "-m", "pip", "install", "websockets", "-q"])
    import websockets

async def test():
    ws = await websockets.connect("ws://localhost:8000/ws/telemetry")
    await ws.send("ping")
    for i in range(8):
        msg = json.loads(await asyncio.wait_for(ws.recv(), 3))
        src = msg.get("source", "?")
        srv = msg.get("servos", {})
        hand = msg.get("hand", {})
        print(f"[{i}] src={src} base={srv.get('base')} sh={srv.get('shoulder')} elbow={srv.get('elbow')} hand_detected={hand.get('detected')}")
        await asyncio.sleep(0.3)
    await ws.close()

asyncio.run(test())
