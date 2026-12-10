import sqlite3
from pathlib import Path
from contextlib import contextmanager


PROJECT_DIR = Path(__file__).resolve().parent.parent

DATABASE_DIR = PROJECT_DIR / "database"

DATABASE_DIR.mkdir(parents=True, exist_ok=True)

DB_PATH = DATABASE_DIR / "recovery.db"


def get_connection():

    conn = sqlite3.connect(
        DB_PATH,
        timeout=10
    )

    conn.row_factory = sqlite3.Row

    conn.execute("PRAGMA foreign_keys = ON")

    return conn


@contextmanager
def database_session():

    conn = get_connection()

    try:

        yield conn

        conn.commit()

    except Exception:

        conn.rollback()

        raise

    finally:

        conn.close()

def initialize_database():

    with database_session() as conn:

        conn.executescript("""

        CREATE TABLE IF NOT EXISTS users (

                user_id INTEGER PRIMARY KEY AUTOINCREMENT,

                username TEXT NOT NULL UNIQUE,

                full_name TEXT NOT NULL,

                password_hash TEXT NOT NULL,

                role TEXT NOT NULL DEFAULT 'Manager'
                    CHECK (role IN ('Manager', 'Admin')),

                is_active INTEGER NOT NULL DEFAULT 1
                    CHECK (is_active IN (0, 1)),

                created_at TEXT DEFAULT CURRENT_TIMESTAMP

            );


            CREATE TABLE IF NOT EXISTS recovery_cases (

                case_id TEXT PRIMARY KEY,

                loan_id TEXT NOT NULL UNIQUE,

                customer_name TEXT,

                region TEXT NOT NULL,

                complexity TEXT NOT NULL
                    CHECK (
                        complexity IN (
                            'Simple',
                            'Moderate',
                            'Complex'
                        )
                    ),

                outstanding_balance REAL NOT NULL
                    CHECK (outstanding_balance >= 0),

                days_since_last_contact INTEGER NOT NULL
                    CHECK (days_since_last_contact >= 0),

                model_features TEXT,

                model_score REAL
                    CHECK (model_score BETWEEN 0 AND 1),

                model_rank_score REAL
                    CHECK (model_rank_score BETWEEN 0 AND 100),

                balance_score REAL
                    CHECK (balance_score BETWEEN 0 AND 100),

                urgency_score REAL
                    CHECK (urgency_score BETWEEN 0 AND 100),

                priority_score REAL
                    CHECK (priority_score BETWEEN 0 AND 100),

                priority_category TEXT
                    CHECK (
                        priority_category IN (
                            'High',
                            'Medium',
                            'Low'
                        )
                    ),

                case_status TEXT NOT NULL DEFAULT 'Pending'
                    CHECK (
                        case_status IN (
                            'Pending',
                            'Assigned',
                            'In Progress',
                            'On Hold',
                            'Closed'
                        )
                    ),

                data_source TEXT NOT NULL DEFAULT 'Manual',

                created_at TEXT DEFAULT CURRENT_TIMESTAMP,

                updated_at TEXT DEFAULT CURRENT_TIMESTAMP

            );


            CREATE TABLE IF NOT EXISTS agents (

                agent_id TEXT PRIMARY KEY,

                agent_name TEXT NOT NULL,

                region TEXT NOT NULL,

                experience_years INTEGER NOT NULL
                    CHECK (experience_years >= 0),

                expertise_level TEXT NOT NULL
                    CHECK (
                        expertise_level IN (
                            'Junior',
                            'Intermediate',
                            'Senior'
                        )
                    ),

                max_capacity INTEGER NOT NULL
                    CHECK (max_capacity > 0),

                existing_workload INTEGER NOT NULL DEFAULT 0
                    CHECK (existing_workload >= 0),

                availability INTEGER NOT NULL DEFAULT 1
                    CHECK (availability IN (0, 1)),

                is_active INTEGER NOT NULL DEFAULT 1
                    CHECK (is_active IN (0, 1)),

                data_source TEXT NOT NULL DEFAULT 'Manual',

                created_at TEXT DEFAULT CURRENT_TIMESTAMP,

                updated_at TEXT DEFAULT CURRENT_TIMESTAMP,

                CHECK (existing_workload <= max_capacity)

            );


            CREATE TABLE IF NOT EXISTS recommendations (

                recommendation_id INTEGER
                    PRIMARY KEY AUTOINCREMENT,

                run_id TEXT NOT NULL,

                case_id TEXT NOT NULL,

                agent_id TEXT NOT NULL,

                priority_score REAL NOT NULL
                    CHECK (priority_score BETWEEN 0 AND 100),

                compatibility_score INTEGER NOT NULL
                    CHECK (compatibility_score BETWEEN 0 AND 100),

                status TEXT NOT NULL DEFAULT 'Recommended'
                    CHECK (
                        status IN (
                            'Recommended',
                            'Approved',
                            'Rejected',
                            'Expired'
                        )
                    ),

                reviewed_by INTEGER,

                review_reason TEXT,

                created_at TEXT DEFAULT CURRENT_TIMESTAMP,

                reviewed_at TEXT,

                FOREIGN KEY (case_id)
                    REFERENCES recovery_cases(case_id),

                FOREIGN KEY (agent_id)
                    REFERENCES agents(agent_id),

                FOREIGN KEY (reviewed_by)
                    REFERENCES users(user_id),

                UNIQUE (run_id, case_id)

            );


            CREATE TABLE IF NOT EXISTS assignments (

                assignment_id INTEGER
                    PRIMARY KEY AUTOINCREMENT,

                recommendation_id INTEGER UNIQUE,

                case_id TEXT NOT NULL,

                agent_id TEXT NOT NULL,

                assigned_by INTEGER NOT NULL,

                assignment_status TEXT NOT NULL DEFAULT 'Active'
                    CHECK (
                        assignment_status IN (
                            'Active',
                            'Completed',
                            'Cancelled',
                            'Reassigned'
                        )
                    ),

                assigned_at TEXT DEFAULT CURRENT_TIMESTAMP,

                completed_at TEXT,

                FOREIGN KEY (recommendation_id)
                    REFERENCES recommendations(recommendation_id),

                FOREIGN KEY (case_id)
                    REFERENCES recovery_cases(case_id),

                FOREIGN KEY (agent_id)
                    REFERENCES agents(agent_id),

                FOREIGN KEY (assigned_by)
                    REFERENCES users(user_id)

            );


            CREATE TABLE IF NOT EXISTS audit_logs (

                log_id INTEGER PRIMARY KEY AUTOINCREMENT,

                user_id INTEGER,

                action TEXT NOT NULL,

                entity_type TEXT,

                entity_id TEXT,

                description TEXT,

                created_at TEXT DEFAULT CURRENT_TIMESTAMP,

                FOREIGN KEY (user_id)
                    REFERENCES users(user_id)

            );


            CREATE TABLE IF NOT EXISTS settings (

                setting_key TEXT PRIMARY KEY,

                setting_value TEXT NOT NULL,

                description TEXT,

                updated_at TEXT DEFAULT CURRENT_TIMESTAMP

            );


            CREATE UNIQUE INDEX IF NOT EXISTS
                unique_active_assignment

            ON assignments(case_id)

            WHERE assignment_status = 'Active';


            CREATE INDEX IF NOT EXISTS
                idx_cases_status

            ON recovery_cases(case_status);


            CREATE INDEX IF NOT EXISTS
                idx_cases_priority

            ON recovery_cases(priority_score);


            CREATE INDEX IF NOT EXISTS
                idx_agents_region

            ON agents(region);


            CREATE INDEX IF NOT EXISTS
                idx_assignments_agent

            ON assignments(agent_id, assignment_status);


            CREATE INDEX IF NOT EXISTS
                idx_recommendations_status

            ON recommendations(status);

            """)

        print("Database initialized successfully.")

