# Contributing

Contributions, bug reports, and ideas that make self-hosting simpler are welcome!

## Local Development

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
DATA_DIR=./data python run.py
```

The app starts on `http://127.0.0.1:5022`.

## Running Tests

```bash
python -m unittest discover -s tests -v
```

## Pull Request Guidelines

- Keep external runtime dependencies minimal.
- Never commit `.env`, `data/`, `*.db`, API keys, or personal coordinates.
- Update tests in `tests/test_tracker.py` for any route, database, or settings changes.
- Verify that the Docker image builds cleanly (`docker compose build`) and `/healthz` returns `200 OK`.
