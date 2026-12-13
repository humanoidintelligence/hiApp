"""Walk a robot in simulation through hiApp's HTTP API, from a script.

Start hiApp first (walking needs ``pip install 'hiapp[wbc]'`` and the controller's files):

    hiapp --no-browser

then, in another terminal:

    python examples/walk_over_http.py                       # Mondo Beni, 3 s forward
    python examples/walk_over_http.py --vx 0.2 --wz 0.3     # forward while turning left

The script connects the config, switches it to one of its walking controllers
(``GET``/``POST /api/motion``), sends the walk command every 0.1 s (a command lasts 0.3 s),
then stands the robot, releases control and disconnects. Ctrl-C sends an e-stop.
Only the standard library is used. See docs/api.md for every route.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from typing import Any, Optional

PERIOD = 0.1  # seconds between walk commands; each one lasts 0.3 s on the server


class Api:
    """JSON calls to one hiApp server."""

    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")

    def call(self, method: str, path: str, body: Optional[dict] = None) -> Any:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"content-type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read()).get("detail")
            except ValueError:
                detail = e.reason
            raise SystemExit(f"{method} {path}: {e.code} {detail}") from None
        except urllib.error.URLError as e:
            raise SystemExit(f"cannot reach hiApp at {self.base}: {e.reason}") from None


def pick_motion(facts: dict, wanted: Optional[str]) -> str:
    """The walking controller to switch to: ``wanted``, else the first one that is ready."""
    options = [o for o in facts["options"] if o["id"] != "none"]
    if not options:
        raise SystemExit(f"{facts.get('base')!r} has no walking controller")
    if wanted:
        if wanted not in [o["id"] for o in options]:
            raise SystemExit(f"no motion {wanted!r}; choose from {[o['id'] for o in options]}")
        return wanted
    for o in options:
        if not o["missing_files"] and not o["model_missing"]:
            return o["id"]
    raise SystemExit("no walking controller has its files in place: "
                     + "; ".join(f"{o['id']}: missing {o['missing_files']}" for o in options))


def main(argv: Optional[list] = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--url", default="http://127.0.0.1:8600", help="hiApp server")
    p.add_argument("--config", default="mondo_beni_mujoco", help="robot config to connect")
    p.add_argument("--motion", help="walking controller id (default: the first one ready)")
    p.add_argument("--vx", type=float, default=0.3, help="forward speed, m/s")
    p.add_argument("--vy", type=float, default=0.0, help="sideways speed, m/s (left +)")
    p.add_argument("--wz", type=float, default=0.0, help="turn rate, rad/s (left +)")
    p.add_argument("--seconds", type=float, default=3.0, help="how long to walk")
    args = p.parse_args(argv)
    api = Api(args.url)

    s = api.call("POST", "/api/session", {"config": args.config, "mode": "sim"})
    print(f"connected {s['config_name']} ({s['name']})")
    if not s["walking"]:
        motion = pick_motion(api.call("GET", "/api/motion"), args.motion)
        s = api.call("POST", "/api/motion", {"id": motion})
        print(f"walking controller: {s['motion']}")
    api.call("POST", "/api/claim")  # sim takes control at once; this is a no-op there

    command = [args.vx, args.vy, args.wz]
    try:
        print(f"walking {command} for {args.seconds:g} s")
        end = time.monotonic() + args.seconds
        while time.monotonic() < end:
            api.call("POST", "/api/velocity", {"velocity": command})
            time.sleep(PERIOD)
        api.call("POST", "/api/velocity", {"velocity": [0, 0, 0]})  # stand
        time.sleep(1.0)
    except KeyboardInterrupt:
        api.call("POST", "/api/estop")
        print("e-stopped")
        return 130
    finally:
        api.call("POST", "/api/release")
    api.call("DELETE", "/api/session")
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
