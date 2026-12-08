-- Target for output/income_statement.csv (UTF-8; the DEL format's default
-- column/character delimiters already match the CSV's comma/double-quote,
-- so no COLDEL/CHARDEL modifiers are needed - just the UTF-8 codepage).
-- Load with (verified against Db2 12.1 LUW):
--   IMPORT FROM 'output/income_statement.csv' OF DEL MODIFIED BY CODEPAGE=1208
--   SKIPCOUNT 1 INSERT INTO income_statement;
--
-- This whole file uses "@" as the statement terminator instead of ";",
-- since the stored procedure body below needs ";" internally between its
-- own statements - run it with:
--   db2 -td@ -f ddl/db2.sql

CREATE TABLE IF NOT EXISTS income_statement (
    club                VARCHAR(100)   NOT NULL,
    club_display_name   VARCHAR(200)   NOT NULL,
    cvr                 VARCHAR(50),
    fiscal_year         INTEGER        NOT NULL,
    period_start        DATE,                     -- NULL for balance-sheet ("instant") rows
    period_end          DATE           NOT NULL,
    category            VARCHAR(20)    NOT NULL,   -- 'income_statement' | 'balance_sheet' | 'cash_flow' | 'employees'
    item_code           VARCHAR(64)    NOT NULL,
    item_label_da       VARCHAR(200)   NOT NULL,
    item_label_en       VARCHAR(200)   NOT NULL,
    unit_type           VARCHAR(20)    NOT NULL,
    value               DECIMAL(20, 2) NOT NULL,
    currency_or_unit    VARCHAR(20),
    consolidation_scope VARCHAR(20)    NOT NULL, -- 'consolidated' | 'parent_only' (see README)
    source_file         VARCHAR(300)   NOT NULL -- which xbrl/<club>/ filename this fact was taken from
)@

-- A unique KEY CONSTRAINT (the Postgres/SQL Server approach - see those
-- two files) is rejected outright by Db2 if any participating column is
-- nullable: "SQL0542N ... cannot be a column of a primary key or unique
-- key constraint because it can contain null values" - and since the
-- CREATE TABLE above is one statement, that error means the table never
-- gets created at all, and every statement below fails with "name is
-- undefined" (verified live against a real Db2 12.1 container; this is
-- exactly the failure this comment is here to prevent next time).
-- A plain UNIQUE INDEX has no such restriction and is enforced the same
-- way: period_start is legitimately NULL for balance-sheet ("instant")
-- rows, and period_start has to be part of the key at all because a club
-- can have two distinct real periods ending on the same date - e.g. FC
-- Roskilde changed fiscal year via an 18-month transition period
-- (2014-07-01 to 2015-12-31), and a later filing's comparative column
-- for "just 2015" (2015-01-01 to 2015-12-31) ends on that same date -
-- (club, period_end, item_code) alone isn't unique there. Verified live
-- that this still rejects true duplicates (including two NULL-period_start
-- rows that are identical in every other column) while allowing distinct
-- rows that merely share a NULL period_start.
--
-- Db2 has no "CREATE INDEX IF NOT EXISTS"; re-running against an existing
-- matching index just raises SQL0605W (a warning, SQLSTATE 01550) and
-- continues, so these are safe to re-run as plain statements.
CREATE UNIQUE INDEX uq_income_statement ON income_statement (club, period_start, period_end, item_code)@
CREATE INDEX ix_income_statement_club_year ON income_statement (club, fiscal_year)@
CREATE INDEX ix_income_statement_item_code ON income_statement (item_code)@
CREATE INDEX ix_income_statement_category ON income_statement (category)@


-- =============================================================================
-- Kimball star schema (schema "mart") built from income_statement.
--
-- Two dimensions were requested (club, time) but a third is added: an
-- Account dimension (dim_account) holding the line item (revenue, wages,
-- cash, ...), its labels and its statement category. This is not a
-- deviation from Kimball but the standard pattern for financial-
-- statement/general-ledger fact tables (see Kimball's own "General
-- Ledger" case study: Account + Organization + Period dimensions, one
-- Amount fact) - without it, either every line item needs its own named
-- column in the fact table (breaks whenever a new line item is added,
-- and most cells are NULL for any given row/category), or line items
-- can't be sliced/selected at all. With dim_account, "run a report on
-- wages" is just `WHERE item_code = 'wages_and_salaries'`, and adding a
-- new canonical line item later (see taxonomy_map.py) needs no schema
-- change here.
--
-- The cash flow statement fits in exactly the same way as the income
-- statement (both are "duration" facts) - there's no real difficulty
-- once line items live in their own dimension; the only genuine
-- wrinkle is that balance-sheet facts are "instant" (a snapshot date)
-- rather than "duration" (a date range), which dim_time.period_type
-- captures explicitly.
--
-- Grain of fact_financials: one row per (club, reporting period,
-- account) - identical to one row of income_statement.
-- =============================================================================

-- Db2 has no "CREATE SCHEMA IF NOT EXISTS"; a plain re-run raises a hard
-- error (SQL0601N, SQLSTATE 42710), so it's wrapped to tolerate that.
BEGIN
    DECLARE CONTINUE HANDLER FOR SQLSTATE '42710' BEGIN END;
    EXECUTE IMMEDIATE 'CREATE SCHEMA mart';
END@

