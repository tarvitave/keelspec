---
title: Lesson 1: Set up the pet store — Learn KeelSpec
description: Install KeelSpec, copy the pet store into a git repository of your own, run the app and its tests, and run the gate for the first time.
url: https://keelspec.com/learn/01-setup.html
---
# Set up the pet store

Install KeelSpec, copy the pet store into a git repository of your own, run the app and its tests, and run the gate for the first time.

The course builds on one small application: a pet adoption shelter. It has a JSON
API, a catalogue of six animals, adoptions that charge a fee, and an AI helper that
answers questions and screens adoption requests. It uses only Python's standard
library, so nothing in it needs installing except KeelSpec.

## What you need

- Python 3.10 or later, and git.
- For lesson 6, optionally, [Claude
 Code](https://docs.anthropic.com/en/docs/claude-code), if you want a real coding agent to write the changes. The replay shows the
 same run without one.

## 1. Install KeelSpec

```
python -m venv .venv
. .venv/bin/activate                 # Windows: .venv\Scripts\activate
pip install "keelspec[runtime]"      # the core, plus the MCP client lesson 3 uses
keelspec --help
```

## 2. Copy the pet store into a repository of your own

The example lives in the KeelSpec repository. Copy it out, so every change you make
is yours, and make it a git repository: the factory line in lesson 6 works on
branches.

```
git clone --depth 1 https://github.com/tarvitave/keelspec keelspec-src
cp -r keelspec-src/examples/pet-store ~/pet-store
#   Windows: xcopy /E /I keelspec-src\examples\pet-store %USERPROFILE%\pet-store
cd ~/pet-store
git init -b main && git add -A && git commit -m "the pet store"
```

## 3. Look around

```
product.config.yaml   what a spec is in this project: its types, fields and checks
product/              the specs: features, rules, terms, an agent, tools, policies,
                      a workflow and its scenarios
build/                the compiled bundle, product.generated.json (committed)
petstore/             the application: catalog.py, adoptions.py, api.py
shelter_server/       the MCP servers that give the AI helper its tools
tests/                the application's own unit tests
data/pets.json        the animals
```

Start the app and ask it for the pets, in a second terminal:

```
python -m petstore                       # http://127.0.0.1:8000/pets
curl http://127.0.0.1:8000/pets/P-101    # or open it in a browser
```

## 4. Run the tests and the gate

`keelspec validate` is the gate. It reads `product.config.yaml`, every
spec under `product/` and the compiled bundle, and exits 1 if anything is wrong.
That exit code is the whole contract: put it in CI and a broken spec cannot merge.

```
# The shelter's own tests: plain unittest, no dependencies.
pet-store $ python -m unittest discover -s tests -q
----------------------------------------------------------------------
Ran 9 tests in 1.0s

OK
# The gate. It reads product.config.yaml and every spec under product/.
pet-store $ keelspec validate

keelspec: features 4, rules 1, constraints 1, terms 3, agents 1, tools 2, policies 5, scenarios 8, workflows 1 — 0 error(s), 0 warning(s).
```

## Try it yourself

1. Add a seventh pet to `data/pets.json` and run the tests again. One fails:
 `test_lists_pets` counts the available pets. Decide whether the test or the
 data is wrong, and fix it.
1. Run `keelspec validate; echo $?` and note the exit code. You will break it on
 purpose in the next lesson.

This course builds one thing: a small pet adoption shelter, run the way a regulated team would run it. By the end, an AI agent will propose changes to it, and a gate that calls no model will decide which ones a person has to see.

First, the shelter's own tests. They're plain unittest. Nine pass.

Now the gate. keelspec validate reads the project's config and every spec under product. Four features, a rule, a constraint, three terms, one agent, two tools, five policies, eight scenarios and a workflow. No errors. That last line, and its exit code, is what CI reads.

[Back to the front page](/)
