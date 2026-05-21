import psycopg2
import requests
import random
import re
import sys
import time
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from src.config import DB_CONFIG

# ============================================================
# CẤU HÌNH 
# ============================================================

BASE_URL    = "https://monngonmoingay.com"
TOTAL_PAGES = 203
MAX_EMPTY   = 3
MAX_NET_ERR = 5

# ============================================================
# DATABASE
# ============================================================

def connect_database():
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        conn.autocommit = False
        return conn
    except Exception as e:
        print(f"[ERROR] Kết nối database thất bại: {e}")
        sys.exit(1)


def ensure_index(cursor, conn):
    """Đảm bảo index tồn tại để check duplicate nhanh (dùng khi vẫn query từng cái)."""
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_rawdata_link
        ON rawdata_test(link_mon_an)
    """)
    conn.commit()


def get_existing_links(cursor):
    """Load toàn bộ link đã có vào set — tránh N query riêng lẻ."""
    cursor.execute("SELECT link_mon_an FROM rawdata_test WHERE link_mon_an IS NOT NULL")
    return {row[0] for row in cursor.fetchall()}


# ============================================================
# CRAWL
# ============================================================

def build_session():
    session = requests.Session()
    session.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    })
    # Không dùng retry của requests (đã tự xử lý), chỉ mount để có connection pooling
    adapter = HTTPAdapter(pool_connections=4, pool_maxsize=8)
    session.mount("https://", adapter)
    session.mount("http://",  adapter)
    return session


def safe_get(url, session, retries=3, timeout=10):
    for attempt in range(retries):
        try:
            r = session.get(url, timeout=timeout)
            if r.status_code == 200:
                return r.text
            print(f"[WARN] HTTP {r.status_code} — {url}")
        except requests.exceptions.Timeout:
            print(f"[WARN] Timeout lần {attempt + 1} — {url}")
        except requests.exceptions.ConnectionError:
            print(f"[WARN] Lỗi kết nối lần {attempt + 1} — {url}")
        except Exception as e:
            print(f"[WARN] Lỗi không xác định lần {attempt + 1} — {url}: {e}")

        if attempt < retries - 1:
            time.sleep(2 ** attempt)   # 1s, 2s, ...

    return None


# ============================================================
# PARSE
# ============================================================

def parse_list_page(html):
    soup    = BeautifulSoup(html, "html.parser")
    results = []

    for item in soup.select("div.flex-recipe"):
        a_tag = item.find("a", title=True)
        if not a_tag:
            continue

        href = a_tag["href"]
        link = BASE_URL + href if href.startswith("/") else href

        img_tag = item.find("img")
        img_url = img_tag.get("src") if img_tag else None
        if img_url and img_url.startswith("/"):
            img_url = BASE_URL + img_url

        tags = item.select("div.tags div.tag")

        khau_phan = tags[0].get_text(strip=True) if len(tags) >= 1 else None

        if not khau_phan or khau_phan.strip() == "0 Người":
            khau_phan = "2 Người"
 
        results.append({
            "link":      link,
            "ten":       a_tag["title"].strip(),
            "anh":       img_url,
            "khau_phan": khau_phan,
            "do_kho":    tags[1].get_text(strip=True) if len(tags) >= 2 else None,
            "thoi_gian": tags[2].get_text(strip=True) if len(tags) >= 3 else None,
        })

    return results


def parse_detail_page(html, ten=""):
    soup = BeautifulSoup(html, "html.parser")

    ul       = soup.select_one("div.flex.flex-col.gap-2.items-center > ul")
    danh_muc = ", ".join(li.get_text(strip=True) for li in ul.select("li")) if ul else None

    calories = None
    for table in soup.find_all("table"):
        for td in table.find_all("td"):
            m = re.search(r"\d+\s*kcal", td.get_text(), re.IGNORECASE)
            if m:
                calories = m.group(0)
                break
        if calories:
            break

    nl_div      = soup.select_one("div.block-nguyenlieu.tab-content#tab-muong ul")
    nguyen_lieu = ", ".join(li.get_text(strip=True) for li in nl_div.select("li")) if nl_div else None

    sc_div = soup.select_one("#section-soche")
    so_che = "\n".join(t.get_text(strip=True) for t in sc_div.select("p,li,span")) if sc_div else None

    th_div = soup.find("div", id="section-thuchien")
    if th_div:
        parts = th_div.select("p, li")
        cach_thuc_hien = "\n".join(
            t.get_text(strip=True) for t in parts if t.get_text(strip=True)
        ) or None
    else:
        cach_thuc_hien = None
    
    cd_div = soup.find("div", id="section-howtouse")

    if cd_div:
        parts = cd_div.select("p, li")
        cach_dung = "\n".join(
            t.get_text(strip=True) for t in parts if t.get_text(strip=True)
        ) or None
    else:
        cach_dung = None
    
    # Cảnh báo khi field quan trọng bị None
    missing = [f for f, v in {
        "nguyen_lieu":    nguyen_lieu,
        "cach_thuc_hien": cach_thuc_hien,
    }.items() if not v]
    if missing:
        label = ten or "?"
        print(f"[WARN] '{label}' thiếu field: {', '.join(missing)} — site có thể đổi layout")

    return {
        "danh_muc":       danh_muc,
        "calories":       calories,
        "nguyen_lieu":    nguyen_lieu,
        "so_che":         so_che,
        "cach_thuc_hien": cach_thuc_hien,
        "cach_dung":      cach_dung,
    }


# ============================================================
# DATABASE — INSERT
# ============================================================

SQL_INSERT = """
    INSERT INTO rawdata_test (
        ten_mon_an, calories, cach_dung, cach_thuc_hien,
        danh_muc_mon_an, hinh_anh, khau_phan, link_mon_an,
        nguyen_lieu, so_che, thoi_gian_thuc_hien, do_kho,
        tinh_trang_xu_ly
    ) VALUES (
        %(ten)s, %(calories)s, %(cach_dung)s, %(cach_thuc_hien)s,
        %(danh_muc)s, %(anh)s, %(khau_phan)s, %(link)s,
        %(nguyen_lieu)s, %(so_che)s, %(thoi_gian)s, %(do_kho)s,
        0
    )
