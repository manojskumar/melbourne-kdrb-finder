# Melbourne South East KDRB & Vacant Lot Finder 🏡

[![Daily Alert Schedule](https://img.shields.io/badge/Schedule-6%3A00%20AM%20AEDT-blue?style=flat-square&logo=githubactions)](https://github.com)
[![ResCode Standard B29](https://img.shields.io/badge/ResCode-Clause%2055%20Garden%20Area-emerald?style=flat-square)](https://planning.vic.gov.au)
[![Tests](https://img.shields.io/badge/Tests-118%2F118%20Passing-success?style=flat-square&logo=pytest)](https://docs.pytest.org)
[![SRE Verified](https://img.shields.io/badge/SRE-macOS%20%26%20CI%20Verified-orange?style=flat-square&logo=apple)](https://github.com)

An automated property intelligence pipeline and valuation engine tailored for identifying knockdown-rebuild (KDRB) allotments and titled residential land across **South East Melbourne's premier family corridors** (Wantirna South, Glen Waverley, Wheelers Hill, Mount Waverley, Wantirna, Rowville, Lysterfield, Burwood East).

Every candidate allotment is measured against the physical building envelopes of luxury double-storey French Provincial and contemporary designs (**Metricon Nouvelle 57 & 64**, **Metricon Vantage Provincial 54**, **Singh Homes Lark 60**, and **Beachwood Homes Yarra 520**) with automated calculation of **Grand Total Turnkey Project Costs**.

---

## ⚠️ Important macOS SRE Note: Why `python3` Gives `Killed: 9` on This Mac

On this Mac, `/usr/local/bin/python3` is a legacy 2018 Python 3.6 (`i386`/`x86_64`) symlink (`../../../Library/Frameworks/Python.framework/Versions/3.6/bin/python3`). Because `/usr/local/bin` appears before `/usr/bin` in your `$PATH`, typing bare `python3` before activating the virtual environment invokes that 2018 binary, which macOS Apple Mobile File Integrity (AMFI) immediately terminates with **`SIGKILL` (`Killed: 9` / Exit Code 137)**.

* **The Healthy Python Binary:** Apple's native `arm64e` Python 3.9.6 is located at **`/usr/bin/python3`**.
* **Pre-Built Virtual Environment:** The `./venv` directory in this workspace is **already built and provisioned** against `/usr/bin/python3` with all required packages (`pydantic`, `requests`, `pytest`) installed.
* **Rule of Thumb:**
  1. Do **not** run `python3 -m venv venv`. Simply run `source venv/bin/activate` (which places `./venv/bin` first in `$PATH`, bypassing `/usr/local/bin/python3`), **or** invoke `./venv/bin/python3` directly.
  2. If you ever need to rebuild `venv` from scratch, always use the explicit system path with `--clear`:
     ```bash
     /usr/bin/python3 -m venv --clear venv
     ```
  3. *(Optional Permanent Cleanup)* To stop `/usr/local/bin/python3` from shadowing `/usr/bin/python3` across your Mac, you can remove the broken 2018 symlink:
     ```bash
     sudo rm -f /usr/local/bin/python3 /usr/local/bin/pip3
     ```

---

## 💻 Part 1: Running Locally on Your Mac (Zero-Error Commands)

### Step 1. Navigate to the Project Directory
```bash
cd /Users/manojkumarshyamm/.gemini/antigravity/scratch/melbourne-kdrb-finder
```

### Step 2. Activate the Pre-Built Virtual Environment
```bash
source venv/bin/activate
```
*(Verify you are using the healthy binary by running `which python` — it will output `.../melbourne-kdrb-finder/venv/bin/python`).*

### Step 3. Run the Automated Test Suite (118 Tests)
```bash
./venv/bin/pytest tests -v
```

### Step 4. Execute a Local Dry-Run Scan
Run the scanner with `--test`. This executes the full ingestion, gatekeeper, and valuation pipeline without modifying state or consuming email quota, writing a preview to `last_email_preview.html`:
```bash
./venv/bin/python3 -m src.main --config config.json --test
open last_email_preview.html
```

### Step 5. Launch the Local Web Control Panel (`http://localhost:8080`)
`run_ui.sh` has been hardened to automatically use `./venv/bin/python3` (falling back to `/usr/bin/python3`) so it never triggers `Killed: 9`:
```bash
./run_ui.sh
```
Open **`http://localhost:8080`** in your browser.

---

## 🔒 Part 2: Deploying to a Private GitHub Repository (Step-by-Step)

These steps are ordered so you generate your access token **before** pushing, avoiding GitHub's HTTPS password rejection error.

### Step 1. Create an Empty Private Repository on GitHub
1. Open **[https://github.com/new](https://github.com/new)** in your browser.
2. **Repository name:** `melbourne-kdrb-finder`
3. **Visibility:** Select **Private** 🔒 *(Crucial: do NOT select Public)*.
4. **Do NOT check** *"Add a README file"*, *"Add .gitignore"*, or *"Choose a license"* (keep the repository completely empty so there are no merge conflicts on first push).
5. Click **Create repository**.

### Step 2. Generate Your Fine-Grained Personal Access Token (PAT)
You will use this single token both to push your code from Terminal and to connect the `index.html` control panel.

1. On GitHub, click your top-right profile picture $\rightarrow$ **Settings** $\rightarrow$ **Developer settings** (bottom of left sidebar) $\rightarrow$ **Personal access tokens** $\rightarrow$ **Fine-grained tokens**.
2. Click **Generate new token**.
3. **Token name:** `kdrb-finder-admin`
4. **Expiration:** `90 days` (or custom).
5. **Repository access:** Select **Only select repositories** $\rightarrow$ pick `melbourne-kdrb-finder`.
6. **Permissions** $\rightarrow$ expand **Repository permissions** and set:
   * **Contents:** `Read and write` *(Required for `git push` and saving `config.json` from UI)*
   * **Workflows:** `Read and write` *(Required to push `.github/workflows/daily_alert.yml`)*
   * **Actions:** `Read and write` *(Required to trigger instant scans from the UI)*
7. Scroll down, click **Generate token**, and **copy the `github_pat_...` token** to a safe place.

### Step 3. Commit & Push Code from Your Mac Terminal
Run these commands in your terminal:

```bash
cd /Users/manojkumarshyamm/.gemini/antigravity/scratch/melbourne-kdrb-finder

# 1. Initialize Git and set branch to main
git init
git branch -M main

# 2. Verify that venv/ and .env are ignored by .gitignore
git status

# 3. Stage and commit all project files
git add .
git commit -m "feat: production release of melbourne kdrb finder v2.4"

# 4. Link your private GitHub repository (replace <YOUR-GITHUB-USERNAME>)
git remote add origin https://github.com/<YOUR-GITHUB-USERNAME>/melbourne-kdrb-finder.git

# 5. Push to GitHub
git push -u origin main
```
> **Authentication Prompt:** When `git push` asks for your **Username**, enter your GitHub username. When it asks for **Password**, **paste the `github_pat_...` token** you created in Step 2 (macOS Keychain will save it automatically for future pushes).

---

## 🔑 Part 3: Configure GitHub Actions Secrets

For the 6:00 AM AEDT automated email job to send emails via Resend, add your runtime secrets to the repository:

1. Open your repository on GitHub $\rightarrow$ click **Settings** (top tab) $\rightarrow$ **Secrets and variables** (left sidebar) $\rightarrow$ **Actions**.
2. Click **New repository secret** and add:

| Secret Name | Required? | Value / Purpose |
| :--- | :---: | :--- |
| `RESEND_API_KEY` | **Yes** | Your API key from [Resend.com](https://resend.com) (starts with `re_...`) |
| `RECIPIENT_EMAIL` | **Yes** | Your destination email address (e.g. `you@gmail.com`; comma-separated for multiple) |
| `SENDER_EMAIL` | **Optional** | Default: `KDRB Intelligence <onboarding@resend.dev>` (or your verified Resend domain) |
| `DOMAIN_API_KEY` | **Optional** | API key from [developer.domain.com.au](https://developer.domain.com.au/) *(if omitted, uses built-in multi-agency syndication feed)* |

---

## 🖥️ Part 4: Connect the Web Control Panel (`index.html`)

1. Start the local UI server if not already running:
   ```bash
   ./run_ui.sh
   ```
2. Open **`http://localhost:8080`** in your browser.
3. In the **Repository Connection** box at the top, enter:
   * **GitHub Username / Owner:** Your GitHub username
   * **Repository Name:** `melbourne-kdrb-finder`
   * **Personal Access Token (PAT):** Paste your `github_pat_...` token from Part 2, Step 2
4. Click **"Sync Current Criteria from Repo"** to verify connectivity (you will see a green confirmation banner).
5. Adjust any criteria (land size, budget, suburbs, facing direction, or alert mode) and click **"Save & Run Test Scan Now"** to commit to GitHub and trigger an immediate cloud scan.

---

## ⏰ Part 5: Operational Schedule & Timezone Notes

* **Schedule Definition:** [`.github/workflows/daily_alert.yml`](.github/workflows/daily_alert.yml) runs on cron `'0 19 * * *'` (19:00 UTC).
  * During **AEDT (Daylight Saving, Oct–Apr, UTC+11):** Runs at **6:00 AM Melbourne time**.
  * During **AEST (Standard Time, Apr–Oct, UTC+10):** Runs at **5:00 AM Melbourne time**.
* **State Persistence:** On every successful live run, the workflow commits updated `seen_listings.json` back to `main` with `[skip ci]` using its built-in `permissions: contents: write` token.

---

## 📂 Repository Layout

```text
melbourne-kdrb-finder/
├── .github/workflows/
│   └── daily_alert.yml      # Automated 6:00 AM AEDT GitHub Actions runner
├── src/
│   ├── models.py            # Pydantic data schemas & contracts
│   ├── fetcher.py           # Ingestion, SOI unmasking & solar parser
│   ├── evaluator.py         # Gatekeeper, builder envelope & risk services
│   ├── notifier.py          # Resend email builder with XSS sanitization
│   └── main.py              # CLI orchestration entrypoint
├── tests/                   # 118 automated unit and integration tests
├── config.json              # Tunable search criteria (committed via UI)
├── seen_listings.json       # Deduplication state database
├── index.html               # Private web control panel
├── run_ui.sh                # Hardened local web server runner (port 8080)
├── requirements.txt         # Locked Python dependencies
├── .env.example             # Environment variable template
├── .gitignore               # Exclusion rules (blocks venv/, .env, previews)
└── README.md                # SRE-verified operations & deployment guide
```
