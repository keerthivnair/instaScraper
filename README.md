# Instagram Scraper -- Setup and Usage Guide

This guide covers everything needed to get the Instagram scraper running, from installation and launching Chrome with remote debugging, to understanding the configuration, output structures, and details on how to push this folder to a new Git repository.

---

## Table of Contents

1. Prerequisites
2. Installation
3. Launching Chrome with Remote Debugging
4. instaScraper.py -- Reference
5. Output File Formats & Dataset Structure
6. Issues Faced & Troubleshooting
7. Steps to Push to a New Git Repository

---

## 1. Prerequisites

- **Python 3.10 or higher**
- **Google Chrome** installed
- **An Instagram Account** (you must be logged in on the debugged Chrome window)
- **Linux or Windows OS**

---

## 2. Installation

Install the required third-party dependency:

```bash
pip install -r requirements.txt
playwright install chromium
```

*Note: The scraper is designed to use Python's standard library modules (`json`, `csv`, `os`, `sys`, `random`, `re`, `signal`, `time`, `hashlib`, `datetime`) alongside Playwright for maximum lightweight efficiency and portability.*

---

## 3. Launching Chrome with Remote Debugging

The scraper does not spawn its own independent browser; instead, it attaches to an active instance of Google Chrome that you launch manually. This is critical because it lets the script leverage your logged-in Instagram session, completely bypassing complex login flows and 2FA checks.

Before running the commands below, **close all existing Chrome windows completely**.

### On Windows (Command Prompt / Powershell)
```cmd
"C:\Program Files\Google\Chrome\Application\chrome.exe" --remote-debugging-port=9222 --user-data-dir="C:\chrome-debug-profile"
```

### On Ubuntu/Linux (Terminal)
Depending on your installation path, run one of the following:

* **Option A: Standard Google Chrome (Recommended)**
  ```bash
  google-chrome --remote-debugging-port=9222 --user-data-dir="/home/ubuntu/chrome-debug-profile"
  ```
  *(Or use `/usr/bin/google-chrome` as the absolute path)*

* **Option B: Playwright's Chromium**
  ```bash
  /home/ubuntu/.cache/ms-playwright/chromium-1223/chrome-linux64/chrome --remote-debugging-port=9222 --user-data-dir="/home/ubuntu/chrome-debug-profile"
  ```

* **Option C: Chrome for Testing**
  ```bash
  /home/ubuntu/.cache/puppeteer/chrome/linux-147.0.7727.57/chrome-linux64/chrome --remote-debugging-port=9222 --user-data-dir="/home/ubuntu/chrome-debug-profile"
  ```

