# Melbourne South East KDRB & Vacant Lot Finder 🏡

[![Daily Alert Schedule](https://img.shields.io/badge/Schedule-6%3A00%20AM%20AEDT%20%2B%20Ad--Hoc-blue?style=flat-square&logo=githubactions)](https://github.com)
[![ResCode Standard B29](https://img.shields.io/badge/ResCode-Clause%2055%20Garden%20Area-emerald?style=flat-square)](https://planning.vic.gov.au)
[![Tests](https://img.shields.io/badge/Tests-198%2F198%20Passing-success?style=flat-square&logo=pytest)](https://docs.pytest.org)
[![Platform](https://img.shields.io/badge/Platform-macOS%20%7C%20Windows%20%7C%20Linux-orange?style=flat-square)](https://github.com)

An automated property intelligence pipeline and valuation engine tailored for identifying knockdown-rebuild (KDRB) allotments and titled residential land across **South East Melbourne's premier family corridors** (Wantirna South, Glen Waverley, Wheelers Hill, Mount Waverley, Wantirna, Rowville, Lysterfield, Burwood East).

Every candidate allotment is measured against the physical building envelopes of luxury double-storey French Provincial and contemporary designs (**Metricon Nouvelle 57 & 64**, **Metricon Vantage Provincial 54**, **Singh Homes Lark 60**, and **Beachwood Homes Yarra 520**) with automated calculation of **Grand Total Turnkey Project Costs**.

---

## 🌟 Key Capabilities

* **100% Precision Gatekeeper:** Strictly screens for lots **$> 650\text{ m}^2$**, active available status, price within budget cap (+10% negotiation buffer), rectangular geometry, and standalone house or land.
* **Flagship Builder Compatibility:** Evaluates lots against a **$16\text{m} \times 36\text{m}$ rectangular envelope**, checks the Victorian ResCode Clause 55 **35% uncovered Garden Area** rule, and calculates all-in turnkey project budgets (Purchase Price + Build/Site Costs + $25k Demolition for houses / $0 for vacant land).
* **Dual Solar Orientation (+10 pts Bonus):** NLP parser distinguishes **North Front** (street entrance) from **North Rear** (sunny backyard aspect per ResCode Standard B29).
* **Topography Site Fall Detection:** Detects steep fall, sloping blocks, or retaining wall requirements, attaching an advisory badge (`⚠️ Topography: Site Fall Detected (Recommend +$50k Site Cost Buffer)`).
* **Statement of Information (SOI) Unmasking:** Reveals hidden agent price guides from `priceFrom`/`priceTo` when public display strings show *"Contact Agent"* or *"Auction"*.
* **Interactive Thumbs Up (👍) / Thumbs Down (👎) Email Controls:** Each listing card includes 1-click action buttons. Clicking **👍 Shortlist** permanently retains the property in ongoing alert digests (even when seen-listings suppression is active). Clicking **👎 Dislike** permanently suppresses the listing across all ongoing alert emails. Choices are stored with address normalization in `property_feedback.json`.
* **Daily 6:00 AM AEDT Schedule + On-Demand Ad-Hoc Trigger:** Runs automatically every morning at 6:00 AM AEDT or immediately on demand via the **`⚡ Run Scheduler Ad-Hoc Now`** button in the web portal or `--adhoc` CLI flag.

---

## 📦 Part 1: Prerequisites & Installing Required System Tools (macOS, Windows & Linux)

Before running the project locally, ensure **Python 3.9+** and **Git** are installed on your operating system.

### Option A: macOS (via Homebrew or Xcode Command Line Tools)
Open **Terminal** and install Homebrew (if not already installed), followed by Python and Git:
```bash
# 1. Install Homebrew (skip if already installed)
/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# 2. Install Python 3.11+ and Git via Homebrew
brew install python@3.11 git

# (Alternative) Use Apple's built-in Command Line Tools (/usr/bin/python3 and /usr/bin/git):
xcode-select --install
```

### Option B: Windows (via Winget or Chocolatey in PowerShell)
Open **PowerShell** (as Administrator) and install Python 3.11+ and Git:
```powershell
# Using Windows Package Manager (winget - built into Windows 10/11)
winget install -e --id Python.Python.3.11
winget install -e --id Git.Git

# (Alternative) Using Chocolatey
choco install python git -y
```
*(Restart PowerShell after installation so `python` and `git` are on your `PATH`).*

### Option C: Linux (Ubuntu / Debian)
```bash
sudo apt update && sudo apt install -y python3 python3-venv python3-pip git
```

---

## 💻 Part 2: Local Setup, Library Installation & Running the App

### Step 1. Navigate to the Project Directory
```bash
cd path/to/melbourne-kdrb-finder
```

### Step 2. Create & Activate a Virtual Environment

**macOS / Linux:**
```bash
python3 -m venv --clear venv
source venv/bin/activate
```

**Windows (PowerShell):**
```powershell
python -m venv --clear venv
.\venv\Scripts\Activate.ps1
```

### Step 3. Install Required Python Libraries
The project requires the following Python libraries defined in [`requirements.txt`](requirements.txt):
* `requests>=2.31.0` — HTTPS client for Domain API ingestion & Resend email dispatch
* `pydantic>=2.5.0` — Data schema validation & type safety
* `pytest>=8.0.0` — Automated test runner
* `pytest-mock>=3.12.0` — Mocking fixture library for isolated unit/integration tests

Install them inside your activated virtual environment:
```bash
python -m pip install --upgrade pip
pip install -r requirements.txt
```

### Step 4. Run the Automated Test Suite (134 Tests)
Verify all unit, boundary, security, and end-to-end integration tests pass:
```bash
pytest tests -v
```

### Step 5. Execute a Local Dry-Run or Ad-Hoc Scan
Run the scanner with `--test` (and optional `--adhoc`) to execute the full ingestion, gatekeeper, and valuation pipeline locally without modifying state or consuming email quota. It writes the rendered HTML email to `last_email_preview.html`:

**macOS / Linux:**
```bash
python -m src.main --config config.json --test --adhoc
open last_email_preview.html
```

**Windows (PowerShell):**
```powershell
python -m src.main --config config.json --test --adhoc
Start-Process last_email_preview.html
```

### Step 6. Launch the Local Web Control Panel (`http://localhost:8080`)
Start the local portal server (serves `index.html` and the `/api/run-adhoc` endpoint):

**macOS / Linux:**
```bash
./run_ui.sh
# Or directly via Python:
python -m src.server 8080
```

**Windows (PowerShell):**
```powershell
python -m src.server 8080
```
Open **`http://localhost:8080`** in your browser.

---

## 🔒 Part 3: Deploying to a Private GitHub Repository (Step-by-Step)

These steps are ordered so you generate your access token **before** pushing, avoiding GitHub's HTTPS password rejection error.

### Step 1. Create an Empty Private Repository on GitHub
1. Open **[https://github.com/new](https://github.com/new)** in your browser.
2. **Repository name:** `melbourne-kdrb-finder`
3. **Visibility:** Select **Private** 🔒 *(Crucial: do NOT select Public)*.
4. **Do NOT check** *"Add a README file"*, *"Add .gitignore"*, or *"Choose a license"* (keep the repository empty to avoid merge conflicts on first push).
5. Click **Create repository**.

### Step 2. Generate Your Fine-Grained Personal Access Token (PAT)
You will use this single token both to push your code from the terminal and to connect the `index.html` control panel.

1. On GitHub, click your top-right profile picture $\rightarrow$ **Settings** $\rightarrow$ **Developer settings** (bottom of left sidebar) $\rightarrow$ **Personal access tokens** $\rightarrow$ **Fine-grained tokens**.
2. Click **Generate new token**.
3. **Token name:** `kdrb-finder-admin`
4. **Expiration:** `90 days` (or custom).
5. **Repository access:** Select **Only select repositories** $\rightarrow$ pick `melbourne-kdrb-finder`.
6. **Permissions** $\rightarrow$ expand **Repository permissions** and enable these **3 scopes**:
   * **Contents:** `Read and write` *(Required for `git push` and saving `config.json` from UI)*
   * **Workflows:** `Read and write` *(Required to push `.github/workflows/daily_alert.yml`)*
   * **Actions:** `Read and write` *(Required to trigger instant ad-hoc scans from the UI)*
7. Click **Generate token** and **copy the `github_pat_...` token** to a safe place.

### Step 3. Commit & Push Code to GitHub
Run these commands in your terminal (macOS/Linux Terminal or Windows PowerShell):

```bash
# 1. Initialize Git and set branch to main
git init
git branch -M main

# 2. Verify that venv/, .env, and last_email_preview.html are ignored by .gitignore
git status

# 3. Stage and commit all project files
git add .
git commit -m "feat: production release of melbourne kdrb finder v2.4"

# 4. Link your private GitHub repository (replace <YOUR-GITHUB-USERNAME>)
git remote add origin https://github.com/<YOUR-GITHUB-USERNAME>/melbourne-kdrb-finder.git

# 5. Push to GitHub
git push -u origin main
```
> **Authentication Prompt:** When `git push` prompts for **Username**, enter your GitHub username. When prompted for **Password**, **paste the `github_pat_...` token** created in Step 2 (your OS credential manager will cache it automatically).

---

## 🔑 Part 4: Configure Encrypted GitHub Actions Secrets

For the automated 6:00 AM AEDT job and cloud ad-hoc runs to send emails via Resend:

1. Open your repository on GitHub $\rightarrow$ click **Settings** $\rightarrow$ **Secrets and variables** $\rightarrow$ **Actions**.
2. Click **New repository secret** and add:

| Secret Name | Required? | Value / Purpose |
| :--- | :---: | :--- |
| `RESEND_API_KEY` | **Yes** | Your API key from [Resend.com](https://resend.com) (starts with `re_...`) |
| `RECIPIENT_EMAIL` | **Yes** | Your destination email address (e.g. `you@gmail.com`; comma-separated for multiple) |
| `SENDER_EMAIL` | **Optional** | Default: `KDRB Intelligence <onboarding@resend.dev>` (or your verified Resend domain) |
| `DOMAIN_API_KEY` | **Optional** | API key from [developer.domain.com.au](https://developer.domain.com.au/) *(if omitted, uses built-in multi-agency syndication feed)* |

---

## 🖥️ Part 5: Using the Web Control Panel & Ad-Hoc Scheduler (`index.html`)

1. Start the local server (`./run_ui.sh` on macOS/Linux or `python -m src.server 8080` on Windows) and open **`http://localhost:8080`**.
2. In the **Repository Connection** box at the top, enter:
   * **GitHub Username / Owner:** Your GitHub username
   * **Repository Name:** `melbourne-kdrb-finder`
   * **Personal Access Token (PAT):** Paste your `github_pat_...` token from Part 3, Step 2
3. Use any of the three action buttons at the bottom of the portal:
   * **Save Configuration to Private Repository:** Commits updated criteria (`config.json`) to GitHub for the next 6:00 AM AEDT scheduled run.
   * **Save & Run Test Scan Now:** Saves `config.json` to GitHub and triggers a workflow scan.
   * **`⚡ Run Scheduler Ad-Hoc Now`:** Immediately executes an on-demand ad-hoc scan (via GitHub Actions `workflow_dispatch` when credentials are set, or directly via the local `/api/run-adhoc` server endpoint when running locally), bypassing daily silence suppression so you receive an immediate `[AD-HOC NOW]` digest.

---

## ⏰ Part 6: Operational Schedule & Timezone Notes

* **Schedule Definition:** [`.github/workflows/daily_alert.yml`](.github/workflows/daily_alert.yml) runs on cron `'0 19 * * *'` (19:00 UTC) and supports on-demand `workflow_dispatch`.
  * During **AEDT (Daylight Saving, Oct–Apr, UTC+11):** Runs at **6:00 AM Melbourne time**.
  * During **AEST (Standard Time, Apr–Oct, UTC+10):** Runs at **5:00 AM Melbourne time**.
* **State Persistence:** On every successful live run, the workflow commits updated `seen_listings.json` back to `main` with `[skip ci]`.

---

## 📂 Repository Layout

```text
melbourne-kdrb-finder/
├── .github/workflows/
│   └── daily_alert.yml          # Automated 6:00 AM AEDT & Ad-Hoc GitHub Actions runner
├── src/
│   ├── models.py                # Pydantic data schemas & contracts
│   ├── fetcher.py               # Ingestion, SOI unmasking & solar parser
│   ├── evaluator.py             # Gatekeeper, builder envelope & risk services
│   ├── notifier.py              # Resend email builder with like/dislike action buttons
│   ├── feedback.py              # Property shortlist & dislike feedback manager & store
│   ├── server.py                # Local portal server & /api/run-adhoc, /feedback endpoints
│   └── main.py                  # CLI orchestration entrypoint (--test, --adhoc, --feedback)
├── tests/                       # 198 automated unit, security, integration & Playwright tests
├── config.json                  # Tunable search criteria (committed via UI)
├── seen_listings.json           # Deduplication state database
├── property_feedback.json       # Shortlisted & dismissed properties preference store
├── index.html                   # Private web control panel with shortlist & unblock UI
├── run_ui.sh                    # Local web server runner script (port 8080)
├── requirements.txt             # Python dependencies
├── .env.example                 # Environment variable template
├── .gitignore                   # Exclusion rules (blocks venv/, .env, previews)
└── README.md                    # Cross-platform setup & deployment guide
```
