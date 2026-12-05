-- 活动票务与报名系统数据库结构（SQLite 3）
-- 依据 docs/lab3/SPEC.md §4.1，所有时间均为 UTC ISO 8601 秒级字符串。

PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  username      TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  display_name  TEXT NOT NULL,
  phone         TEXT,
  created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS roles (
  id   INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS user_roles (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, role_id)
);

CREATE TABLE IF NOT EXISTS events (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  organizer_id  INTEGER NOT NULL REFERENCES users(id),
  title         TEXT NOT NULL,
  type          TEXT NOT NULL,
  city          TEXT NOT NULL,
  venue         TEXT NOT NULL,
  description   TEXT NOT NULL DEFAULT '',
  cover_color   TEXT NOT NULL DEFAULT '#1d4ed8',
  promo_paid    INTEGER NOT NULL DEFAULT 0,
  status        TEXT NOT NULL,
  reject_reason TEXT,
  submitted_at  TEXT,
  approved_by   INTEGER REFERENCES users(id),
  approved_at   TEXT,
  created_at    TEXT NOT NULL,
  updated_at    TEXT NOT NULL,
  version       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS sessions (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  event_id        INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  name            TEXT NOT NULL,
  start_time      TEXT NOT NULL,
  end_time        TEXT NOT NULL,
  checkin_start   TEXT NOT NULL,
  checkin_end     TEXT NOT NULL,
  signup_deadline TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ticket_types (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  session_id  INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  name        TEXT NOT NULL,
  price_cents INTEGER NOT NULL DEFAULT 0,
  quota       INTEGER NOT NULL,
  reserved    INTEGER NOT NULL DEFAULT 0,
  CHECK (quota > 0),
  CHECK (reserved >= 0 AND reserved <= quota)
);

CREATE TABLE IF NOT EXISTS registrations (
  id               INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id          INTEGER NOT NULL REFERENCES users(id),
  event_id         INTEGER NOT NULL REFERENCES events(id),
  session_id       INTEGER NOT NULL REFERENCES sessions(id),
  ticket_type_id   INTEGER NOT NULL REFERENCES ticket_types(id),
  status           TEXT NOT NULL,
  idempotency_key  TEXT NOT NULL UNIQUE,
  created_at       TEXT NOT NULL,
  expires_at       TEXT,
  confirmed_at     TEXT,
  cancelled_at     TEXT,
  cancel_reason    TEXT,
  version          INTEGER NOT NULL DEFAULT 0
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_reg_active
  ON registrations(user_id, session_id)
  WHERE status IN ('PENDING', 'CONFIRMED', 'CHECKED_IN');
CREATE INDEX IF NOT EXISTS ix_reg_user ON registrations(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_reg_event ON registrations(event_id, status);

CREATE TABLE IF NOT EXISTS tickets (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  registration_id INTEGER NOT NULL UNIQUE REFERENCES registrations(id),
  ticket_no       TEXT NOT NULL UNIQUE,
  qr_token        TEXT NOT NULL UNIQUE,
  status          TEXT NOT NULL,
  issued_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS waitlist (
  id                       INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id                  INTEGER NOT NULL REFERENCES users(id),
  event_id                 INTEGER NOT NULL REFERENCES events(id),
  session_id               INTEGER NOT NULL REFERENCES sessions(id),
  ticket_type_id           INTEGER NOT NULL REFERENCES ticket_types(id),
  status                   TEXT NOT NULL,
  joined_at                TEXT NOT NULL,
  promoted_registration_id INTEGER REFERENCES registrations(id),
  cancelled_at             TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS ux_wait_active
  ON waitlist(user_id, ticket_type_id) WHERE status = 'WAITING';
CREATE INDEX IF NOT EXISTS ix_wait_queue
  ON waitlist(ticket_type_id, status, joined_at);

CREATE TABLE IF NOT EXISTS checkins (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  ticket_id       INTEGER NOT NULL UNIQUE REFERENCES tickets(id),
  registration_id INTEGER NOT NULL REFERENCES registrations(id),
  operator_id     INTEGER NOT NULL REFERENCES users(id),
  session_id      INTEGER NOT NULL REFERENCES sessions(id),
  checked_at      TEXT NOT NULL,
  result          TEXT NOT NULL,
  note            TEXT
);

CREATE TABLE IF NOT EXISTS checkin_assignments (
  user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  session_id INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
  PRIMARY KEY (user_id, session_id)
);

CREATE TABLE IF NOT EXISTS operation_logs (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  actor_id      INTEGER REFERENCES users(id),
  actor_role    TEXT NOT NULL,
  object_type   TEXT NOT NULL,
  object_id     INTEGER,
  action        TEXT NOT NULL,
  before_status TEXT,
  after_status  TEXT,
  result        TEXT NOT NULL,
  detail        TEXT,
  request_id    TEXT,
  ip            TEXT,
  created_at    TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS ix_log_created ON operation_logs(created_at DESC);
CREATE INDEX IF NOT EXISTS ix_log_actor ON operation_logs(actor_id, created_at DESC);
