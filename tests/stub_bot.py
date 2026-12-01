import json
import sys

init = sys.stdin.readline().rstrip("\n")
command, version, seat, payload = init.split(" ", 3)
info = json.loads(payload)
assert command == "INIT" and version == "1"
assert set(info) == {"game", "rules", "seats", "data"}
assert info["data"] == {"seat_marker": f"private-{seat}"}
print("READY", flush=True)
for line in sys.stdin:
    command, tick, payload = line.split(" ", 2)
    assert command == "TURN"
    assert json.loads(payload) == {"seat": int(seat), "tick": int(tick)}
    print(f"ACTION {tick} 7", flush=True)
