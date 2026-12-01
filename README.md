# RelayForge Agent Studio

React and FastAPI studio for tracing nine agents from a thumbnail brief to a downloadable artifact bundle.

![Completed nine-agent run with the execution graph and artifacts](docs/completed-run.png)

## Trace a complete run

Start the golden preset in fixture mode, select a graph node to inspect its output, then download the artifact bundle. The manifest and final thumbnail make the result inspectable after the run.

<details><summary>Inspect the final thumbnail and quality report</summary>

![Fixture output, mobile thumbnail preview and quality report from a completed run](docs/final-artifact.png)

</details>

## Run locally

Node 22+ and Python 3.11+.

```sh
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[test]"
npm ci
npm run build
python -m uvicorn app.main:app --port 3000
```

Open http://127.0.0.1:3000. Fixture mode uses no model credentials. The golden integration test checks run completion, all nine roles, image dimensions and the downloadable ZIP.

## Source layout

[frontend/](frontend/) contains the React studio. [app/orchestration/](app/orchestration/) manages the run lifecycle. [skills/thumbgen/](skills/thumbgen/) contains workflow contracts, [app/providers/](app/providers/) contains image adapters, and [demo/golden/input/](demo/golden/input/) provides generated reference images.

## Verify

```sh
npm run typecheck
python -m pytest -q tests/integration
```
