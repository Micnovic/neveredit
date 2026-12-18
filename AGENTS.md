# Agent Notes

## Python Virtual Environment

Do **not** create a `.venv/` directory inside the repository — the project is synced across machines via Google Drive and virtual environments should stay outside the workspace.

The project's Python 3.12 virtual environment lives at `~/.venvs/neveredit`.

- Activate in a shell:
  ```sh
  source ~/.venvs/neveredit/bin/activate
  ```
- Or invoke directly:
  ```sh
  ~/.venvs/neveredit/bin/python -m pytest -q
  ~/.venvs/neveredit/bin/python -m neveredit.modernui
  ```
- Recreate on a new machine (from the project root):
  ```sh
  /opt/homebrew/bin/python3.12 -m venv ~/.venvs/neveredit
  ~/.venvs/neveredit/bin/python -m pip install -U pip
  ~/.venvs/neveredit/bin/python -m pip install -r requirements.txt
  ```

See [README.md](README.md#instructions) for full setup, CLI, UI, and cross-platform app build commands.
