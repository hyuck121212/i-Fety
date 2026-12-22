CREATE TABLE users(
  id INTEGER PRIMARY KEY, login TEXT UNIQUE NOT NULL, role TEXT NOT NULL CHECK(role IN('student','parent','school')),
  name TEXT NOT NULL, school_id INTEGER NOT NULL, pw_salt BLOB NOT NULL, pw_hash BLOB NOT NULL);
CREATE TABLE auth_sessions(
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  csrf TEXT NOT NULL, expires_at REAL NOT NULL);
CREATE TABLE links(
  parent_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created_at REAL NOT NULL, PRIMARY KEY(parent_id, student_id));
CREATE TABLE link_codes(
  code_hash TEXT PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at REAL NOT NULL, used_at REAL);
CREATE TABLE trips(
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  destination TEXT NOT NULL, route_kind TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN('active','arrived','cancelled')),
  step INTEGER NOT NULL DEFAULT 0, started_at REAL NOT NULL, last_checkin_at REAL, ended_at REAL);
CREATE UNIQUE INDEX one_active_trip ON trips(student_id) WHERE status='active';
CREATE TABLE shares(
  student_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  granted_at REAL NOT NULL, expires_at REAL NOT NULL);
CREATE TABLE sos(
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  idem_key TEXT NOT NULL, reason TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN('open','acknowledged','resolved','cancelled')),
  created_at REAL NOT NULL, closed_at REAL, resolution TEXT, UNIQUE(student_id, idem_key));
CREATE TABLE receipts(
  sos_id INTEGER NOT NULL REFERENCES sos(id) ON DELETE CASCADE, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  delivered_at REAL, acked_at REAL, reply TEXT, PRIMARY KEY(sos_id, user_id));
CREATE TABLE events(
  id INTEGER PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, at REAL NOT NULL, actor_role TEXT NOT NULL, detail TEXT);
CREATE INDEX ix_events ON events(student_id, at);
CREATE TABLE patrols(
  id INTEGER PRIMARY KEY, school_id INTEGER NOT NULL, edge_id TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN('planned','done')),
  note TEXT, created_at REAL NOT NULL, done_at REAL);