-- Surrogate keys are plain (non-IDENTITY) integers, assigned explicitly
-- via ROW_NUMBER() in build_kimball_star() below - not IDENTITY columns.
-- A DELETE + reinsert cycle doesn't reset an IDENTITY sequence, and more
-- importantly no database's optimizer *guarantees* IDENTITY values are
-- assigned in an INSERT...SELECT's ORDER BY sequence (confirmed on SQL
-- Server: account_key for 'staff_costs_total' silently changed, 34 then
-- 35, across two rebuilds of identical data using that approach) - so a
-- rebuild could otherwise reassign every key on every run. ROW_NUMBER()
-- is deterministic by the SQL standard regardless of execution plan, so
-- it's used on all three DB targets here, not just the one that showed
-- the problem.
CREATE TABLE IF NOT EXISTS mart.dim_club (
    club_key    INTEGER NOT NULL PRIMARY KEY,
    club_code   VARCHAR(100) NOT NULL UNIQUE,  -- = income_statement.club
    club_name   VARCHAR(200) NOT NULL,
    cvr         VARCHAR(50)
)@

CREATE TABLE IF NOT EXISTS mart.dim_time (
    time_key            INTEGER NOT NULL PRIMARY KEY,
    period_start        DATE,           -- NULL for instant (balance-sheet) periods
    period_end          DATE NOT NULL,
    fiscal_year         INTEGER NOT NULL,
    period_type         VARCHAR(10) NOT NULL,  -- 'instant' | 'duration'
    period_length_days  INTEGER         -- NULL for instant periods
)@

CREATE TABLE IF NOT EXISTS mart.dim_account (
    account_key     INTEGER NOT NULL PRIMARY KEY,
    item_code       VARCHAR(64) NOT NULL UNIQUE,  -- = income_statement.item_code
    item_label_da   VARCHAR(200) NOT NULL,
    item_label_en   VARCHAR(200) NOT NULL,
    category        VARCHAR(20) NOT NULL,  -- 'income_statement' | 'balance_sheet' | 'cash_flow' | 'employees'
    unit_type       VARCHAR(20) NOT NULL   -- 'monetary' | 'count'
)@

CREATE TABLE IF NOT EXISTS mart.fact_financials (
    club_key            INTEGER NOT NULL REFERENCES mart.dim_club(club_key),
    time_key            INTEGER NOT NULL REFERENCES mart.dim_time(time_key),
    account_key         INTEGER NOT NULL REFERENCES mart.dim_account(account_key),
    amount              DECIMAL(20, 2) NOT NULL,
    currency_or_unit    VARCHAR(20),
    consolidation_scope VARCHAR(20) NOT NULL, -- 'consolidated' | 'parent_only' (see README)
    PRIMARY KEY (club_key, time_key, account_key)
)@

CREATE INDEX ix_fact_financials_time ON mart.fact_financials (time_key)@
CREATE INDEX ix_fact_financials_account ON mart.fact_financials (account_key)@

-- Rebuilds the star schema from income_statement. Safe to re-run any
-- time (e.g. after reloading income_statement) - it fully clears and
-- reloads the mart tables rather than doing an incremental upsert, to
-- match how income_statement itself is always a full reload.
CREATE OR REPLACE PROCEDURE mart.build_kimball_star()
LANGUAGE SQL
BEGIN
    DELETE FROM mart.fact_financials;
    DELETE FROM mart.dim_club;
    DELETE FROM mart.dim_time;
    DELETE FROM mart.dim_account;

    INSERT INTO mart.dim_club (club_key, club_code, club_name, cvr)
    SELECT ROW_NUMBER() OVER (ORDER BY club), club, club_name, cvr
    FROM (
        SELECT club, MAX(club_display_name) AS club_name, MAX(cvr) AS cvr
        FROM income_statement
        GROUP BY club
    ) AS d;

    INSERT INTO mart.dim_time (time_key, period_start, period_end, fiscal_year, period_type, period_length_days)
    SELECT ROW_NUMBER() OVER (ORDER BY period_end, period_start),
        period_start, period_end, fiscal_year, period_type, period_length_days
    FROM (
        SELECT DISTINCT
            period_start,
            period_end,
            fiscal_year,
            CASE WHEN period_start IS NULL THEN 'instant' ELSE 'duration' END AS period_type,
            CASE WHEN period_start IS NULL THEN NULL ELSE DAYS(period_end) - DAYS(period_start) END AS period_length_days
        FROM income_statement
    ) AS d;

    INSERT INTO mart.dim_account (account_key, item_code, item_label_da, item_label_en, category, unit_type)
    SELECT ROW_NUMBER() OVER (ORDER BY item_code),
        item_code, item_label_da, item_label_en, category, unit_type
    FROM (
        SELECT DISTINCT item_code, item_label_da, item_label_en, category, unit_type
        FROM income_statement
    ) AS d;

    INSERT INTO mart.fact_financials (club_key, time_key, account_key, amount, currency_or_unit, consolidation_scope)
    SELECT c.club_key, t.time_key, a.account_key, s.value, s.currency_or_unit, s.consolidation_scope
    FROM income_statement s
    JOIN mart.dim_club c ON c.club_code = s.club
    JOIN mart.dim_time t ON t.period_end = s.period_end
        AND (t.period_start = s.period_start OR (t.period_start IS NULL AND s.period_start IS NULL))
    JOIN mart.dim_account a ON a.item_code = s.item_code;
END@

-- CALL mart.build_kimball_star()@
