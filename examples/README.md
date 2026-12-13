# hiApp examples

How to use hiApp from your own code. Each example runs against a hiApp server you start
yourself (`hiapp`); the [HTTP API](../docs/api.md) lists every route.

| Example | What it does |
|---|---|
| [walk_over_http.py](walk_over_http.py) | Connects Mondo Beni in MuJoCo, switches it to its walking controller and walks it forward for 3 s over the HTTP API, then stands it and disconnects. Needs `hiapp[wbc]` and the controller's files; standard library only. `--config`, `--vx`/`--vy`/`--wz`, `--seconds` and `--url` change what it does. |