"""

def save_to_db(basic, detail, cursor, conn):
    cursor.execute(SQL_INSERT, {
        "ten":            basic["ten"],
        "calories":       detail["calories"],
        "cach_dung":      detail["cach_dung"],
        "cach_thuc_hien": detail["cach_thuc_hien"],
        "danh_muc":       detail["danh_muc"],
        "anh":            basic["anh"],
        "khau_phan":      basic["khau_phan"],
        "link":           basic["link"],
        "nguyen_lieu":    detail["nguyen_lieu"],
        "so_che":         detail["so_che"],
        "thoi_gian":      basic["thoi_gian"],
        "do_kho":         basic["do_kho"],
    })
    conn.commit()


# ============================================================
# PIPELINE
# ============================================================

def crawl_list_pages(existing_links, session):
    """Stage 1: quét các trang danh sách, lọc món chưa có trong DB."""
    new_items     = []
    empty_streak  = 0   # trang liên tiếp không có bài mới
    net_err_streak = 0  # lỗi mạng liên tiếp

    for page in range(1, TOTAL_PAGES + 1):
        url  = f"{BASE_URL}/tim-kiem-mon-ngon/page/{page}/"
        html = safe_get(url, session)

        if html is None:
            net_err_streak += 1
            print(f"[ERROR] Không lấy được trang {page} ({net_err_streak}/{MAX_NET_ERR} lần liên tiếp)")
            if net_err_streak >= MAX_NET_ERR:
                print("[STOP] Quá nhiều lỗi mạng liên tiếp, dừng stage 1.")
                break
            time.sleep(3)
            continue

        net_err_streak = 0  # reset khi thành công

        data = parse_list_page(html)
        if not data:
            empty_streak += 1
            print(f"[WARN] Trang {page} không parse được item nào ({empty_streak}/{MAX_EMPTY})")
            if empty_streak >= MAX_EMPTY:
                print("[STOP] Trang liên tiếp trống, dừng stage 1.")
                break
            time.sleep(random.uniform(1.0, 2.0))
            continue

        added = 0
        for item in data:
            if item["link"] not in existing_links:
                new_items.append(item)
                existing_links.add(item["link"])  # tránh trùng trong cùng phiên crawl
                added += 1

        if added > 0:
            empty_streak = 0
            print(f"[PAGE {page:>3}] +{added} món mới (tổng queue: {len(new_items)})")
        else:
            empty_streak += 1
            print(f"[PAGE {page:>3}] Không có bài mới ({empty_streak}/{MAX_EMPTY})")
            if empty_streak >= MAX_EMPTY:
                print("[STOP] Trang liên tiếp không có bài mới, dừng stage 1.")
                break

        time.sleep(random.uniform(1.0, 2.0))

    return new_items


def crawl_details(new_items, cursor, conn, session):
    """Stage 2: crawl chi tiết từng món và lưu vào DB."""
    success, failed = 0, 0
    total = len(new_items)

    for idx, basic in enumerate(new_items, 1):
        print(f"[{idx:>4}/{total}] {basic['ten']}")

        html = safe_get(basic["link"], session)
        if html is None:
            print(f"  [SKIP] Không lấy được trang chi tiết")
            failed += 1
            continue

        try:
            detail = parse_detail_page(html, ten=basic["ten"])
            save_to_db(basic, detail, cursor, conn)
            success += 1
        except Exception as e:
            print(f"  [ERROR] Lưu DB thất bại: {e}")
            conn.rollback()
            failed += 1

        time.sleep(random.uniform(1.2, 2.0))

    return success, failed


# ============================================================
# MAIN
# ============================================================

def run():
    conn    = connect_database()
    cursor  = conn.cursor()
    session = build_session()

    try:
        # Đảm bảo index tồn tại
        ensure_index(cursor, conn)

        # Load link đã có vào set một lần duy nhất
        existing_links = get_existing_links(cursor)
        print(f"[INFO] Đã có {len(existing_links)} món trong DB")

        # Stage 1: quét danh sách
        new_items = crawl_list_pages(existing_links, session)

        if not new_items:
            print("[INFO] Không có món mới. Kết thúc.")
            return

        print(f"\n[INFO] Tìm được {len(new_items)} món mới, bắt đầu crawl chi tiết...\n")

        # Stage 2: crawl chi tiết
        success, failed = crawl_details(new_items, cursor, conn, session)
        print(f"\n[DONE] Thành công: {success} | Thất bại: {failed} | Tổng: {len(new_items)}")

    except KeyboardInterrupt:
        print("\n[STOP] Dừng bởi người dùng")

    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    ()