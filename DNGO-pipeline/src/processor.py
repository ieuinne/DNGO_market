# ============================================================
# IMPORT VÀ CẤU HÌNH (ĐÃ BỎ PASSWORD)
# ============================================================

import psycopg2
import psycopg2.extras
import pandas as pd
import requests
import random
import re
import string
import unicodedata
import sys
from PIL import Image
from io import BytesIO
from sqlalchemy import create_engine

# Import từ config.py (không còn password trong code)
from src.config import DB_CONFIG, SSH_CONFIG, IMAGE_REMOTE_DIR, IMAGE_BASE_URL


# ============================================================
# DATABASE - Tạo DB_URL động từ .env
# ============================================================

def get_engine():
    """Tạo SQLAlchemy engine từ DB_CONFIG (password được load từ .env)"""
    DB_URL = (
        f"postgresql+psycopg2://{DB_CONFIG['user']}:{DB_CONFIG['password']}"
        f"@{DB_CONFIG['host']}:{DB_CONFIG['port']}/{DB_CONFIG['dbname']}"
    )
    return create_engine(DB_URL)


def connect_database():
    try:
        conn = psycopg2.connect(**DB_CONFIG)
        conn.autocommit = False
        return conn
    except Exception as e:
        print(f"[ERROR] Kết nối database thất bại: {e}")
        sys.exit(1)

def bulk_insert(conn, table, columns, rows, conflict=None):
    if not rows:
        return True
    cursor      = conn.cursor()
    placeholder = ",".join(["%s"] * len(columns))
    col_str     = ",".join(columns)
    sql         = f"INSERT INTO {table} ({col_str}) VALUES ({placeholder})"
    if conflict:
        sql += f" {conflict}"
    try:
        psycopg2.extras.execute_batch(cursor, sql, rows, page_size=200)
        conn.commit()
        return True
    except Exception as e:
        print(f"[ERROR] Insert {table}: {e}")
        conn.rollback()
        return False
    finally:
        cursor.close()


# ============================================================
# TIỆN ÍCH
# ============================================================

def random_dish_id():
    return "M" + "".join(random.choices(string.digits, k=4))


def extract_number(v):
    if pd.isna(v):
        return 0
    m = re.search(r"\d+", str(v))
    return int(m.group()) if m else 0


def unique_dish_id(existing_ids):
    while True:
        mid = random_dish_id()
        if mid not in existing_ids:
            existing_ids.add(mid)
            return mid


# ============================================================
# ĐỌC RAWDATA
# ============================================================

def read_rawdata(engine):
    df = pd.read_sql(
        "SELECT * FROM rawdata_test WHERE tinh_trang_xu_ly = 0;",
        engine
    )
    if df.empty:
        print("[INFO] Không có dữ liệu mới cần xử lý.")
        return None
    return df


# ============================================================
# XỬ LÝ ẢNH — FIX 1: Dùng 1 SSH connection cho toàn bộ ảnh
# ============================================================
# ============================================================
# XỬ LÝ ẢNH — PHIÊN BẢN CẢI TIẾN
# ============================================================

def open_sftp():
    """Phiên bản tối ưu cho password + root"""
    try:
        import paramiko
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        print(f"[INFO] Đang kết nối SSH với user '{SSH_CONFIG['username']}' ...")
        
        ssh.connect(
            hostname=SSH_CONFIG["hostname"],
            port=SSH_CONFIG["port"],
            username=SSH_CONFIG["username"],
            password=SSH_CONFIG["password"],
            timeout=30,
            auth_timeout=25,
            banner_timeout=25,
            allow_agent=False,
            look_for_keys=False,                    # Quan trọng nhất
            disabled_algorithms={'pubkeys': ['rsa-sha2-512', 'rsa-sha2-256']}
        )
        
        sftp = ssh.open_sftp()
        print("[SUCCESS] ✅ Kết nối SSH/SFTP THÀNH CÔNG với user", SSH_CONFIG['username'])
        
        # Tạo thư mục
        try:
            sftp.stat(IMAGE_REMOTE_DIR)
        except FileNotFoundError:
            sftp.mkdir(IMAGE_REMOTE_DIR)
            print(f"[INFO] Đã tạo thư mục: {IMAGE_REMOTE_DIR}")
        
        return ssh, sftp
        
    except Exception as e:
        print(f"[ERROR] ❌ Kết nối thất bại: {type(e).__name__} - {e}")
        return None, None
    
