import hashlib
import sqlite3
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import streamlit as st


BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "uploads"
DB_PATH = BASE_DIR / "tooltrack.db"
LOW_STOCK_THRESHOLD = 2
STARTER_TOOLS = [
    ("Claw Hammer", "Hand Tools"),
    ("Screwdriver Set", "Hand Tools"),
    ("Pliers (Combination)", "Hand Tools"),
    ("Adjustable Wrench", "Hand Tools"),
    ("Hacksaw", "Hand Tools"),
    ("Utility Knife", "Hand Tools"),
    ("Allen Key Set", "Hand Tools"),
    ("Electric Drill", "Power Tools"),
    ("Angle Grinder", "Power Tools"),
    ("Jigsaw", "Power Tools"),
    ("Digital Multimeter", "Measuring Tools"),
    ("Vernier Caliper", "Measuring Tools"),
    ("Spirit Level", "Measuring Tools"),
    ("Workbench Vise", "Other"),
    ("Bench Grinder", "Power Tools"),
    ("Drill Press", "Machinery"),
    ("Hand Saw", "Hand Tools"),
    ("Ball Peen Hammer", "Hand Tools"),
    ("Rubber Mallet", "Hand Tools"),
    ("Chisel", "Hand Tools"),
    ("Riveter", "Hand Tools"),
    ("Double Offset Wrench", "Hand Tools"),
]
UPLOAD_DIR.mkdir(exist_ok=True)


def get_connection():
    return sqlite3.connect(DB_PATH, check_same_thread=False)


def initialize_database():
    with get_connection() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                username TEXT NOT NULL UNIQUE,
                password TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'Staff',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tools (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                serial_number TEXT UNIQUE,
                quantity INTEGER NOT NULL DEFAULT 1,
                location TEXT NOT NULL,
                condition TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Available',
                image_path TEXT,
                notes TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tool_id INTEGER NOT NULL,
                borrower TEXT NOT NULL,
                borrowed_at TEXT NOT NULL,
                due_date TEXT NOT NULL,
                quantity INTEGER NOT NULL DEFAULT 1,
                returned_at TEXT,
                notes TEXT,
                FOREIGN KEY (tool_id) REFERENCES tools(id)
            );

            CREATE TABLE IF NOT EXISTS maintenance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tool_id INTEGER NOT NULL,
                issue TEXT NOT NULL,
                action_taken TEXT,
                report_date TEXT NOT NULL,
                next_service TEXT,
                status TEXT NOT NULL DEFAULT 'Open',
                FOREIGN KEY (tool_id) REFERENCES tools(id)
            );
            """
        )

        tool_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(tools)").fetchall()
        }
        if "quantity" not in tool_columns:
            conn.execute(
                "ALTER TABLE tools ADD COLUMN quantity INTEGER NOT NULL DEFAULT 1"
            )

        transaction_columns = {
            row[1]
            for row in conn.execute("PRAGMA table_info(transactions)").fetchall()
        }
        if "quantity" not in transaction_columns:
            conn.execute(
                "ALTER TABLE transactions ADD COLUMN quantity INTEGER NOT NULL DEFAULT 1"
            )

        for name, category in STARTER_TOOLS:
            conn.execute(
                """
                INSERT INTO tools
                    (name, category, quantity, location, condition, status, notes, created_at)
                SELECT ?, ?, 1, 'Workshop', 'Good', 'Available', '', ?
                WHERE NOT EXISTS (
                    SELECT 1 FROM tools WHERE name = ? COLLATE NOCASE
                )
                """,
                (name, category, datetime.now().isoformat(), name),
            )

        tools_without_serials = conn.execute(
            """
            SELECT id FROM tools
            WHERE serial_number IS NULL OR trim(serial_number) = ''
            ORDER BY id
            """
        ).fetchall()
        for (tool_id,) in tools_without_serials:
            conn.execute(
                "UPDATE tools SET serial_number = ? WHERE id = ?",
                (generated_serial_number(conn, tool_id), tool_id),
            )

        admin_password = hashlib.sha256("admin123".encode()).hexdigest()
        conn.execute(
            """
            INSERT OR IGNORE INTO users (name, username, password, role, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            ("Administrator", "admin", admin_password, "Admin", datetime.now().isoformat()),
        )


def generated_serial_number(conn, tool_id):
    base_serial = f"TTK-{tool_id:06d}"
    serial_number = base_serial
    suffix = 1
    while conn.execute(
        "SELECT 1 FROM tools WHERE serial_number = ? AND id != ?",
        (serial_number, tool_id),
    ).fetchone():
        serial_number = f"{base_serial}-{suffix}"
        suffix += 1
    return serial_number


def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()


def fetch_all(query, params=()):
    with get_connection() as conn:
        return pd.read_sql_query(query, conn, params=params)


def execute(query, params=()):
    with get_connection() as conn:
        conn.execute(query, params)


def tool_options(include_all=False):
    df = fetch_all("SELECT id, name, serial_number FROM tools ORDER BY name")
    if include_all:
        options = {"All tools": None}
    else:
        options = {}
    for row in df.itertuples():
        label = f"{row.name} ({row.serial_number or 'No serial'})"
        options[label] = row.id
    return options


