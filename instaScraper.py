import json
import csv
import os
import random
import re
import signal
import sys
import time
import hashlib
from datetime import datetime
from playwright.sync_api import sync_playwright

# =========================================================
# CONFIG
# =========================================================

CDP_URL = "http://127.0.0.1:9222"

SEARCH_QUERIES = [
    # TVK / Vijay
    "tvk",
    "tvk party",
    "thalapathy vijay politics",
    "vijay political speech",
    "vijay 2026",
    "tvk rally",
    "தமிழக வெற்றி கழகம்",
    "தளபதி விஜய் அரசியல்",

    # TN Elections
    "tamil nadu election 2026",
    "tn election",
    "2026 assembly election",
    "தமிழ்நாடு தேர்தல்",

    # Political parties
    "dmk",
    "aiadmk",
    "bjp tamil nadu",
    "naam tamilar",
    "seeman speech",

    # Sentiment / discourse
    "vijay vs dmk",
    "tvk supporters",
    "tvk memes",
    "vijay fans politics",

    # Tamil queries
    "டிவிகே",
    "தமிழக அரசியல்",
]

TARGET_DATA_COUNT = 6000  # Scrapes until total comments + posts >= 6000
MAX_ACCOUNTS_PER_QUERY = 10
MAX_POSTS_PER_ACCOUNT = 2000
MIN_POST_LIKES = 0  # Set to 0 to capture all election posts

# =========================================================
# GLOBAL STORAGE
# =========================================================

search_results = set()

visited_accounts = set()
visited_posts = set()

posts_data = {}
comments_data = {}

current_post = None
current_query = ""

# =========================================================
# UTILITIES
# =========================================================

def random_sleep(a=2, b=5):
    t = random.uniform(a, b)
    print(f"[sleep] {t:.1f}s")
    time.sleep(t)

def is_tamil(text):
    if not text:
        return False
    # Tamil Unicode block range: \u0b80 to \u0bff
    return any('\u0b80' <= char <= '\u0bff' for char in text)

def extract_post_id(url):
    match = re.search(r"/(?:p|reel|tv)/([A-Za-z0-9_-]+)", url)
    return match.group(1) if match else hashlib.md5(url.encode()).hexdigest()

# =========================================================
# PERSISTENT STORAGE APPEND & LOAD
# =========================================================