def process_images(df, dish_id_col="dish_id"):
    """Upload ảnh lên server dùng 1 SSH connection duy nhất"""
    ssh, sftp = open_sftp()
    if sftp is None:
        print("[WARN] Bỏ qua upload ảnh. Sẽ giữ link ảnh gốc.")
        return df

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }

    total = len(df[df["hinh_anh"].apply(lambda u: isinstance(u, str) and u.startswith("http") and IMAGE_BASE_URL not in u)])
    success = 0
    current = 0

    try:
        for idx, row in df.iterrows():
            url = row["hinh_anh"]
            if not isinstance(url, str) or not url.startswith("http") or IMAGE_BASE_URL in url:
                continue

            dish_id = row[dish_id_col]
            current += 1
            print(f"  [IMG {current}/{total}] {dish_id} → ", end="")

            try:
                resp = requests.get(url, timeout=15, headers=headers)
                if resp.status_code != 200:
                    print(f"✗ HTTP {resp.status_code}")
                    continue

                # Xử lý ảnh tốt hơn
                img = Image.open(BytesIO(resp.content)).convert("RGB")
                
                # Resize nếu ảnh quá lớn
                if img.width > 1200 or img.height > 1200:
                    img.thumbnail((1200, 1200), Image.Resampling.LANCZOS)

                buf = BytesIO()
                img.save(buf, "WEBP", quality=82, optimize=True)

                remote_path = f"{IMAGE_REMOTE_DIR}/{dish_id}.webp"
                
                with sftp.open(remote_path, "wb") as f:
                    f.write(buf.getvalue())

                df.loc[idx, "hinh_anh"] = f"{IMAGE_BASE_URL}/{dish_id}.webp"
                print("✓ Thành công")
                success += 1

            except Exception as e:
                print(f"✗ Lỗi: {e}")

    finally:
        try:
            sftp.close()
            ssh.close()
        except:
            pass

    print(f"[IMG] Hoàn thành: {success}/{current} ảnh được upload thành công")
    return df

# ============================================================
# TẠO BẢNG DISHES
# ============================================================

def create_dishes(df, engine):
    existing     = pd.read_sql("SELECT dish_id FROM dishes;", engine)
    existing_ids = set(existing["dish_id"].tolist())

    df = df.copy()
    df["dish_id"] = [unique_dish_id(existing_ids) for _ in range(len(df))]

    df = process_images(df, dish_id_col="dish_id")

    df_dishes = pd.DataFrame({
        "dish_id":      df["dish_id"],
        "dish_name":    df["ten_mon_an"].fillna(""),
        "cooking_time": df["thoi_gian_thuc_hien"].apply(extract_number),
        "level":        df["do_kho"].fillna(""),
        "servings":     df["khau_phan"].apply(extract_number),
        "calories":     df["calories"].apply(extract_number).astype(float),
        "dish_image":   df["hinh_anh"].fillna(""),
        "steps":        df["cach_thuc_hien"].fillna(""),
        "serve":        df["cach_dung"].fillna(""),
        "prep":         df["so_che"].fillna(""),
    })

    return df_dishes, df


# ============================================================
# PHÂN LOẠI MÓN ĂN
# ============================================================

def process_dish_classification(df, engine):
    df_groups = pd.read_sql(
        "SELECT group_id, group_name FROM dish_group;", engine
    )
    df_groups["name_norm"] = df_groups["group_name"].str.lower().str.strip()

    rows = []
    for _, row in df.iterrows():
        if pd.isna(row["danh_muc_mon_an"]):
            continue
        for dm in str(row["danh_muc_mon_an"]).split(","):
            dm    = dm.strip().lower()
            match = df_groups[df_groups["name_norm"] == dm]
            if not match.empty:
                rows.append((row["dish_id"], match.iloc[0]["group_id"]))

    return pd.DataFrame(rows, columns=["dish_id", "group_id"]).drop_duplicates()


# ============================================================
# XỬ LÝ NGUYÊN LIỆU
# ============================================================