def inventory_with_availability():
    tools = fetch_all(
        """
        SELECT tools.*,
               COALESCE((
                   SELECT SUM(transactions.quantity)
                   FROM transactions
                   WHERE transactions.tool_id = tools.id
                     AND transactions.returned_at IS NULL
               ), 0) AS borrowed_quantity
        FROM tools
        ORDER BY tools.name
        """
    )
    if not tools.empty:
        image_paths = tools["image_path"]
        tools["image_path"] = image_paths.astype(object).where(
            image_paths.notna(), None
        )
        tools["available_quantity"] = (
            tools["quantity"] - tools["borrowed_quantity"]
        ).clip(lower=0)
        unavailable = (tools["status"] != "Available") | (
            tools["condition"] == "Needs Repair"
        )
        tools.loc[unavailable, "available_quantity"] = 0
    return tools


def save_upload(uploaded_file, tool_name):
    if uploaded_file is None:
        return None
    safe_name = "".join(c if c.isalnum() else "_" for c in tool_name)
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    file_path = UPLOAD_DIR / f"{safe_name}_{timestamp}_{uploaded_file.name}"
    file_path.write_bytes(uploaded_file.getbuffer())
    return str(file_path)


initialize_database()

st.set_page_config(
    page_title="ToolTrack",
    page_icon="⚙️",
    layout="wide",
)

