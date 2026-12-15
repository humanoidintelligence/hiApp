# hiUI examples

How to use hiUI from your own code. Each example runs against a hiUI server you start
yourself (`hiui`); the [HTTP API](../docs/api.md) lists every route.

| Example | What it does |
|---|---|
| [walk_over_http.py](walk_over_http.py) | Connects Mondo Beni in MuJoCo, switches it to its walking controller and walks it forward for 3 s over the HTTP API, then stands it and disconnects. Needs `hiui[wbc]` and the controller's files; standard library only. `--config`, `--vx`/`--vy`/`--wz`, `--seconds` and `--url` change what it does. |