def clean_ingredient_text(text):
    if not isinstance(text, str):
        return ""
    text = re.sub(r"\b\d+([.,/]?\d+)?\s*[a-zA-ZÀ-ỹ]*\b", "", text)
    text = text.replace(":", "").replace(";", "")
    text = re.sub(r"[^a-zA-ZÀ-ỹ\s.,]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def extract_ingredient_groups(df):
    all_items = []
    for line in df["nguyen_lieu"]:
        if pd.notna(line):
            parts = re.split(r"\*\*|\n|,", str(line))
            all_items.extend(x.strip() for x in parts if x.strip())

    cleaned    = [clean_ingredient_text(x) for x in all_items if clean_ingredient_text(x)]
    gia_vi     = [x for x in cleaned if re.search(r"gia vị",           x, re.IGNORECASE)]
    rau_gia_vi = [x for x in cleaned if re.search(r"rau nêm",          x, re.IGNORECASE)]
    dung_cu    = [x for x in cleaned if re.search(r"đồ dùng|dụng cụ", x, re.IGNORECASE)]
    chinh      = [x for x in cleaned if not re.search(
        r"gia vị|rau nêm|ăn kèm|đồ dùng|dụng cụ", x, re.IGNORECASE)]

    return chinh, gia_vi, rau_gia_vi, dung_cu


def _clean_and_split(items, strip_pattern=None, remove_pattern=None):
    result, seen = [], set()
    
    for item in items:
        if not isinstance(item, str) or not item.strip():
            continue
            
        item = unicodedata.normalize("NFC", item).strip()
        
        if remove_pattern:
            item = re.sub(remove_pattern, "", item, flags=re.IGNORECASE)
        
        if strip_pattern:
            item = re.sub(strip_pattern, "", item, flags=re.IGNORECASE)
        
        # Loại bỏ số lượng ở đầu
        item = re.sub(r"^\s*\d+[.,]?\d*\s*[a-zA-ZÀ-ỹ]*\s*", "", item)
        item = re.sub(r"^[.,\s]+|[.,\s]+$", "", item)
        item = re.sub(r"\s+", " ", item).strip()
        
        if len(item) < 2:
            continue
            
        item_norm = item.lower()
        
        if item_norm not in seen:
            seen.add(item_norm)
            result.append(item)   # Giữ nguyên dạng gốc sau clean (không capitalize ở đây)
    
    return result

def classify_ingredient(name):
    t = name.lower()
    def has(w): return bool(re.search(rf"\b{re.escape(w)}\b", t))

    if has("gà"):    return "Thịt", "Thịt gà"
    if has("bò"):    return "Thịt", "Thịt bò"
    if has("heo") or has("lợn"): return "Thịt", "Thịt heo"
    if has("vịt"):   return "Thịt", "Thịt vịt"
    for x in ["ốc", "ếch", "cá", "tôm", "mực", "bạch tuộc"]:
        if has(x): return "Hải sản", x.capitalize()
    if has("cà rốt") or has("củ"):   return "Rau củ quả", "Củ"
    if has("quả") or has("cà chua"): return "Rau củ quả", "Quả"
    if has("nấm") or has("rau"):     return "Rau củ quả", "Rau"
    if has("gạo"):     return "Tinh bột", "Gạo"
    if has("bánh mì"): return "Tinh bột", "Bánh mì"
    if any(has(x) for x in ["bún", "miến", "phở", "hủ tiếu"]):
        return "Tinh bột", "Phở/Bún/Hủ tiếu/Miến"
    return "Khác", "Khác"


def build_ingredient_df(chinh, gia_vi, rau_gia_vi, dung_cu):
    REMOVE_CHINH = (
        r"nước màu|đập dập|bào|luộc|non|già|xắt lát|xắt sợi|xắt nhỏ|xắt mỏng|băm|"
        r"cắt khúc|cắt lát|cắt nhỏ|bào sợi|giã|giã bể|xé nhỏ|nướng|chiên|rán|"
        r"luộc chín|thái|bóc vỏ|rửa sạch|ajinomoto|aji|xốt|ướp|nấu|hấp|đun|"
        r"trộn|rang|ngâm|thái nhỏ|gọt vỏ|rửa|bỏ hạt|cắt|giã nhỏ|mỗi loại|Lá húng lủi|"
        r"băm nhỏ|mỗi thứ|cắt miếng|mỏng|ăn kèm|đông |lolo|romaine|bằng đầu đũa|"
        r"cắt miếng vừa ăn|ngâm trong nước|vớt để ráo|để ráo|Cắt lát|không hạt|vừa ăn| "
        r"Caesar|miếng|dài|trong nước|miếng vừa ăn|que dài|tươi|đầu để riêng|búp|"
        r"thủy tinh|vỏ chanh mài|Bắc nguyên củ|món xào|món canh|salad|dài|đôi sẵn|Lòng trắng|lát|"
        r"lấy chỉ|vớt ra|rỉa|để nguyên|đặc|hiểm|vạt đầu nhọn|xiên vào que tre|Đà lạt|đỏ|vàng|giữ vỏ|"
        r"miếng vừa ăn|lá to|to|để nguội và vắt ráo nước. Sau đó|pha hỗn hợp|Mayo|chà|ăn liền|lên men|"
        r"fillet|fillet bỏ da|bỏ da|đánh vẩy|không lấy lá|dầy|romain|hạt đã|trong nước|trắng|sả cây|vớt ra|"
    )
    REMOVE_RAU = (
        r"đập dập|chiên giòn|thái chỉ|băm|phi|cắt nhỏ|cắt khúc|rang|cắt sợi|"
        r"thái nhỏ|cắt lát|tươi|băm nhỏ|cắt que|các loại|để trang trí|gia vị|"
        r"cắt khoanh|ngắt lá|dày lá"
    )
    REMOVE_DC = r"đỏ|shop bán đồ làm bánh|tre hoặc inox|rộng|cao|tre|để cuốn|cần máy đánh trứng"

    items_chinh = _clean_and_split(chinh, remove_pattern=REMOVE_CHINH)
    items_gv    = _clean_and_split(gia_vi, strip_pattern=r"\bgia vị\b")
    items_gv    = [
        re.sub(
            r"mua tokyo shop|cao cấp.*?ajinomoto.*?up|nêm sẵn|ajinomoto|\bhoặc\b.*",
            "", x, flags=re.IGNORECASE
        ).strip()
        for x in items_gv
    ]
    items_gv  = [x for x in items_gv if x]
    items_rgv = _clean_and_split(rau_gia_vi, strip_pattern=r"\brau nêm\b",  remove_pattern=REMOVE_RAU)
    items_dc  = _clean_and_split(dung_cu,    strip_pattern=r"\bdụng cụ\b",  remove_pattern=REMOVE_DC)


    rows = []
    for name in items_chinh:
        loai, nhom = classify_ingredient(name)
        rows.append({"ingredient_name": name, "group_type": loai, "group_name": nhom})
    for name in items_rgv:
        rows.append({"ingredient_name": name, "group_type": "Rau gia vị", "group_name": "Rau gia vị"})
    for name in [x.capitalize() for x in dict.fromkeys(y.lower() for y in items_gv)]:
        rows.append({"ingredient_name": name, "group_type": "Gia vị", "group_name": "Gia vị"})
    for name in items_dc:
        rows.append({"ingredient_name": name, "group_type": "Dụng cụ", "group_name": "Dụng cụ"})

    # Thêm vào cuối build_ingredient_df, trước return:
    df_result = pd.DataFrame(rows)
    df_result["ingredient_name"] = df_result["ingredient_name"].str.strip().str.lower().str.capitalize()
    return df_result



def generate_unique_ingredient_id(existing_ing_ids):
    while True:
        iid = "NL" + str(random.randint(10000, 99999))
        if iid not in existing_ing_ids:
            existing_ing_ids.add(iid)
            return iid


def process_all_ingredients(df, engine):
    """Xử lý nguyên liệu - Phiên bản đã sửa lỗi hoàn chỉnh"""
    chinh, gia_vi, rau_gia_vi, dung_cu = extract_ingredient_groups(df)
    df_all = build_ingredient_df(chinh, gia_vi, rau_gia_vi, dung_cu)

    if df_all.empty:
        print("[ING] Không có nguyên liệu nào được parse.")
        return pd.DataFrame(), pd.DataFrame(), pd.DataFrame()

    # Đọc dữ liệu hiện có từ DB
    df_cat = pd.read_sql("SELECT category_id, category_name, ingredient_type FROM category;", engine)
    df_ing = pd.read_sql("SELECT ingredient_id, ingredient_name, category_id FROM ingredients;", engine)

    df_cat["name_norm"] = df_cat["category_name"].str.lower().str.strip()
    df_ing["name_norm"] = df_ing["ingredient_name"].str.lower().str.strip()

    # Tạo mapping
    cat_map = {row["name_norm"]: row["category_id"] for _, row in df_cat.iterrows()}
    ing_map = {row["name_norm"]: row["ingredient_id"] for _, row in df_ing.iterrows()}

    # Tìm category_id lớn nhất hiện tại
    next_cat_num = 1
    if not df_cat.empty:
        nums = [int(re.search(r"\d+", cid).group()) for cid in df_cat["category_id"] if re.search(r"\d+", str(cid))]
        next_cat_num = max(nums) + 1 if nums else 1

    new_categories = []
    new_ingredients = []
    final_rows = []

    for _, row in df_all.iterrows():
        group_norm = row["group_name"].lower().strip()
        ing_norm = row["ingredient_name"].lower().strip()

        # === XỬ LÝ CATEGORY ===
        if group_norm not in cat_map:
            cat_id = f"N{next_cat_num:02d}"
            new_categories.append({
                "category_id": cat_id,
                "category_name": row["group_name"],
                "ingredient_type": row["group_type"]
            })
            cat_map[group_norm] = cat_id
            next_cat_num += 1
        else:
            cat_id = cat_map[group_norm]

        # === XỬ LÝ INGREDIENT ===
        if ing_norm not in ing_map:
            ing_id = generate_unique_ingredient_id(set(df_ing["ingredient_id"].tolist() + 
                                                       [r["ingredient_id"] for r in new_ingredients]))
            new_ingredients.append({
                "ingredient_id": ing_id,
                "ingredient_name": row["ingredient_name"],
                "category_id": cat_id
            })
            ing_map[ing_norm] = ing_id
        else:
            ing_id = ing_map[ing_norm]

        final_rows.append({
            "ingredient_id": ing_id,
            "ingredient_name": row["ingredient_name"],
            "category_id": cat_id
        })

    df_new_cat = pd.DataFrame(new_categories)
    df_new_ing = pd.DataFrame(new_ingredients)
    df_all_final = pd.DataFrame(final_rows)

    print(f"  [ING] Tổng nguyên liệu parse được     : {len(df_all)}")
    print(f"  [ING] Nguyên liệu unique               : {df_all['ingredient_name'].nunique()}")
    print(f"  [ING] Categories mới cần insert       : {len(df_new_cat)}")
    print(f"  [ING] Ingredients mới cần insert      : {len(df_new_ing)}")

    return df_new_cat, df_new_ing, df_all_final

# ============================================================
# TẠO BẢNG RECIPES — FIX 2: Dùng word boundary tránh match nhầm
# ============================================================

def build_recipes(df, df_all_ingredients):
    if df_all_ingredients is None or df_all_ingredients.empty:
        return pd.DataFrame(columns=["dish_id", "ingredient_id", "ingredient_name", "quantity", "quantity_cook"])

    df_ing = df_all_ingredients.copy()
    df_ing["name_lower"] = df_ing["ingredient_name"].str.lower()

    rows = []
    for _, row in df.iterrows():
        dish_id = row["dish_id"]
        text    = str(row["nguyen_lieu"]).lower() if pd.notna(row["nguyen_lieu"]) else ""
        if not text:
            continue

        for _, ing in df_ing.iterrows():
            name_lower = ing["name_lower"]

            # FIX: dùng word boundary thay vì `in` — tránh "tôm" match "tôm hùm"
            if not re.search(rf"\b{re.escape(name_lower)}\b", text):
                continue

            qty = None
            m1  = re.search(rf"(\d+)\s*[a-zA-ZÀ-ỹ]*\s*{re.escape(name_lower)}", text)
            m2  = re.search(rf"{re.escape(name_lower)}\s*:\s*(\d+)", text)
            if m1:   qty = float(m1.group(1))
            elif m2: qty = float(m2.group(1))

            rows.append((dish_id, ing["ingredient_id"], ing["ingredient_name"], qty, None))

    return pd.DataFrame(rows, columns=["dish_id", "ingredient_id", "ingredient_name", "quantity", "quantity_cook"])


# ============================================================
# CẬP NHẬT RAWDATA — FIX 3: Dùng link_mon_an thay vì ten_mon_an
# ============================================================

def mark_processed(df, conn):
    cursor = conn.cursor()
    # Dùng link thay vì tên — unique hơn, tránh nhầm khi trùng tên món
    links = [(row["link_mon_an"],) for _, row in df.iterrows() if pd.notna(row.get("link_mon_an"))]
    if not links:
        print("[WARN] Không có link_mon_an để mark processed.")
        return
    try:
        psycopg2.extras.execute_batch(
            cursor,
            "UPDATE rawdata_test SET tinh_trang_xu_ly = 1 WHERE link_mon_an = %s",
            links,
            page_size=200,
        )
        conn.commit()
        print(f"  [DB] Đã đánh dấu {len(links)} món là đã xử lý.")
    except Exception as e:
        print(f"[ERROR] mark_processed: {e}")
        conn.rollback()
    finally:
        cursor.close()


# ============================================================
# PIPELINE CHÍNH
# ============================================================

def run():
    engine = get_engine()
    conn   = connect_database()

    df = read_rawdata(engine)
    if df is None:
        conn.close()
        engine.dispose()
        return

    print(f"[INFO] Đọc được {len(df)} món cần xử lý.")

    try:
        # 1. Dishes + ảnh
        print("[STEP 1] Tạo dishes và xử lý ảnh...")
        df_dishes, df = create_dishes(df, engine)

        # 2. Phân loại
        print("[STEP 2] Phân loại món ăn...")
        df_cls = process_dish_classification(df, engine)

        # 3. Nguyên liệu
        print("[STEP 3] Xử lý nguyên liệu...")
        df_new_cat, df_new_ing, df_all_ing = process_all_ingredients(df, engine)

        # 4. Công thức
        print("[STEP 4] Tạo recipes...")
        df_recipes = build_recipes(df, df_all_ing)

        # 5. Insert theo thứ tự phụ thuộc khoá ngoại
        print("[STEP 5] Insert vào database...")

        ok_cat = bulk_insert(
            conn, "category",
            ["category_id", "category_name", "ingredient_type"],
            df_new_cat[["category_id", "category_name", "ingredient_type"]].values.tolist()
            if not df_new_cat.empty else []
        )

        ok_ing = bulk_insert(
            conn, "ingredients",
            ["ingredient_id", "ingredient_name", "category_id"],
            df_new_ing[["ingredient_id", "ingredient_name", "category_id"]].values.tolist()
            if not df_new_ing.empty else [],
            conflict="ON CONFLICT DO NOTHING"
        )

        ok_dish = bulk_insert(
            conn, "dishes",
            ["dish_id", "dish_name", "cooking_time", "level",
             "servings", "calories", "dish_image", "steps", "serve", "prep"],
            df_dishes.values.tolist()
        )

        ok_cls = bulk_insert(
            conn, "dish_classification",
            ["dish_id", "group_id"],
            df_cls.values.tolist() if not df_cls.empty else []
        )

        if ok_ing or df_new_ing.empty:
            ok_rec = bulk_insert(
                conn, "recipes",
                ["dish_id", "ingredient_id", "ingredient_name", "quantity", "quantity_cook"],
                df_recipes.values.tolist() if not df_recipes.empty else [],
                conflict="ON CONFLICT DO NOTHING"
            )
        else:
            print("[WARN] Bỏ qua insert recipes do ingredients insert thất bại.")
            ok_rec = False

        # 6. Chỉ mark processed khi dishes insert thành công
        if ok_dish:
            mark_processed(df, conn)
        else:
            print("[WARN] Không đánh dấu processed vì dishes insert thất bại.")

        print(f"\n[DONE] Transform hoàn thành:")
        print(f"  - Dishes          : {len(df_dishes)}")
        print(f"  - Categories mới  : {len(df_new_cat)}")
        print(f"  - Ingredients mới : {len(df_new_ing)}")
        print(f"  - Recipes         : {len(df_recipes)}")
        print(f"  - Classifications : {len(df_cls)}")

    except Exception as e:
        print(f"[ERROR] {e}")
        import traceback
        traceback.print_exc()

    finally:
        conn.close()
        engine.dispose()


if __name__ == "__main__":
    run()