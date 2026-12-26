CREATE TABLE IF NOT EXISTS users(id serial PRIMARY KEY, email text UNIQUE NOT NULL, pw text NOT NULL, name text NOT NULL, role text NOT NULL DEFAULT 'fan' CHECK(role IN ('fan','admin')));
CREATE TABLE IF NOT EXISTS matches(id text PRIMARY KEY, name text, last_seq int NOT NULL DEFAULT 0, state jsonb NOT NULL);
CREATE TABLE IF NOT EXISTS balls(match_id text REFERENCES matches, seq int, innings int, over_no int, data jsonb NOT NULL, PRIMARY KEY(match_id,seq));
CREATE INDEX IF NOT EXISTS balls_over ON balls(match_id,innings,over_no);
CREATE TABLE IF NOT EXISTS predictions(user_id int REFERENCES users, match_id text REFERENCES matches, innings int, over_no int, bucket text, points int, PRIMARY KEY(user_id,match_id,innings,over_no));
CREATE TABLE IF NOT EXISTS chat(id bigserial PRIMARY KEY, match_id text, user_id int REFERENCES users, text text, ok boolean DEFAULT false, at timestamptz DEFAULT clock_timestamp());
CREATE INDEX IF NOT EXISTS chat_rate ON chat(user_id,match_id,at);