### Setting Up the Session:
1. Once the debug window opens, go to [instagram.com](https://www.instagram.com) and log in to your account.
2. Keep the browser open in the background. The script will attach to it automatically via the Chrome DevTools Protocol (CDP) port `9222`.

---

## 4. instaScraper.py

### Running the Script

```bash
python instaScraper.py
```

The scraper will connect to your active Chrome instance, automatically cycle through your defined Tamil Nadu election search queries, locate political profiles, navigate to those accounts, scroll and collect posts, open the posts, and paginate through comments and nested replies. 

Press `Ctrl+C` at any point to stop. The script captures the interrupt signal and gracefully consolidates the datasets and saves progress instantly before exiting.

---

### Configuration

At the top of `instaScraper.py` inside the `CONFIG` block, you can adjust these key parameters:

| Variable | Default | Description |
|---|---|---|
| `CDP_URL` | `http://127.0.0.1:9222` | Chrome DevTools Protocol debugging port link. |
| `SEARCH_QUERIES` | *24 Tamil Nadu political queries* | Extensive keywords covering DMK, AIADMK, TVK, BJP TN, Seeman, Vijay, and direct Tamil political phrases. |
| `TARGET_DATA_COUNT` | `6000` | Target total entries (Posts + Comments) to collect across sessions. |
| `MAX_ACCOUNTS_PER_QUERY` | `10` | Maximum number of search result accounts to process per keyword. |
| `MAX_POSTS_PER_ACCOUNT` | `2000` | Deep-scraping limit. Up to 2000 posts will be collected per profile. |
| `MIN_POST_LIKES` | `0` | Capture threshold (keep at 0 to parse all political posts). |

---

### Key Features & Design Choices

#### 1. Dynamic "Smart" Profile Scroll
Instead of blind scrolling, `scroll_profile(page, target_count)` actively monitors the DOM during each scroll cycle:
- It tracks the live count of loaded posts using `page.locator().count()`.
- It breaks **immediately** if the target count (e.g. 2000 posts) is achieved, or if it detects the bottom of the page (stagnant count for 4 consecutive scrolls). This saves massive amounts of empty scroll time!

#### 2. Dual-Extraction Method (Network Interception + DOM Fallback)
Instagram heavily obfuscates its page source. To ensure robust parsing, `instaScraper.py` runs a two-pronged scraper:
- **Network Interception**: Automatically monitors HTTP responses for GraphQL endpoints (`ds_user_id`, `QueryId`, `child_comment_connection`, etc.) to parse structured, native JSON data streams.
- **DOM Fallback**: If network JSON packets are blocked, the script seamlessly falls back to scraping username spans, timestamps, and localized elements from the visible DOM.

#### 3. Automated Tamil-to-English Translation
To assist in natural language processing (NLP) and election sentiment analysis, the scraper automatically detects Tamil text in comments. It locates and clicks the native Instagram `"See translation"` button in the browser, allowing the DOM to render the English equivalent before saving the translation to the `content_english` field.

#### 4. Persistent Append-Only Architecture & Deduplication
To build large-scale datasets across multiple runs without data loss:
- Everything is written in real-time to `.jsonl` (JSON Lines) and appended to separate `.csv` sheets for posts and comments.
- At startup, the script scans `instagram_posts.jsonl` and loads already-scraped post URLs. It will rapidly skip posts it has already seen, avoiding wasteful API calls or browser scrolling.
- Account-level deduplication operates on a per-session basis, allowing you to resume scraping larger pages to collect newly published posts.

#### 5. Graceful Crash Recovery (Checkpointing)
The script maintains a `scraper_checkpoint.json` file showing which query index and account index was last worked on. This is updated live, allowing quick crash recovery.

#### 6. Smart Anti-Ban Mechanisms
To bypass Instagram's strict bot detection limits:
- Randomized sleep periods are scattered after actions (e.g., clicking, loading pages, expanding comments).
- A randomized **Cool-off Cooldown** (15% chance, 40 to 90 seconds wait) is simulated to emulate natural human reading patterns.

---

### Major Functions

- `load_existing_data()`: Reads local JSONL files on boot to construct deduplication memories.
- `append_post_to_files(post_obj)`: Appends parsed post dictionaries to `instagram_posts.jsonl` and `instagram_posts.csv`.
- `append_comment_to_files(comment_obj)`: Appends parsed comment dictionaries to `instagram_comments.jsonl` and `instagram_comments.csv`.
- `scroll_profile(page, target_count)`: Dynamic scroll loop with early-break triggers.
- `see_translation_if_tamil(element, text)`: Auto-translates Tamil text on the fly.
- `scrape_comments_paginated(page, post_url, account)`: Loops through post comments up to 40 scrolls, expands replies recursively, and checks GraphQL streams.
- `save_consolidated_json()`: Compiles memory into `instagram_data.json` upon completion or exit.

---

## 5. Output File Formats & Dataset Structure

The script produces four primary persistent files, plus one master consolidated compilation:

### 1. `instagram_posts.csv` & `instagram_posts.jsonl`
Contains parent metadata for the political posts collected:
- `post_id`: Stable hashed identifier.
- `post_url`: Direct URL to the post.
- `account`: Poster's handle.
- `likes`: Numeric like count.
- `caption`: Full caption text.
- `hashtags`: List of parsed political hashtags.
- `mentions`: List of tagged handles.
- `scraped_at`: Timestamp of collection.
- `query_source`: Search keyword that yielded this post.

### 2. `instagram_comments.csv` & `instagram_comments.jsonl`
Contains recursive comments and child replies:
- `comment_id`: Unique GraphQL pk or MD5 hash fallback.
- `post_url`: Direct link to parent post.
- `account`: Commenter's handle.
- `content_original`: Original comment content (often Tamil).
- `content_english`: Translated text (if Tamil was translated).
- `is_tamil`: Boolean language indicator.
- `likes`: Comment likes.
- `timestamp`: Creation time.
- `is_reply`: Boolean (`True` if nested reply, `False` if main comment).
- `parent_comment_id`: ID of parent comment (if `is_reply` is `True`).

### 3. `instagram_data.json`
A consolidated, master nested JSON file compiling posts and their respective comments in one clean hierarchal tree, perfect for feeding straight into analytical scripts, Jupyter notebooks, or SQL databases.

---

## 6. Issues Faced & Troubleshooting

- **"Could not connect to Chrome"**: 
  Chrome was not launched with remote debugging flags, or you launched it on a port other than `9222`. Ensure all active Chrome instances are closed, and re-run the launching command from Section 3.
- **"Playwright context closed / target crashed"**: 
  Instagram may occasionally throw a temporary modal or dynamic challenge. Restarting the scraper is completely safe; it will skip existing URLs and pick up where it left off.
- **Rate Limits & Slowdowns**: 
  If you notice Instagram showing "Something went wrong" or taking longer to load, stop the scraper, let the account cool off for a few minutes, or change the account in the debug browser tab, then resume.

---

## 7. Steps to Push to a New Git Repository

To isolate this scraper as a standalone repository and share it on GitHub or GitLab:

### Step 1: Initialize Git
Open your terminal/command prompt, navigate to the `Insta Scraping` directory, and run:
```bash
cd "Insta Scraping"
git init
```

### Step 2: Create a `.gitignore`
It is essential **not** to commit raw scraped datasets or temporary configuration profiles. Create a `.gitignore` file using:
```bash
# On Linux:
echo -e "instagram_*.jsonl\ninstagram_*.csv\ninstagram_data.json\nscraper_checkpoint.json\n__pycache__/\nvenv/\n.DS_Store" > .gitignore

# On Windows (Command Prompt):
echo instagram_posts.jsonl >> .gitignore
echo instagram_comments.jsonl >> .gitignore
echo instagram_posts.csv >> .gitignore
echo instagram_comments.csv >> .gitignore
echo instagram_data.json >> .gitignore
echo scraper_checkpoint.json >> .gitignore
echo __pycache__/ >> .gitignore
```

### Step 3: Stage and Commit the Code
Stage only the configuration, script, requirements, and documentation:
```bash
git add instaScraper.py requirements.txt README.md .gitignore
git commit -m "Initial commit: Production-grade Instagram Political Scraper with persistent storage and auto-translation"
```

### Step 4: Create a Remote Repository on GitHub
1. Log into your GitHub account.
2. Click **New** repository.
3. Give it a name (e.g. `instagram-political-sentiment-scraper`).
4. **Do not** check "Add a README", "Add .gitignore", or "Choose a license" (we already created them!).
5. Click **Create repository**.

### Step 5: Link and Push the Code
Copy the remote repository URL from GitHub and execute:
```bash
# Set your branch name to main
git branch -M main

# Link your local repo to GitHub (replace with your actual GitHub URL)
git remote add origin https://github.com/yourusername/instagram-political-sentiment-scraper.git

# Push the code
git push -u origin main
```

---
*Created for the 2026 Tamil Nadu Elections & Social Media Political Analysis Project.*