def append_post_to_files(post_obj):
    # 1. Append to JSONL
    with open("instagram_posts.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(post_obj, ensure_ascii=False) + "\n")
    
    # 2. Append to CSV
    csv_path = "instagram_posts.csv"
    write_header = not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0
    headers = [
        "post_id", "post_url", "account", "caption", "hashtags", 
        "mentions", "likes", "comments_count", "query_source", 
        "scraped_at", "language"
    ]
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        if write_header:
            writer.writeheader()
        
        # Prepare lists for CSV formatting
        row = post_obj.copy()
        row["hashtags"] = ", ".join(row.get("hashtags", []))
        row["mentions"] = ", ".join(row.get("mentions", []))
        
        # Select only valid columns
        row_filtered = {k: row.get(k, "") for k in headers}
        writer.writerow(row_filtered)

def append_comment_to_files(comment_obj):
    # 1. Append to JSONL
    with open("instagram_comments.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(comment_obj, ensure_ascii=False) + "\n")
        
    # 2. Append to CSV
    csv_path = "instagram_comments.csv"
    write_header = not os.path.exists(csv_path) or os.path.getsize(csv_path) == 0
    headers = [
        "comment_id", "post_url", "username", "comment", "comment_likes", 
        "reply_count", "is_reply", "parent_comment_id", "language", "scraped_at"
    ]
    with open(csv_path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        if write_header:
            writer.writeheader()
        
        row_filtered = {k: comment_obj.get(k, "") for k in headers}
        writer.writerow(row_filtered)

def load_existing_data():
    global visited_posts
    global comments_data
    global visited_accounts
    global posts_data
    
    # Load Visited Posts
    if os.path.exists("instagram_posts.jsonl"):
        try:
            with open("instagram_posts.jsonl", "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    obj = json.loads(line)
                    post_url = obj.get("post_url")
                    if post_url:
                        visited_posts.add(post_url)
                        posts_data[post_url] = obj
            print(f"[startup] Loaded {len(visited_posts)} already visited posts.")
        except Exception as e:
            print(f"[startup] Error loading visited posts: {e}")
            
    # Load Visited Comments
    if os.path.exists("instagram_comments.jsonl"):
        try:
            with open("instagram_comments.jsonl", "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    obj = json.loads(line)
                    cid = obj.get("comment_id")
                    if cid:
                        comments_data[cid] = obj
            print(f"[startup] Loaded {len(comments_data)} already visited comments.")
        except Exception as e:
            print(f"[startup] Error loading visited comments: {e}")

# =========================================================
# CHECKPOINT SYSTEM
# =========================================================

def save_checkpoint(query_index, account_index):
    checkpoint = {
        "query_index": query_index,
        "account_index": account_index,
        "last_saved_at": datetime.now().isoformat()
    }
    with open("scraper_checkpoint.json", "w", encoding="utf-8") as f:
        json.dump(checkpoint, f, indent=2)

def load_checkpoint():
    if os.path.exists("scraper_checkpoint.json"):
        try:
            with open("scraper_checkpoint.json", "r", encoding="utf-8") as f:
                checkpoint = json.load(f)
                return checkpoint.get("query_index", 0), checkpoint.get("account_index", 0)
        except Exception as e:
            print(f"[checkpoint] Error loading checkpoint: {e}")
    return 0, 0

# =========================================================
# CONSOLIDATED DATA SAVER
# =========================================================

def save_consolidated_json():
    # Build consolidated output: each post with its comments nested inside
    all_posts = []
    
    for post_url, post_info in posts_data.items():
        # Gather comments belonging to this post
        post_comments = [
            c for c in comments_data.values()
            if c.get("post_url") == post_url
        ]
        
        all_posts.append({
            "post_url": post_info["post_url"],
            "account": post_info["account"],
            "caption": post_info["caption"],
            "likes": post_info["likes"],
            "scraped_at": post_info["scraped_at"],
            "comment_count": len(post_comments),
            "comments": post_comments
        })
        
    total_comments = len(comments_data)
    
    output = {
        "summary": {
            "total_posts_scraped": len(all_posts),
            "total_comments_scraped": total_comments,
            "accounts_scraped": list(visited_accounts),
            "generated_at": datetime.now().isoformat()
        },
        "posts": all_posts
    }
    
    with open("instagram_data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
        
    print("\n===================================")
    print("CONSOLIDATED DATA SAVED TO instagram_data.json")
    print("===================================")
    print(f"Total Unique Posts    : {len(all_posts)}")
    print(f"Total Unique Comments : {total_comments}")
    print(f"Total Unique Accounts : {len(visited_accounts)}")
    print("===================================\n")

# =========================================================
# NETWORK INTERCEPTOR
# =========================================================

def build_response_handler():
    def handle_response(response):
        global search_results
        global comments_data
        global current_post
        global current_query

        try:
            url = response.url
            if "graphql" not in url:
                return

            try:
                data = response.json()
            except:
                return

            text_dump = json.dumps(data)

            # -------------------------------------------------
            # SEARCH API INTERCEPTOR
            # -------------------------------------------------
            if "topsearch_connection" in text_dump:
                try:
                    users = data["data"]["xdt_api__v1__fbsearch__topsearch_connection"]["users"]
                    for u in users:
                        user = u["user"]
                        username = user.get("username")
                        if username:
                            search_results.add(username)
                            print(f"[FOUND USER NETWORK] {username}")
                except Exception:
                    pass

            # -------------------------------------------------
            # COMMENTS API INTERCEPTOR
            # -------------------------------------------------
            if "comment_like_count" in text_dump:
                try:
                    connection = data["data"]["xdt_api__v1__media__media_id__comments__connection"]
                    edges = connection["edges"]
                except Exception:
                    return

                for edge in edges:
                    try:
                        node = edge["node"]
                        comment_id = str(node.get("pk"))

                        if comment_id in comments_data:
                            continue

                        user = node.get("user") or {}
                        comment_text = node.get("text") or ""
                        lang = "ta" if is_tamil(comment_text) else "en"

                        comment_obj = {
                            "comment_id": comment_id,
                            "post_url": current_post,
                            "username": user.get("username"),
                            "comment": comment_text,
                            "comment_likes": node.get("comment_like_count", 0),
                            "reply_count": node.get("child_comment_count", 0),
                            "is_reply": False,
                            "parent_comment_id": None,
                            "language": lang,
                            "scraped_at": datetime.now().isoformat()
                        }

                        comments_data[comment_id] = comment_obj
                        append_comment_to_files(comment_obj)
                        print(f"[NETWORK COMMENT] {comment_obj['username']}: {comment_text[:80]} ({lang})")

                        # Handle nested child comments inside GraphQL response
                        if "child_comment_connection" in node:
                            child_edges = node["child_comment_connection"].get("edges", [])
                            for c_edge in child_edges:
                                try:
                                    c_node = c_edge["node"]
                                    c_id = str(c_node.get("pk"))
                                    if c_id in comments_data:
                                        continue
                                    c_text = c_node.get("text") or ""
                                    c_user = c_node.get("user") or {}
                                    c_lang = "ta" if is_tamil(c_text) else "en"

                                    reply_obj = {
                                        "comment_id": c_id,
                                        "post_url": current_post,
                                        "username": c_user.get("username"),
                                        "comment": c_text,
                                        "comment_likes": c_node.get("comment_like_count", 0),
                                        "reply_count": 0,
                                        "is_reply": True,
                                        "parent_comment_id": comment_id,
                                        "language": c_lang,
                                        "scraped_at": datetime.now().isoformat()
                                    }
                                    comments_data[c_id] = reply_obj
                                    append_comment_to_files(reply_obj)
                                    print(f"  [NETWORK REPLY] {reply_obj['username']}: {c_text[:80]} ({c_lang})")
                                except:
                                    pass

                    except Exception:
                        pass

        except Exception:
            pass

    return handle_response

# =========================================================
# SEARCH KEYWORD
# =========================================================

def search_keyword(page, query):
    global search_results
    search_results.clear()

    print("\n===================================")
    print(f"SEARCHING QUERY: {query}")
    print("===================================")

    page.goto("https://www.instagram.com/")
    random_sleep(4, 6)

    # Click search button
    try:
        page.click('svg[aria-label="Search"]')
    except:
        pass

    random_sleep(2, 3)

    # Find search text input
    search_input = page.query_selector('input[placeholder="Search"]')
    if not search_input:
        print("[!] Search input selector not found, attempting URL direct search...")
        # Direct fallback exploration URL
        page.goto(f"https://www.instagram.com/explore/tags/{query}/")
        random_sleep(5, 7)
        return []

    # Type query with human delay to trigger API
    search_input.click()
    search_input.fill("")
    search_input.type(query, delay=150)
    random_sleep(5, 8)

    # DOM Fallback extraction
    if len(search_results) == 0:
        print("[!] Interceptor found 0 profiles, using DOM fallback extraction...")
        try:
            dom_users = page.evaluate(r"""() => {
                let results = [];
                let links = document.querySelectorAll('a[href^="/"]');
                for (let link of links) {
                    let href = link.getAttribute('href');
                    if (!href || href.length < 3) continue;
                    let username = href.replace(/^\/|\/$/g, '');
                    if (username.includes('/')) continue;
                    
                    // Filter matching search profiles
                    let img = link.querySelector('img');
                    if (!img) continue;
                    let alt = img.getAttribute('alt') || '';
                    if (alt.includes('profile picture') || alt.includes('avatar')) {
                        results.push(username);
                    }
                }
                return results;
            }""")

            for u in dom_users:
                search_results.add(u)
                print(f"[FOUND USER DOM] {u}")

        except Exception as e:
            print(f"DOM fallback error: {e}")

    return list(search_results)

# =========================================================
# SCROLL PROFILE
# =========================================================

def scroll_profile(page, target_count):
    print(f"Scrolling account profile to locate up to {target_count} posts...")
    previous_count = 0
    stagnant = 0
    for i in range(200):
        page.mouse.wheel(0, 3500)
        random_sleep(1.5, 3.0)
        
        try:
            current_count = page.locator('a[href*="/p/"], a[href*="/reel/"]').count()
        except:
            current_count = 0
            
        print(f"  [scroll] Loaded {current_count} posts...")
        
        if current_count >= target_count:
            print(f"Reached target of {target_count} posts. Stopping scroll.")
            break
            
        if current_count == previous_count:
            stagnant += 1
        else:
            stagnant = 0
            
        if stagnant >= 4:
            print("No new posts loading (reached end). Stopping scroll.")
            break
            
        previous_count = current_count

# =========================================================
# EXTRACT POST LINKS
# =========================================================

def extract_post_links(page):
    links = []
    anchors = page.query_selector_all('a[href*="/p/"], a[href*="/reel/"]')
    
    for a in anchors:
        try:
            href = a.get_attribute("href")
            if not href:
                continue
            href = href.split("?")[0]
            full_url = "https://www.instagram.com" + href
            if full_url not in links:
                links.append(full_url)
        except:
            pass
            
    return links

# =========================================================
# EXTRACT POST METADATA
# =========================================================

def extract_post_metadata(page, post_url, account):
    try:
        info = page.evaluate("""() => {
            function parseCount(txt) {
                if (!txt) return 0;
                txt = txt.toLowerCase().replace(/,/g, '').trim();
                if (txt.endsWith('k')) {
                    return Math.round(parseFloat(txt.replace('k', '')) * 1000);
                }
                if (txt.endsWith('m')) {
                    return Math.round(parseFloat(txt.replace('m', '')) * 1000000);
                }
                return parseInt(txt) || 0;
            }
            
            // Extract Likes
            let svgLike = document.querySelector('svg[aria-label="Like"][height="24"], svg[aria-label="Unlike"][height="24"]');
            let likesText = "";
            let likes = 0;
            if (svgLike) {
                let parentSpan = svgLike.closest('span.x1qfufaz') || svgLike.closest('span');
                if (parentSpan) {
                    let countSpan = parentSpan.nextElementSibling;
                    if (countSpan) {
                        likesText = countSpan.innerText.trim();
                        likes = parseCount(likesText);
                    }
                }
            }
            
            // Extract Caption
            let captionText = "";
            let firstSpan = document.querySelector('span._ap3a');
            if (firstSpan) {
                let child0 = firstSpan.parentElement;
                while (child0 && !child0.querySelector('time') && child0.tagName !== 'BODY') {
                    child0 = child0.parentElement;
                }
                if (child0 && child0.tagName !== 'BODY') {
                    let child1 = child0.nextElementSibling;
                    if (child1) {
                        captionText = child1.innerText.trim();
                    }
                }
            }
            
            return { likes, caption: captionText };
        }""")

        caption = info.get("caption", "")
        hashtags = re.findall(r"#(\w+)", caption)
        mentions = re.findall(r"@(\w+)", caption)
        lang = "ta" if is_tamil(caption) else "en"

        return {
            "post_id": extract_post_id(post_url),
            "post_url": post_url,
            "account": account,
            "caption": caption,
            "hashtags": hashtags,
            "mentions": mentions,
            "likes": info.get("likes", 0),
            "comments_count": 0,
            "query_source": current_query,
            "scraped_at": datetime.now().isoformat(),
            "language": lang
        }

    except Exception as e:
        print(f"Error extracting post metadata: {e}")
        return None

# =========================================================
# TRANSLATE COMMENTS
# =========================================================

def translate_all_visible_comments(page):
    try:
        count = page.evaluate("""() => {
            let clickedCount = 0;
            let spans = Array.from(document.querySelectorAll('span, button, div[role="button"]'));
            for (let span of spans) {
                let txt = span.innerText;
                if (txt && (txt.toLowerCase() === 'see translation' || txt.includes('See translation') || txt.includes('See Translation'))) {
                    span.click();
                    clickedCount++;
                }
            }
            return clickedCount;
        }""")
        if count > 0:
            print(f"[translation] Clicked {count} 'See translation' buttons.")
            random_sleep(1.0, 2.0)
    except Exception as e:
        pass

# =========================================================
# EXPAND REPLIES
# =========================================================

def expand_replies(page):
    try:
        page.evaluate(r"""() => {
            let btns = Array.from(document.querySelectorAll('span, button, div[role="button"]'));
            for (let btn of btns) {
                let txt = btn.innerText;
                if (txt && (/view \d+ repl/i.test(txt) || txt.includes('View replies') || txt.includes('View reply') || txt.includes('view replies') || txt.includes('View all'))) {
                    btn.click();
                }
            }
        }""")
        random_sleep(1.0, 2.0)
    except Exception as e:
        pass

# =========================================================
# DOM COMMENT EXTRACTOR
# =========================================================

def extract_comments_from_dom(page, post_url, account):
    global comments_data
    try:
        extracted = page.evaluate(r"""() => {
            function parseCount(txt) {
                if (!txt) return 0;
                txt = txt.toLowerCase().replace(/,/g, '').trim();
                if (txt.endsWith('k')) {
                    return Math.round(parseFloat(txt.replace('k', '')) * 1000);
                }
                if (txt.endsWith('m')) {
                    return Math.round(parseFloat(txt.replace('m', '')) * 1000000);
                }
                return parseInt(txt) || 0;
            }
            
            let results = [];
            let usernameSpans = document.querySelectorAll('span._ap3a');
            
            for (let span of usernameSpans) {
                try {
                    let username = span.innerText.trim();
                    if (!username) continue;
                    
                    let child0 = span.parentElement;
                    while (child0 && !child0.querySelector('time') && child0.tagName !== 'BODY') {
                        child0 = child0.parentElement;
                    }
                    
                    if (!child0 || child0.tagName === 'BODY') continue;
                    
                    let child1 = child0.nextElementSibling;
                    if (!child1) continue;
                    
                    let commentText = child1.innerText.trim();
                    
                    let timeTag = child0.querySelector('time');
                    let timeText = timeTag ? timeTag.innerText.trim() : "";
                    let datetime = timeTag ? timeTag.getAttribute('datetime') : "";
                    
                    // Detect if comment is a nested reply
                    let is_reply = false;
                    let parent = child0.parentElement;
                    for (let i = 0; i < 6; i++) {
                        if (!parent) break;
                        if (parent.tagName === 'UL' && (parent.className.includes('reply') || parent.className.includes('Thread'))) {
                            is_reply = true;
                            break;
                        }
                        parent = parent.parentElement;
                    }
                    
                    let likes = 0;
                    let threadContainer = child0.parentElement;
                    for (let i = 0; i < 5; i++) {
                        if (!threadContainer) break;
                        let text = threadContainer.innerText;
                        let match = text.match(/(\d+)\s+likes?/);
                        if (match) {
                            likes = parseInt(match[1]);
                            break;
                        }
                        threadContainer = threadContainer.parentElement;
                    }
                    
                    results.push({
                        username,
                        time: timeText,
                        datetime,
                        text: commentText,
                        likes,
                        is_reply
                    });
                } catch (e) {
                    // ignore
                }
            }
            return results;
        }""")

        is_first = True
        for c in extracted:
            # Skip the first element if it represents the caption
            if is_first and c["username"] == account:
                is_first = False
                continue
            is_first = False

            # Stable unique key for comment
            comment_id = hashlib.md5((c["username"] + c["text"] + post_url).encode()).hexdigest()

            if comment_id in comments_data:
                continue

            lang = "ta" if is_tamil(c["text"]) else "en"

            comment_obj = {
                "comment_id": comment_id,
                "post_url": post_url,
                "username": c["username"],
                "comment": c["text"],
                "comment_likes": c["likes"],
                "reply_count": 0,
                "is_reply": c["is_reply"],
                "parent_comment_id": None,
                "language": lang,
                "scraped_at": datetime.now().isoformat()
            }

            comments_data[comment_id] = comment_obj
            append_comment_to_files(comment_obj)
            print(f"[DOM COMMENT] {c['username']}: {c['text'][:80]} ({lang})")

    except Exception as e:
        print(f"Error extracting comments from DOM: {e}")

# =========================================================
# OPEN & PAGINATE COMMENTS FOR A POST
# =========================================================

def open_post(page, post_url, account):
    global current_post
    global posts_data

    if post_url in visited_posts:
        return

    visited_posts.add(post_url)
    current_post = post_url

    print("\n===================================")
    print("OPENING POST")
    print(post_url)
    print("===================================")

    try:
        page.goto(post_url)
        random_sleep(4, 7)

        post_data = extract_post_metadata(page, post_url, account)
        if not post_data:
            return

        if post_data["likes"] < MIN_POST_LIKES:
            print("Skipped low-like post")
            return

        posts_data[post_url] = post_data
        append_post_to_files(post_data)
        print(f"[POST SAVED] Likes: {post_data['likes']}")

        # -------------------------------------------------
        # COMMENT PAGINATION & EXPANSION LOOP
        # -------------------------------------------------
        stagnant = 0
        previous_count = len(comments_data)

        # Scrape dynamically up to 40 scroll iterations to pull max comments
        for scroll_idx in range(40):
            # Click translation button if Tamil -> English is desired
            translate_all_visible_comments(page)

            # Expand replies
            expand_replies(page)

            # Expand 'Load more comments' buttons (two separate selectors)
            for selector in ['text="Load more comments"', 'svg[aria-label="Load more comments"]']:
                try:
                    buttons = page.query_selector_all(selector)
                    for btn in buttons:
                        try:
                            btn.click()
                            random_sleep(1.0, 2.0)
                        except:
                            pass
                except:
                    pass

            # Scroll down the comments scroll container
            try:
                page.evaluate("""() => {
                    let scrollContainers = document.querySelectorAll('div[style*="overflow-y: auto"], div[style*="overflow: auto"]');
                    let scrolled = false;
                    for (let container of scrollContainers) {
                        if (container.scrollHeight > container.clientHeight) {
                            container.scrollTop = container.scrollHeight;
                            scrolled = true;
                        }
                    }
                    if (!scrolled) {
                        window.scrollTo(0, document.body.scrollHeight);
                    }
                }""")
            except:
                pass

            random_sleep(2, 4)

            # Run DOM fallback comment collection
            extract_comments_from_dom(page, post_url, account)

            # Check if comments count is changing
            current_count = len(comments_data)
            print(f"[comment scroller] Iteration {scroll_idx + 1}: Unique comments in session = {current_count}")

            if current_count == previous_count:
                stagnant += 1
            else:
                stagnant = 0

            previous_count = current_count

            # If no comments load for 5 straight iterations, stop
            if stagnant >= 5:
                print("[comment scroller] Stagnant for 5 scroll iterations. Moving to next post.")
                break

        # Save consolidated JSON file at the end of each post
        save_consolidated_json()

    except Exception as e:
        print(f"Error handling post {post_url}: {e}")

# =========================================================
# SCRAPE ACCOUNT
# =========================================================

def scrape_account(page, username):
    global visited_accounts
    if username in visited_accounts:
        return

    visited_accounts.add(username)

    print("\n###################################")
    print(f"SCRAPING ACCOUNT: {username}")
    print("###################################")

    profile_url = f"https://www.instagram.com/{username}/"

    try:
        page.goto(profile_url)
        random_sleep(5, 7)

        scroll_profile(page, MAX_POSTS_PER_ACCOUNT)
        post_links = extract_post_links(page)
        print(f"Collected post URLs: {len(post_links)}")

        # Scrape all posts of this account
        post_links = post_links[:MAX_POSTS_PER_ACCOUNT]

        for post_url in post_links:
            # Check target limits
            total_scraped = len(visited_posts) + len(comments_data)
            if total_scraped >= TARGET_DATA_COUNT:
                print(f"[target achieved] Total items: {total_scraped}. Stopping.")
                break

            open_post(page, post_url, username)
            random_sleep(2, 5)

    except Exception as e:
        print(f"Error scraping account {username}: {e}")

# =========================================================
# MAIN
# =========================================================

def main():
    global current_query

    # Graceful exit handler
    def handle_exit(sig, frame):
        print("\n\n[!] Interrupted — generating final dataset files...")
        save_consolidated_json()
        sys.exit(0)

    signal.signal(signal.SIGINT, handle_exit)

    # 1. Load historical scraped data
    load_existing_data()

    # 2. Check targets initially
    total_existing = len(visited_posts) + len(comments_data)
    print(f"[startup] Total existing data points: {total_existing} / {TARGET_DATA_COUNT}")
    if total_existing >= TARGET_DATA_COUNT:
        print("[startup] Already reached target count! Exiting.")
        save_consolidated_json()
        return

    # 3. Always start from the beginning (relying on post-level deduplication)
    query_start_idx, account_start_idx = 0, 0

    # 4. Initialize Playwright
    with sync_playwright() as p:
        print(f"Connecting to browser CDP session via URL: {CDP_URL}")
        browser = p.chromium.connect_over_cdp(CDP_URL)
        context = browser.contexts[0]
        page = context.pages[0]

        # Register network response hook
        page.on("response", build_response_handler())

        # Main query processing loop
        for q_idx in range(query_start_idx, len(SEARCH_QUERIES)):
            query = SEARCH_QUERIES[q_idx]
            current_query = query
            
            # Save query index checkpoint
            save_checkpoint(q_idx, 0)

            accounts = search_keyword(page, query)
            print(f"\nAccounts found for '{query}': {len(accounts)}")

            accounts_to_scrape = accounts[account_start_idx:MAX_ACCOUNTS_PER_QUERY]
            account_start_idx = 0  # Reset index for next queries

            for a_idx, username in enumerate(accounts_to_scrape):
                # Save exact account index checkpoint
                save_checkpoint(q_idx, a_idx)

                # Check dynamic target threshold
                total_collected = len(visited_posts) + len(comments_data)
                if total_collected >= TARGET_DATA_COUNT:
                    print(f"\n[target achieved] Total items reached {total_collected}! Stopping run.")
                    save_consolidated_json()
                    return

                # Occasional long sleep rate limit defense
                if random.random() < 0.15:
                    cooldown = random.uniform(40, 90)
                    print(f"\n[cooldown] Pausing scraper for {cooldown:.1f}s to protect session...")
                    time.sleep(cooldown)

                scrape_account(page, username)

        # 5. Final consolidation save
        save_consolidated_json()
        print("\nSCRAPING RUN COMPLETED SUCCESSFULLY.")

if __name__ == "__main__":
    main()