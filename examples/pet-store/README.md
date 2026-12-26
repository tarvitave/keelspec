# The pet store

A small pet adoption shelter, and the example the KeelSpec course builds on:
**<https://keelspec.com/learn/>**.

It is a real, runnable application, with only the Python standard library:

- `petstore/`: the app. `catalog.py` lists the pets, `adoptions.py` records adoptions
  and charges the fee, and `api.py` serves both as JSON (`python -m petstore`).
- `tests/`: the app's own unit tests (`python -m unittest discover -s tests -q`).
- `shelter_server/`: two MCP servers that give the AI helper its tools
  (`python -m shelter_server catalog` and `python -m shelter_server adoptions`). They
  need `pip install "keelspec[runtime]"`.

And it has a product, as code:

- `product/features/`: two shipped features and two `ready` for the factory line.
- `product/rules/`, `constraints/`, `terms/`: what the features are grounded in.
- `product/agents/AGENT-adoption-helper.md`: an AI helper that answers questions
  and screens adoption requests.
- `product/tools/`, `product/policies/`: what it may call, and what decides each call.
  It never refunds a fee, and never records an adoption without the shelter manager.
- `product/workflows/WF-adoption.md`: an adoption request from form to recorded
  adoption, with a human approval before any fee is charged.
- `product/scenarios/`: eight scenarios, including a prompt injection.
- `product.config.yaml`: the types, and the `delivery` block the factory line reads.

And an agent built without KeelSpec's runtime:

- `front_desk.py`: plain Python and the MCP client, no model. It reaches the
  shelter's tools only through `keelspec gateway AGENT-adoption-helper`, so the
  helper's policies decide its calls too: a refund is denied, and an adoption waits
  for the shelter manager. See `docs/gateway.md` in the KeelSpec repository.

Copy it into a git repository of your own before you start:

```bash
cp -r examples/pet-store ~/pet-store && cd ~/pet-store
git init -b main && git add -A && git commit -m "the pet store"
keelspec validate
keelspec simulate
```

`conftest.py` is only for the KeelSpec repository's own test run; it is harmless in
your copy.
