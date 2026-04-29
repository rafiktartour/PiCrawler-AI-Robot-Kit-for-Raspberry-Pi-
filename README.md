# PiCrawler AI — repository layout

This repository is split so **installation stays outside the application code folder**.

| Location | Purpose |
|----------|---------|
| **`gpt_examples/`** | Python app: `gpt_spider.py`, `requirements.txt`, demos, helpers. **You run the robot from here** (`cd gpt_examples` then `sudo python3 gpt_spider.py`). |
| **`installation/`** | **Not** imported by Python. Contains the one-shot Pi installer and SFTP copy notes. |
| **`picrawler/`** | Vendored or local Picrawler package (if present in your tree). |
| **`examples/`** | Other examples (e.g. calibration), if present. |

---

## Quick start on the Raspberry Pi

1. Copy the **entire repo** to the Pi with **SFTP** (FileZilla, WinSCP, or `scp`). See **`installation/COPY_TO_PI.txt`** for step-by-step screen flow.

2. On the Pi, from the **repository root** (the folder that contains both `installation/` and `gpt_examples/`):

   ```bash
   chmod +x installation/install_picrawler_ai.sh
   ./installation/install_picrawler_ai.sh
   ```

   That installs system packages and `pip` dependencies for the code in **`gpt_examples/`** by default.

3. Install SunFounder’s Picrawler / Vilib / Robot HAT stack **first** if you have not already:  
   [PiCrawler — download and run code](https://docs.sunfounder.com/projects/pi-crawler/en/latest/python/python_start/download_and_run_code.html#install-all-the-modules)

4. Set **`ANTHROPIC_API_KEY`**, then run the app from **`gpt_examples/`**:

   ```bash
   cd gpt_examples
   export ANTHROPIC_API_KEY="sk-ant-..."
   sudo python3 gpt_spider.py
   ```

---

## Documentation for the code

Module table, architecture, API keys, and demos are in **`[gpt_examples/README.md](gpt_examples/README.md)`**.

---

## Upload this project to GitHub (Windows / Pi / any PC)

Do this **once** to create the repo online, then **once per machine** to connect and push. Replace `YOUR_USER` and `YOUR_REPO` with your GitHub username and the new repository name.

### 1. Create an empty repository on GitHub

1. Open [https://github.com/new](https://github.com/new).
2. **Repository name:** e.g. `picrawler-ai-kit`.
3. Choose **Public** or **Private**.
4. Leave **Add a README** unchecked (you already have files locally).
5. Click **Create repository**. Leave the page open — it shows the remote URL you will use.

### 2. Secrets (important)

`gpt_examples/keys.py` is in **`.gitignore`** — do **not** remove that. Never commit real API keys. Use **`gpt_examples/keys.example.py`** as a template for others.

### 3. Open a terminal in the repository root

On Windows, use **PowerShell** or **Git Bash** inside the folder that contains **`gpt_examples/`** and **`installation/`** (your project root), for example:

```powershell
cd "d:\Project\robot backup and tools\new code we will see"
```

### 4. Initialize Git and make the first commit

```bash
git init
git add .
git status
git commit -m "Initial commit: PiCrawler AI kit"
```

If `git` is not installed: [Git for Windows](https://git-scm.com/download/win).

### 5. Set the default branch and add GitHub as `origin`

```bash
git branch -M main
git remote add origin https://github.com/YOUR_USER/YOUR_REPO.git
```

If the remote already exists from a previous try:

```bash
git remote remove origin
git remote add origin https://github.com/YOUR_USER/YOUR_REPO.git
```

### 6. Push to GitHub

```bash
git push -u origin main
```

- **HTTPS:** GitHub will ask for a password — use a **[Personal Access Token](https://github.com/settings/tokens)** (classic), not your GitHub account password.
- **SSH (optional):** add an SSH key in GitHub settings, then use  
  `git remote add origin git@github.com:YOUR_USER/YOUR_REPO.git`  
  and `git push -u origin main`.

### 7. Later: push updates after you change files

```bash
cd "d:\Project\robot backup and tools\new code we will see"
git add -A
git status
git commit -m "Short description of what you changed."
git push
```

---

## Installer options

From repo root on the Pi:

```bash
# Default: install deps for ./gpt_examples
./installation/install_picrawler_ai.sh

# Explicit app folder (must contain requirements.txt)
./installation/install_picrawler_ai.sh /home/pi/picrawler/gpt_examples

# Use a venv inside the app folder instead of system pip
./installation/install_picrawler_ai.sh venv
./installation/install_picrawler_ai.sh venv /home/pi/picrawler/gpt_examples
```
