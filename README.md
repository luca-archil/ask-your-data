# Ask-Your-Data

A small text-to-SQL app: ask a question in plain English, an open model writes the SQL, and the app runs it
read-only against a SQLite database (a fictional bike-shop chain, "Spoke & Chain") on an
[Archil](https://archil.com) disk.

**Which model?** Whatever `config/model.json` on `main` says. That file is changed only by pull requests
from [Model Scout](https://github.com/luca-archil/model-scout), an agent that re-evaluates new open models
on this app's own data every week. **Merging its PR is the human approval.** The app reads the config
from `main`, so a merge takes effect within seconds, with no redeploy.

```bash
python3 app/ask.py "Which store had the highest revenue in 2025?"   # CLI
python3 app/server.py --port 8080                                     # web page
```

Standard library only (Python 3.10+). Set `HF_TOKEN` to a Hugging Face token with Inference Providers
access, unless you run it in an Archil sandbox whose egress policy adds it. `ASK_DB` points at the SQLite
file (default `/mnt/archil/data/app/app.db`).

`app/trial.py` is what Model Scout runs on a disk *branch* before proposing a model: it answers the app's
shadow questions with the candidate and the champion and logs them to the database, and those writes stay
on the branch.

## Ticket Triage

A second app in this repo: `app/triage.py` routes a customer message to one of 77 banking intents
(Banking77, PolyAI, CC BY 4.0). Its model is `config/triage_model.json`, kept up to date the same way:
Model Scout evaluates candidates and opens a PR, and a human merges it.

```bash
python3 app/triage.py "I still haven't received my new card"
```