st.markdown(
    """
    <style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');
    html, body, [class*="css"] {
        font-family: 'Inter', sans-serif;
        -webkit-font-smoothing: auto;
        text-rendering: auto;
    }
    :root {
        color-scheme: light;
        --text-color: #17243a;
        --background-color: #f4f7fb;
        --secondary-background-color: #ffffff;
        --primary-color: #c47713;
    }
    .stApp,
    [data-testid="stAppViewContainer"] {
        background: #f4f7fb !important;
        color: #17243a !important;
    }
    [data-testid="stMain"] {
        color: #17243a !important;
    }
    [data-testid="stMain"] h1,
    [data-testid="stMain"] h2,
    [data-testid="stMain"] h3,
    [data-testid="stMain"] h4,
    [data-testid="stMain"] p,
    [data-testid="stMain"] li,
    [data-testid="stMain"] label {
        color: #17243a;
    }
    [data-testid="stMain"] [data-testid="stCaptionContainer"] p,
    [data-testid="stMain"] [data-testid="stCaptionContainer"] {
        color: #53657b;
    }
    [data-testid="stMain"] input,
    [data-testid="stMain"] textarea,
    [data-testid="stMain"] [role="combobox"] {
        background-color: #ffffff !important;
        color: #17243a !important;
        -webkit-text-fill-color: #17243a;
    }
    .stApp, [data-testid="stAppViewContainer"] {
        filter: none !important;
        backdrop-filter: none !important;
        -webkit-backdrop-filter: none !important;
    }
    [data-testid="stSidebar"] { background: #10243e; }
    [data-testid="stSidebar"] * { color: #eaf1fa; }
    [data-testid="stSidebar"] .stButton button {
        width: 100%; border: 1px solid #2b4667; background: #173252;
        color: white; border-radius: 10px; font-weight: 600;
    }
    [data-testid="stSidebar"] .stButton button:hover { border-color: #f0a43a; color: #ffc66d; }
    h1, h2, h3 { color: #17243a; }
    .brand { display: flex; align-items: center; gap: 14px; padding: 10px 4px 20px 4px; }
    .brand-icon {
        width: 48px; height: 48px; border-radius: 12px; background: #f0a43a;
        display: flex; align-items: center; justify-content: center; font-size: 28px;
    }
    .brand-title { color: white; font-size: 20px; font-weight: 800; line-height: 1.1; }
    .brand-subtitle { color: #9fb2ca; font-size: 11px; margin-top: 4px; }
    .metric-card {
        background: white; border-radius: 16px; padding: 18px;
        border: 1px solid #e7edf4; box-shadow: 0 4px 18px rgba(26, 54, 93, 0.05);
    }
    .metric-card .label { color: #708197; font-size: 13px; font-weight: 600; }
    .metric-card .value { color: #17243a; font-size: 28px; font-weight: 800; }
    .login-logo {
        text-align: center; font-size: 52px; line-height: 1;
        margin: 4px 0 12px 0; filter: none;
    }
    .login-title {
        text-align: center; color: #17243a; font-size: 28px;
        line-height: 1.2; font-weight: 800; letter-spacing: -0.02em;
    }
    .login-subtitle {
        text-align: center; color: #708197; font-size: 14px;
        margin: 8px 0 20px 0;
    }
    [data-testid="stVerticalBlockBorderWrapper"]:has(.login-title) {
        width: 100%;
        max-width: 440px;
        margin: 0 auto;
        padding: 30px 34px 24px 34px;
        border: 1px solid #dfe7f1;
        border-radius: 20px;
        background: #ffffff;
        box-shadow: 0 18px 48px rgba(26, 54, 93, 0.12);
        backdrop-filter: none;
        -webkit-backdrop-filter: none;
    }
    [data-testid="stVerticalBlockBorderWrapper"]:has(.login-title)
    [data-testid="stVerticalBlock"] {
        gap: 0.55rem;
    }
    [data-testid="stTabs"] [data-baseweb="tab-list"] {
        background: #f1f5f9;
        border-radius: 12px;
        padding: 4px;
        gap: 4px;
    }
    [data-testid="stTabs"] [role="tab"] {
        flex: 1;
        justify-content: center;
        min-height: 42px;
        border-radius: 8px;
        font-weight: 700;
        color: #708197;
    }
    [data-testid="stTabs"] [aria-selected="true"] {
        background: #ffffff;
        color: #17243a;
        box-shadow: 0 2px 8px rgba(26, 54, 93, 0.08);
    }
    [data-testid="stTabs"] [data-baseweb="tab-highlight"] {
        display: none;
    }
    [data-testid="stTabs"] [data-baseweb="tab-border"] {
        display: none;
    }
    [data-testid="stForm"] label,
    [data-testid="stForm"] input {
        font-size: 14px;
        color: #17243a;
    }
    [data-testid="stForm"] input::placeholder {
        color: #9aa8b8;
        opacity: 1;
    }
    [data-testid="stMainBlockContainer"] { padding-top: 2.5rem; }
    [data-testid="stForm"] {
        border: none; padding: 8px 0 0 0;
        background: transparent;
    }
    [data-testid="stForm"] input {
        min-height: 46px; border-radius: 10px;
        border: 1px solid #dce5ef; background: #ffffff;
    }
    [data-testid="stForm"] input:focus {
        border-color: #f0a43a;
        box-shadow: 0 0 0 3px rgba(240, 164, 58, 0.14);
    }
    [data-testid="stForm"] button {
        min-height: 46px; border-radius: 10px;
        border: none; background: #f0a43a; color: #17243a;
        font-weight: 800; margin-top: 6px;
    }
    [data-testid="stForm"] button:hover {
        border: none; background: #df9227; color: #17243a;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


if "logged_in" not in st.session_state:
    st.session_state.logged_in = False


def login_page():
    st.markdown(
        """
        <style>
        [data-testid="stAppViewContainer"] {
            background:
                radial-gradient(circle at 50% 18%, rgba(240, 164, 58, 0.10), transparent 28%),
                linear-gradient(135deg, #eef4fb 0%, #f8fafc 100%);
        }
        [data-testid="stHeader"],
        [data-testid="stDecoration"] {
            background: transparent;
        }
        [data-testid="stMainBlockContainer"] {
            max-width: 1120px;
            min-height: calc(100vh - 2rem);
            padding-top: 8vh;
            padding-bottom: 3rem;
        }
        [data-testid="stMain"] {
            filter: none !important;
            backdrop-filter: none !important;
            -webkit-backdrop-filter: none !important;
        }
        [data-testid="stCaptionContainer"] {
            text-align: center;
            color: #708197;
        }
        @media (max-width: 700px) {
            [data-testid="stMainBlockContainer"] {
                min-height: 100vh;
                padding: 3rem 0.75rem 2rem 0.75rem;
            }
            [data-testid="stVerticalBlockBorderWrapper"]:has(.login-title) {
                max-width: 100%;
                padding: 24px 20px 20px 20px;
                border-radius: 16px;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    col1, col2, col3 = st.columns([1, 1.35, 1], gap="large")
    with col2:
        with st.container(border=True):
            st.markdown(
                """
                <div class="login-logo">⚙️</div>
                <div class="login-title">ToolTrack</div>
                <div class="login-subtitle">Mechanical Engineering Tool Inventory</div>
                """,
                unsafe_allow_html=True,
            )
            tab_login, tab_create = st.tabs(["Sign In", "Create Account"])

            with tab_login:
                with st.form("login_form"):
                    username = st.text_input("Username", placeholder="Enter your username")
                    password = st.text_input("Password", type="password", placeholder="Enter your password")
                    submitted = st.form_submit_button("Sign In", use_container_width=True)
                if submitted:
                    with get_connection() as conn:
                        user = conn.execute(
                            "SELECT id, name, username, role FROM users WHERE username = ? AND password = ?",
                            (username.strip(), hash_password(password)),
                        ).fetchone()
                    if user:
                        st.session_state.logged_in = True
                        st.session_state.user = {
                            "id": user[0],
                            "name": user[1],
                            "username": user[2],
                            "role": user[3],
                        }
                        st.rerun()
                    else:
                        st.error("Invalid username or password.")

            with tab_create:
                with st.form("create_account_form"):
                    full_name = st.text_input("Full name")
                    new_username = st.text_input("Username")
                    new_password = st.text_input("Password", type="password")
                    confirm_password = st.text_input("Confirm password", type="password")
                    role = st.selectbox("Account role", ["Staff", "Technician", "Instructor", "Student"])
                    create = st.form_submit_button("Create Account", use_container_width=True)
                if create:
                    if not full_name.strip() or not new_username.strip() or not new_password:
                        st.warning("Please complete all fields.")
                    elif new_password != confirm_password:
                        st.error("Passwords do not match.")
                    elif len(new_password) < 6:
                        st.error("Password must be at least 6 characters.")
                    else:
                        try:
                            execute(
                                """
                                INSERT INTO users (name, username, password, role, created_at)
                                VALUES (?, ?, ?, ?, ?)
                                """,
                                (
                                    full_name.strip(),
                                    new_username.strip(),
                                    hash_password(new_password),
                                    role,
                                    datetime.now().isoformat(),
                                ),
                            )
                            st.success("Account created. You can now sign in.")
                        except sqlite3.IntegrityError:
                            st.error("That username is already taken.")

if not st.session_state.logged_in:
    login_page()
    st.stop()


def page_header(title, subtitle):
    st.markdown(f"## {title}")
    st.caption(subtitle)
    st.divider()


with st.sidebar:
    st.markdown(
        """
        <div class="brand">
            <div class="brand-icon">⚙️</div>
            <div>
                <div class="brand-title">ToolTrack</div>
                <div class="brand-subtitle">MECHANICAL ENGINEERING</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.caption(f"Signed in as {st.session_state.user['name']}")
    st.caption(st.session_state.user["role"])
    st.divider()

    nav = st.radio(
        "Navigation",
        ["Dashboard", "Tool Inventory", "Borrow / Return", "Maintenance", "Reports", "About / Help"],
        label_visibility="collapsed",
    )
    st.divider()
    if st.button("Sign Out", use_container_width=True):
        st.session_state.logged_in = False
        st.session_state.pop("user", None)
        st.rerun()


if nav == "Dashboard":
    page_header("Dashboard", "Live overview of tool availability and workshop activity")

    tools = inventory_with_availability()
    active_loans = fetch_all(
        "SELECT * FROM transactions WHERE returned_at IS NULL"
    )
    maintenance = fetch_all("SELECT * FROM maintenance")
    overdue = fetch_all(
        "SELECT * FROM transactions WHERE returned_at IS NULL AND date(due_date) < date('now')"
    )

    total_quantity = int(tools["quantity"].sum()) if not tools.empty else 0
    available_quantity = (
        int(tools.loc[tools["status"] == "Available", "available_quantity"].sum())
        if not tools.empty
        else 0
    )
    borrowed_quantity = (
        int(active_loans["quantity"].sum()) if not active_loans.empty else 0
    )
    overdue_quantity = (
        int(overdue["quantity"].sum()) if not overdue.empty else 0
    )
    col1, col2, col3, col4 = st.columns(4)
    cards = [
        ("Total Tools", total_quantity),
        ("Available", available_quantity),
        ("Borrowed", borrowed_quantity),
        ("Overdue", overdue_quantity),
    ]
    for col, (label, value) in zip((col1, col2, col3, col4), cards):
        with col:
            st.markdown(
                f'<div class="metric-card"><div class="label">{label}</div><div class="value">{value}</div></div>',
                unsafe_allow_html=True,
            )

    st.write("")
    left, right = st.columns([1.5, 1])
    with left:
        st.subheader("Tools by Category")
        if tools.empty:
            st.info("No tools have been registered yet.")
        else:
            chart_data = tools.assign(
                available=tools["available_quantity"].where(
                    tools["status"] == "Available", 0
                )
            ).groupby("category")[["available", "borrowed_quantity"]].sum()
            chart_data.columns = ["Available", "Borrowed"]
            st.bar_chart(chart_data)

    with right:
        st.subheader("Inventory Alerts")
        low_stock = tools[
            (tools["status"] == "Available")
            & (tools["condition"] != "Needs Repair")
            & (tools["available_quantity"] <= LOW_STOCK_THRESHOLD)
        ] if not tools.empty else tools
        damaged = tools[tools["condition"] == "Needs Repair"] if not tools.empty else tools
        st.metric(
            f"Low stock ({LOW_STOCK_THRESHOLD} or fewer available)",
            len(low_stock),
        )
        st.metric("Needs repair", len(damaged))
        if not low_stock.empty:
            st.caption("Low-stock items")
            st.dataframe(
                low_stock[["name", "available_quantity", "quantity"]],
                use_container_width=True,
                hide_index=True,
            )
        if not damaged.empty:
            st.caption("Damaged items")
            st.dataframe(
                damaged[["name", "location", "condition"]],
                use_container_width=True,
                hide_index=True,
            )

    st.subheader("Maintenance")
    open_reports = maintenance[maintenance["status"] != "Completed"] if not maintenance.empty else maintenance
    st.metric("Open reports", len(open_reports))
    if not open_reports.empty:
        st.dataframe(
            open_reports[["tool_id", "issue", "report_date", "status"]],
            use_container_width=True,
            hide_index=True,
        )

    st.subheader("Recent Borrowing Activity")
    history = fetch_all(
        """
        SELECT t.name AS Tool, tr.quantity AS Quantity,
               tr.borrower AS Borrower, tr.borrowed_at AS Borrowed,
               tr.due_date AS 'Due Date', tr.returned_at AS Returned
        FROM transactions tr
        JOIN tools t ON t.id = tr.tool_id
        ORDER BY tr.id DESC
        LIMIT 8
        """
    )
    if history.empty:
        st.info("No borrowing activity recorded.")
    else:
        st.dataframe(history, use_container_width=True, hide_index=True)


elif nav == "Tool Inventory":
    page_header("Tool Inventory", "Add, edit, search, and manage workshop tools")

    tab_inventory, tab_add = st.tabs(["Inventory", "Add Equipment"])

    with tab_add:
        with st.form("add_tool_form", clear_on_submit=True):
            c1, c2 = st.columns(2)
            with c1:
                name = st.text_input("Equipment name")
                category = st.selectbox(
                    "Category",
                    ["Hand Tools", "Power Tools", "Measuring Tools", "Machinery", "Safety Equipment", "Other"],
                )
                serial_number = st.text_input(
                    "Serial / asset number",
                    help="Leave blank to generate an inventory serial number.",
                )
                quantity = st.number_input("Quantity", min_value=1, value=1, step=1)
            with c2:
                location = st.text_input("Storage location")
                condition = st.selectbox("Condition", ["Excellent", "Good", "Fair", "Needs Repair"])
                status = st.selectbox("Status", ["Available", "Under Maintenance", "Retired"])
            notes = st.text_area("Notes")
            uploaded_image = st.file_uploader("Equipment photo", type=["jpg", "jpeg", "png"])
            submitted = st.form_submit_button("Add Equipment", use_container_width=True)

        if submitted:
            if not name.strip() or not location.strip():
                st.warning("Equipment name and storage location are required.")
            else:
                image_path = save_upload(uploaded_image, name)
                try:
                    with get_connection() as conn:
                        cursor = conn.execute(
                            """
                            INSERT INTO tools
                            (name, category, serial_number, quantity, location, condition, status, image_path, notes, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                name.strip(),
                                category,
                                serial_number.strip() or None,
                                quantity,
                                location.strip(),
                                condition,
                                status,
                                image_path,
                                notes.strip(),
                                datetime.now().isoformat(),
                            ),
                        )
                        if not serial_number.strip():
                            tool_id = cursor.lastrowid
                            conn.execute(
                                "UPDATE tools SET serial_number = ? WHERE id = ?",
                                (generated_serial_number(conn, tool_id), tool_id),
                            )
                    st.success(f"{name} added to inventory.")
                except sqlite3.IntegrityError:
                    st.error("That serial or asset number already exists.")

    with tab_inventory:
        st.caption(
            "To change a tool photo, expand **Edit [tool name]**, upload a replacement, "
            "and select **Save changes**. Click a photo to enlarge it."
        )
        tools = inventory_with_availability()
        if not tools.empty:
            with st.expander("Upload photos for multiple tools"):
                st.caption(
                    "Choose one or more images from your Pictures folder. "
                    "You can select several files at once; each image can be previewed "
                    "and assigned to a tool below."
                )
                uploaded_photos = st.file_uploader(
                    "Choose tool photos",
                    type=["jpg", "jpeg", "png"],
                    accept_multiple_files=True,
                    key="bulk_tool_photos",
                )
                if uploaded_photos:
                    tool_rows = list(tools.itertuples())
                    tool_labels = [
                        f"{row.name} ({row.serial_number or 'No serial'}) — ID {row.id}"
                        for row in tool_rows
                    ]
                    tool_ids = {
                        label: row.id
                        for label, row in zip(tool_labels, tool_rows)
                    }
                    tool_names = {row.id: row.name for row in tool_rows}
                    assignments = []
                    for index, photo in enumerate(uploaded_photos):
                        with st.container(border=True):
                            preview_col, assignment_col = st.columns([1, 3])
                            with preview_col:
                                st.image(photo, width=160)
                            with assignment_col:
                                st.caption(photo.name)
                                file_stem = Path(photo.name).stem.casefold()
                                suggested_index = next(
                                    (
                                        option_index
                                        for option_index, row in enumerate(tool_rows)
                                        if file_stem == row.name.casefold()
                                        or (
                                            row.serial_number
                                            and file_stem == str(row.serial_number).casefold()
                                        )
                                    ),
                                    0,
                                )
                                assignments.append(
                                    st.selectbox(
                                        "Assign photo to tool",
                                        tool_labels,
                                        index=suggested_index,
                                        key=f"bulk_photo_tool_{index}_{photo.name}",
                                    )
                                )

                    if st.button("Save uploaded photos", key="save_bulk_tool_photos"):
                        if len(set(assignments)) != len(assignments):
                            st.error("Assign each photo to a different tool before saving.")
                        else:
                            saved_photos = [
                                (
                                    tool_ids[tool_label],
                                    save_upload(
                                        photo, tool_names[tool_ids[tool_label]]
                                    ),
                                )
                                for photo, tool_label in zip(uploaded_photos, assignments)
                            ]
                            with get_connection() as conn:
                                conn.executemany(
                                    "UPDATE tools SET image_path = ? WHERE id = ?",
                                    [
                                        (image_path, tool_id)
                                        for tool_id, image_path in saved_photos
                                    ],
                                )
                            st.success(f"Saved {len(saved_photos)} tool photos.")
                            st.rerun()

        search = st.text_input("Search equipment", placeholder="Name, category, serial number, or location")
        if not tools.empty:
            filters = st.columns(2)
            category_filter = filters[0].selectbox(
                "Category",
                ["All categories", *sorted(tools["category"].dropna().unique())],
            )
            status_filter = filters[1].selectbox(
                "Status",
                ["All statuses", "Available", "Borrowed", "Under Maintenance", "Retired"],
            )
            mask = (
                tools["name"].str.contains(search, case=False, na=False)
                | tools["category"].str.contains(search, case=False, na=False)
                | tools["serial_number"].astype("string").str.contains(search, case=False, na=False)
                | tools["location"].str.contains(search, case=False, na=False)
            ) if search else pd.Series(True, index=tools.index)
            if category_filter != "All categories":
                mask &= tools["category"] == category_filter
            if status_filter == "Borrowed":
                mask &= (
                    (tools["borrowed_quantity"] > 0)
                    & (tools["available_quantity"] == 0)
                )
            elif status_filter == "Available":
                mask &= (
                    (tools["status"] == "Available")
                    & (tools["condition"] != "Needs Repair")
                )
            elif status_filter == "Under Maintenance":
                mask &= (
                    (tools["status"] == "Under Maintenance")
                    | (tools["condition"] == "Needs Repair")
                )
            elif status_filter != "All statuses":
                mask &= tools["status"] == status_filter
            filtered = tools[mask]

            if filtered.empty:
                st.info("No equipment matches your search.")
            for tool in filtered.itertuples():
                with st.container(border=True):
                    c1, c2, c3 = st.columns([1, 3, 1])
                    with c1:
                        if tool.image_path and Path(tool.image_path).exists():
                            st.image(tool.image_path)
                            st.caption("Click the photo to enlarge it.")
                        else:
                            st.markdown(
                                "<div style='height:100px;display:flex;align-items:center;justify-content:center;"
                                "background:#eef3f8;border-radius:10px;font-size:42px'>⚙️</div>",
                                unsafe_allow_html=True,
                            )
                    with c2:
                        st.markdown(f"### {tool.name}")
                        st.write(
                            f"**Category:** {tool.category}  |  "
                            f"**Serial:** {tool.serial_number or 'N/A'}"
                        )
                        st.write(
                            f"**Location:** {tool.location}  |  "
                            f"**Condition:** {tool.condition}"
                        )
                        st.write(
                            f"**Quantity:** {tool.quantity}  |  "
                            f"**Available:** {tool.available_quantity}  |  "
                            f"**Borrowed:** {tool.borrowed_quantity}"
                        )
                        if tool.notes:
                            st.caption(tool.notes)
                    with c3:
                        display_status = (
                            "Borrowed"
                            if tool.status == "Available"
                            and tool.borrowed_quantity > 0
                            and tool.available_quantity == 0
                            else (
                                "Under Maintenance"
                                if tool.condition == "Needs Repair"
                                and tool.status != "Retired"
                                else tool.status
                            )
                        )
                        status_color = {
                            "Available": "green",
                            "Borrowed": "orange",
                            "Under Maintenance": "red",
                            "Retired": "gray",
                        }.get(display_status, "gray")
                        st.markdown(f":{status_color}[**{display_status}**]")
                        if st.button("Remove", key=f"remove_{tool.id}", type="secondary"):
                            execute("DELETE FROM maintenance WHERE tool_id = ?", (tool.id,))
                            execute("DELETE FROM transactions WHERE tool_id = ?", (tool.id,))
                            execute("DELETE FROM tools WHERE id = ?", (tool.id,))
                            st.rerun()
                    if tool.image_path and Path(tool.image_path).exists():
                        with st.expander(f"View {tool.name} photo"):
                            st.image(tool.image_path)
                    with st.expander(f"Edit {tool.name}"):
                        with st.form(f"edit_tool_{tool.id}"):
                            edit_col1, edit_col2 = st.columns(2)
                            with edit_col1:
                                edited_name = st.text_input(
                                    "Equipment name",
                                    value=tool.name,
                                    key=f"edit_name_{tool.id}",
                                )
                                edited_category = st.selectbox(
                                    "Category",
                                    ["Hand Tools", "Power Tools", "Measuring Tools", "Machinery", "Safety Equipment", "Other"],
                                    index=["Hand Tools", "Power Tools", "Measuring Tools", "Machinery", "Safety Equipment", "Other"].index(tool.category)
                                    if tool.category in ["Hand Tools", "Power Tools", "Measuring Tools", "Machinery", "Safety Equipment", "Other"]
                                    else 5,
                                    key=f"edit_category_{tool.id}",
                                )
                                edited_serial = st.text_input(
                                    "Serial / asset number",
                                    value=tool.serial_number or "",
                                    key=f"edit_serial_{tool.id}",
                                )
                                edited_quantity = st.number_input(
                                    "Quantity",
                                    min_value=max(1, int(tool.borrowed_quantity)),
                                    value=max(int(tool.quantity), int(tool.borrowed_quantity), 1),
                                    step=1,
                                    key=f"edit_quantity_{tool.id}",
                                )
                            with edit_col2:
                                edited_location = st.text_input(
                                    "Storage location",
                                    value=tool.location,
                                    key=f"edit_location_{tool.id}",
                                )
                                condition_options = ["Excellent", "Good", "Fair", "Needs Repair"]
                                edited_condition = st.selectbox(
                                    "Condition",
                                    condition_options,
                                    index=condition_options.index(tool.condition)
                                    if tool.condition in condition_options
                                    else 0,
                                    key=f"edit_condition_{tool.id}",
                                )
                                status_options = ["Available", "Under Maintenance", "Retired"]
                                edited_status = st.selectbox(
                                    "Status",
                                    status_options,
                                    index=status_options.index(tool.status)
                                    if tool.status in status_options
                                    else 0,
                                    key=f"edit_status_{tool.id}",
                                )
                            edited_notes = st.text_area(
                                "Notes",
                                value=tool.notes or "",
                                key=f"edit_notes_{tool.id}",
                            )
                            edited_image = st.file_uploader(
                                "Replace equipment photo",
                                type=["jpg", "jpeg", "png"],
                                key=f"edit_image_{tool.id}",
                                help="Use a clear, high-resolution image. The current photo remains unless you replace or remove it.",
                            )
                            remove_photo = st.checkbox(
                                "Remove current photo",
                                key=f"remove_photo_{tool.id}",
                                disabled=not bool(tool.image_path),
                            )
                            save_tool = st.form_submit_button("Save changes")
                        if save_tool:
                            if not edited_name.strip() or not edited_location.strip():
                                st.warning("Equipment name and storage location are required.")
                            else:
                                try:
                                    image_path = tool.image_path
                                    if remove_photo:
                                        image_path = None
                                    elif edited_image is not None:
                                        image_path = save_upload(edited_image, edited_name)
                                    with get_connection() as conn:
                                        serial_number = edited_serial.strip() or generated_serial_number(
                                            conn, tool.id
                                        )
                                        conn.execute(
                                            """
                                            UPDATE tools
                                            SET name = ?, category = ?, serial_number = ?,
                                                quantity = ?, location = ?, condition = ?,
                                                status = ?, notes = ?, image_path = ?
                                            WHERE id = ?
                                            """,
                                            (
                                                edited_name.strip(),
                                                edited_category,
                                                serial_number,
                                                edited_quantity,
                                                edited_location.strip(),
                                                edited_condition,
                                                edited_status,
                                                edited_notes.strip(),
                                                image_path,
                                                tool.id,
                                            ),
                                        )
                                    st.success("Equipment updated.")
                                    st.rerun()
                                except sqlite3.IntegrityError:
                                    st.error("That serial or asset number already exists.")
        else:
            st.info("No equipment registered. Use **Add Equipment** to begin.")


elif nav == "Borrow / Return":
    page_header("Borrow / Return", "Issue tools to users and record their return")

    tab_borrow, tab_return = st.tabs(["Borrow Equipment", "Return Equipment"])

    with tab_borrow:
        available = inventory_with_availability()
        available = available[
            (available["status"] == "Available")
            & (available["available_quantity"] > 0)
        ]
        if available.empty:
            st.info("There are no tools currently available to borrow.")
        else:
            options = {
                f"{row.name} ({row.serial_number or 'No serial'}) — {row.available_quantity} available": row.id
                for row in available.itertuples()
            }
            with st.form("borrow_form"):
                tool_label = st.selectbox("Equipment", list(options))
                selected_tool_id = options[tool_label]
                selected_tool = available.loc[
                    available["id"] == selected_tool_id
                ].iloc[0]
                borrow_quantity = st.number_input(
                    "Quantity to borrow",
                    min_value=1,
                    max_value=int(selected_tool["available_quantity"]),
                    value=1,
                    step=1,
                )
                borrower = st.text_input("Borrower name")
                due_date = st.date_input("Due date", value=date.today(), min_value=date.today())
                borrow_notes = st.text_area("Notes")
                borrow_submit = st.form_submit_button("Record Borrow", use_container_width=True)
            if borrow_submit:
                if not borrower.strip():
                    st.warning("Enter the borrower's name.")
                else:
                    execute(
                        """
                        INSERT INTO transactions
                        (tool_id, borrower, borrowed_at, due_date, quantity, notes)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            selected_tool_id,
                            borrower.strip(),
                            datetime.now().isoformat(),
                            due_date.isoformat(),
                            borrow_quantity,
                            borrow_notes.strip(),
                        ),
                    )
                    st.success(
                        f"{borrow_quantity} {selected_tool['name']} borrowed by {borrower.strip()}."
                    )

    with tab_return:
        loans = fetch_all(
            """
            SELECT tr.id, t.name, t.serial_number, tr.borrower, tr.borrowed_at,
                   tr.due_date, tr.quantity
            FROM transactions tr
            JOIN tools t ON t.id = tr.tool_id
            WHERE tr.returned_at IS NULL
            ORDER BY tr.due_date
            """
        )
        if loans.empty:
            st.info("There are no active loans.")
        else:
            loan_options = {
                f"{row.name} — {row.borrower} ({row.quantity} borrowed, due {row.due_date})": row.id
                for row in loans.itertuples()
            }
            with st.form("return_form"):
                loan_label = st.selectbox("Active loan", list(loan_options))
                condition = st.selectbox(
                    "Return condition",
                    ["Excellent", "Good", "Fair", "Needs Repair"],
                )
                return_notes = st.text_area("Return notes")
                return_submit = st.form_submit_button("Record Return", use_container_width=True)
            if return_submit:
                transaction_id = loan_options[loan_label]
                with get_connection() as conn:
                    tool_id = conn.execute(
                        "SELECT tool_id FROM transactions WHERE id = ?",
                        (transaction_id,),
                    ).fetchone()[0]
                execute(
                    "UPDATE transactions SET returned_at = ?, notes = ? WHERE id = ?",
                    (datetime.now().isoformat(), return_notes.strip(), transaction_id),
                )
                new_status = "Under Maintenance" if condition == "Needs Repair" else "Available"
                execute(
                    "UPDATE tools SET condition = ?, status = ? WHERE id = ?",
                    (condition, new_status, tool_id),
                )
                st.success("Tool return recorded.")


elif nav == "Reports":
    page_header("Reports", "Filter and export borrowing and return history")

    history = fetch_all(
        """
        SELECT tr.id AS 'Transaction ID',
               t.name AS 'Equipment',
               t.serial_number AS 'Serial Number',
               tr.borrower AS 'Borrower',
               tr.borrowed_at AS 'Borrowed At',
               tr.due_date AS 'Due Date',
               tr.quantity AS 'Quantity',
               tr.returned_at AS 'Returned At',
               tr.notes AS 'Notes'
        FROM transactions tr
        JOIN tools t ON t.id = tr.tool_id
        ORDER BY tr.id DESC
        """
    )
    if history.empty:
        st.info("No borrowing records yet.")
    else:
        search = st.text_input("Filter history", placeholder="Borrower or equipment")
        if search:
            history = history[
                history["Equipment"].str.contains(search, case=False, na=False)
                | history["Borrower"].str.contains(search, case=False, na=False)
            ]

        st.dataframe(history, use_container_width=True, hide_index=True)
        csv = history.to_csv(index=False).encode("utf-8")
        st.download_button(
            "Export History as CSV",
            csv,
            file_name=f"tooltrack_history_{date.today().isoformat()}.csv",
            mime="text/csv",
        )


elif nav == "Maintenance":
    page_header("Maintenance", "Track equipment issues, repairs, and service schedules")

    tab_report, tab_records = st.tabs(["Create Report", "Maintenance Records"])

    with tab_report:
        tools = fetch_all("SELECT id, name, serial_number FROM tools ORDER BY name")
        if tools.empty:
            st.info("Add equipment before creating a maintenance report.")
        else:
            options = {
                f"{row.name} ({row.serial_number or 'No serial'})": row.id
                for row in tools.itertuples()
            }
            with st.form("maintenance_form", clear_on_submit=True):
                tool_label = st.selectbox("Equipment", list(options))
                issue = st.text_area("Issue or damage report")
                action_taken = st.text_area("Action taken")
                report_date = st.date_input("Report date", value=date.today())
                next_service = st.date_input(
                    "Next service date",
                    value=date.today(),
                )
                report_status = st.selectbox("Status", ["Open", "In Progress", "Waiting for Parts", "Completed"])
                submit_report = st.form_submit_button("Save Maintenance Report", use_container_width=True)
            if submit_report:
                if not issue.strip():
                    st.warning("Describe the issue or damage.")
                else:
                    tool_id = options[tool_label]
                    execute(
                        """
                        INSERT INTO maintenance
                        (tool_id, issue, action_taken, report_date, next_service, status)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        (
                            tool_id,
                            issue.strip(),
                            action_taken.strip(),
                            report_date.isoformat(),
                            next_service.isoformat(),
                            report_status,
                        ),
                    )
                    if report_status != "Completed":
                        execute(
                            "UPDATE tools SET status = 'Under Maintenance' WHERE id = ?",
                            (tool_id,),
                        )
                    else:
                        execute(
                            "UPDATE tools SET status = 'Available' WHERE id = ?",
                            (tool_id,),
                        )
                    st.success("Maintenance report saved.")

    with tab_records:
        records = fetch_all(
            """
            SELECT m.id AS 'Report ID',
                   t.name AS 'Equipment',
                   m.issue AS 'Issue',
                   m.action_taken AS 'Action Taken',
                   m.report_date AS 'Report Date',
                   m.next_service AS 'Next Service',
                   m.status AS 'Status'
            FROM maintenance m
            JOIN tools t ON t.id = m.tool_id
            ORDER BY m.id DESC
            """
        )
        if records.empty:
            st.info("No maintenance reports have been created.")
        else:
            st.dataframe(records, use_container_width=True, hide_index=True)


elif nav == "About / Help":
    page_header("About / Help", "Information and usage guide for ToolTrack")

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("About ToolTrack")
        st.write(
            "ToolTrack is a web-based tool inventory and monitoring system designed for "
            "mechanical engineering workshops. It helps staff register equipment, monitor "
            "availability, manage borrowing, and document maintenance activities."
        )
        st.warning(
            "Data is stored in the local `tooltrack.db` file. On Streamlit "
            "Community Cloud, local files may be reset during restarts or redeploys; "
            "use hosted storage for data that must persist."
        )
    with c2:
        st.subheader("Quick Guide")
        st.markdown(
            """
            1. Create an account or sign in.
            2. Add tools and quantities under **Tool Inventory**.
            3. Search or filter tools by category and status.
            4. Record tool quantities borrowed and their due dates.
            5. Record returns and the condition of returned tools.
            6. Review borrowing history and export it as CSV under **Reports**.
            7. Log repairs and service schedules under **Maintenance**.
            """
        )

    st.subheader("Support")
    st.write("For system support, contact the workshop administrator or IT support team.")