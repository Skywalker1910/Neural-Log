-- Study plans: what to study each week, from a start date to an end date.
--
-- A plan is to Learning what a routine is to Training - the intention, kept
-- next to the record. The record stays learning_sessions; a plan never counts
-- as study by itself. Each item names a learning_topics row, so a session
-- logged against the topic is visible as progress on the plan, and the topic
-- shows up in the ordinary session picker without the plan being open.
--
-- pace is chosen from the timeline, not by the person:
--   thorough - enough hours to cover the subject properly, with practice and
--              review weeks;
--   crash    - too few hours for that, so only the highest-yield topics;
--   exam     - a fixed date: learn first, then revision rounds that end in
--              mock tests.
CREATE TABLE IF NOT EXISTS study_plans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    area_id INTEGER,
    title TEXT NOT NULL,
    subject TEXT NOT NULL,
    goal TEXT,
    level TEXT,
    pace TEXT NOT NULL DEFAULT 'thorough',
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    hours_per_week REAL NOT NULL,
    -- active | done | archived. Archived rather than deleted: sessions logged
    -- against its topics are history either way.
    status TEXT NOT NULL DEFAULT 'active',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users (id),
    FOREIGN KEY (area_id) REFERENCES learning_areas (id)
);

CREATE INDEX IF NOT EXISTS idx_study_plans_user ON study_plans (user_id, status);

-- user_id is repeated here so undo and the ownership checks can treat an item
-- like any other row the person owns, without a join through the plan.
CREATE TABLE IF NOT EXISTS study_plan_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    plan_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    week INTEGER NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    topic_id INTEGER,
    title TEXT NOT NULL,
    detail TEXT,
    -- learn | practice | revise | mock
    kind TEXT NOT NULL DEFAULT 'learn',
    minutes INTEGER NOT NULL DEFAULT 60,
    done_at TIMESTAMP,
    FOREIGN KEY (plan_id) REFERENCES study_plans (id),
    FOREIGN KEY (user_id) REFERENCES users (id),
    FOREIGN KEY (topic_id) REFERENCES learning_topics (id)
);

CREATE INDEX IF NOT EXISTS idx_study_plan_items_plan ON study_plan_items (plan_id, week, position);

-- Suggestions other than recipes (study plans, quizzes) record what they
-- became here. saved_recipe_id stays for recipes: 028 is already live.
ALTER TABLE ai_suggestions ADD COLUMN saved_id INTEGER;