def initialize_settings():

    default_settings = [

        (
            "model_weight",
            "0.50",
            "Weight assigned to model ranking"
        ),

        (
            "balance_weight",
            "0.30",
            "Weight assigned to outstanding balance"
        ),

        (
            "urgency_weight",
            "0.20",
            "Weight assigned to follow-up urgency"
        ),

        (
            "high_priority_threshold",
            "70",
            "Minimum score for high priority"
        ),

        (
            "medium_priority_threshold",
            "40",
            "Minimum score for medium priority"
        ),

        (
            "balance_reference",
            "100000",
            "Reference outstanding balance"
        ),

        (
            "urgency_reference",
            "90",
            "Reference days since last contact"
        )

    ]

    with database_session() as conn:

        conn.executemany("""

            INSERT OR IGNORE INTO settings (

                setting_key,

                setting_value,

                description

            )

            VALUES (?, ?, ?)

        """, default_settings)

    print("Default settings initialized successfully.")

def add_audit_log(
    conn,
    action,
    user_id=None,
    entity_type=None,
    entity_id=None,
    description=None
):

    conn.execute("""

        INSERT INTO audit_logs (

            user_id,

            action,

            entity_type,

            entity_id,

            description

        )

        VALUES (?, ?, ?, ?, ?)

    """, (

        user_id,

        action,

        entity_type,

        entity_id,

        description

    ))
def verify_database():

    with database_session() as conn:

        tables = conn.execute("""

            SELECT name

            FROM sqlite_master

            WHERE type = 'table'

            AND name NOT LIKE 'sqlite_%'

            ORDER BY name

        """).fetchall()

        print("\nDatabase location:")

        print(DB_PATH)

        print("\nDatabase tables:")

        for table in tables:

            print("-", table["name"])

        settings_count = conn.execute("""

            SELECT COUNT(*)

            FROM settings

        """).fetchone()[0]

        print("\nTotal settings:", settings_count)

        integrity = conn.execute(

            "PRAGMA integrity_check"

        ).fetchone()[0]

        print("Database integrity:", integrity)

        foreign_key_errors = conn.execute(

            "PRAGMA foreign_key_check"

        ).fetchall()

        print(
            "Foreign key violations:",
            len(foreign_key_errors)
        )
if __name__ == "__main__":

    initialize_database()

    initialize_settings()

    verify_database()
