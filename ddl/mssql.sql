-- Target for output/income_statement.csv (UTF-8, with a few RFC4180-quoted
-- fields where a label contains a comma, e.g. "Depreciation, amortisation...").
--
-- On Windows, CODEPAGE = '65001' reads the UTF-8 file directly:
--   BULK INSERT dbo.income_statement FROM 'C:\path\output\income_statement.csv'
--   WITH (FORMAT = 'CSV', FIRSTROW = 2, CODEPAGE = '65001', FIELDTERMINATOR = ',', ROWTERMINATOR = '0x0a');
--
-- On SQL Server for Linux, CODEPAGE is rejected ("not supported on the
-- 'Linux' platform") and BULK INSERT otherwise mis-decodes UTF-8 (Danish
-- æøå become mojibake) — convert to UTF-16LE with a BOM first and load
-- as widechar instead (verified end to end against SQL Server 2022 on
-- Linux):
--   iconv -f UTF-8 -t UTF-16LE output/income_statement.csv > /tmp/income_statement_utf16.csv
--   printf '\xff\xfe' | cat - /tmp/income_statement_utf16.csv > /tmp/income_statement_utf16_bom.csv
--   BULK INSERT dbo.income_statement FROM '/tmp/income_statement_utf16_bom.csv'
--   WITH (FORMAT = 'CSV', FIRSTROW = 2, FIELDTERMINATOR = ',', ROWTERMINATOR = '0x0a00', DATAFILETYPE = 'widechar');

IF OBJECT_ID('dbo.income_statement', 'U') IS NULL
CREATE TABLE dbo.income_statement (
    club                NVARCHAR(100)   NOT NULL,
    club_display_name   NVARCHAR(200)   NOT NULL,
    cvr                 NVARCHAR(50)    NULL,
    fiscal_year         INT             NOT NULL,
    period_start        DATE            NULL,  -- NULL for balance-sheet ("instant") rows
    period_end          DATE            NOT NULL,
    category            NVARCHAR(20)    NOT NULL, -- 'income_statement' | 'balance_sheet' | 'cash_flow' | 'employees'
    item_code           NVARCHAR(64)    NOT NULL,
    item_label_da       NVARCHAR(200)   NOT NULL,
    item_label_en       NVARCHAR(200)   NOT NULL,
    unit_type           NVARCHAR(20)    NOT NULL,
    value               DECIMAL(20, 2)  NOT NULL,
    currency_or_unit    NVARCHAR(20)    NULL,
    consolidation_scope NVARCHAR(20)    NOT NULL, -- 'consolidated' | 'parent_only' (see README)
    source_file         NVARCHAR(300)   NOT NULL, -- which xbrl/<club>/ filename this fact was taken from
    -- UNIQUE, not PRIMARY KEY: a PRIMARY KEY would force period_start to
    -- NOT NULL (it's legitimately NULL for balance-sheet "instant" rows).
    -- period_start has to be part of the key at all because a club can
    -- have two distinct real periods ending on the same date - e.g. FC
    -- Roskilde changed fiscal year via an 18-month transition period
    -- (2014-07-01 to 2015-12-31), and a later filing's comparative
    -- column for "just 2015" (2015-01-01 to 2015-12-31) ends on that
    -- same date - (club, period_end, item_code) alone isn't unique there.
    CONSTRAINT uq_income_statement UNIQUE (club, period_start, period_end, item_code)
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_income_statement_club_year')
    CREATE INDEX ix_income_statement_club_year ON dbo.income_statement (club, fiscal_year);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_income_statement_item_code')
    CREATE INDEX ix_income_statement_item_code ON dbo.income_statement (item_code);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_income_statement_category')
    CREATE INDEX ix_income_statement_category ON dbo.income_statement (category);
GO


-- =============================================================================
-- Kimball star schema (schema "mart") built from dbo.income_statement.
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
-- account) - identical to one row of dbo.income_statement.
-- =============================================================================

IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = 'mart')
    EXEC('CREATE SCHEMA mart');
GO

-- Surrogate keys are plain (non-IDENTITY) integers, assigned explicitly
-- via ROW_NUMBER() in build_kimball_star() below - not IDENTITY columns.
-- SQL Server does not guarantee IDENTITY values are assigned in the
-- order of an INSERT...SELECT's ORDER BY (particularly under a parallel
-- plan), so a rebuild could otherwise silently reassign e.g. account_key
-- for 'staff_costs_total' to a different number every time (verified:
-- it did, 34 then 35, across two consecutive rebuilds of identical
-- data). ROW_NUMBER() is deterministic by the SQL standard regardless
-- of execution plan, so this is used on all three DB targets, not just
-- this one.
IF OBJECT_ID('mart.dim_club', 'U') IS NULL
CREATE TABLE mart.dim_club (
    club_key    INT NOT NULL PRIMARY KEY,
    club_code   NVARCHAR(100) NOT NULL UNIQUE,  -- = income_statement.club
    club_name   NVARCHAR(200) NOT NULL,
    cvr         NVARCHAR(50) NULL
);
GO

IF OBJECT_ID('mart.dim_time', 'U') IS NULL
CREATE TABLE mart.dim_time (
    time_key            INT NOT NULL PRIMARY KEY,
    period_start        DATE NULL,      -- NULL for instant (balance-sheet) periods
    period_end          DATE NOT NULL,
    fiscal_year         INT NOT NULL,
    period_type         NVARCHAR(10) NOT NULL,  -- 'instant' | 'duration'
    period_length_days  INT NULL        -- NULL for instant periods
);
GO

IF OBJECT_ID('mart.dim_account', 'U') IS NULL
CREATE TABLE mart.dim_account (
    account_key     INT NOT NULL PRIMARY KEY,
    item_code       NVARCHAR(64) NOT NULL UNIQUE,  -- = income_statement.item_code
    item_label_da   NVARCHAR(200) NOT NULL,
    item_label_en   NVARCHAR(200) NOT NULL,
    category        NVARCHAR(20) NOT NULL,  -- 'income_statement' | 'balance_sheet' | 'cash_flow' | 'employees'
    unit_type       NVARCHAR(20) NOT NULL   -- 'monetary' | 'count'
);
GO

IF OBJECT_ID('mart.fact_financials', 'U') IS NULL
CREATE TABLE mart.fact_financials (
    club_key            INT NOT NULL REFERENCES mart.dim_club(club_key),
    time_key            INT NOT NULL REFERENCES mart.dim_time(time_key),
    account_key         INT NOT NULL REFERENCES mart.dim_account(account_key),
    amount              DECIMAL(20, 2) NOT NULL,
    currency_or_unit    NVARCHAR(20) NULL,
    consolidation_scope NVARCHAR(20) NOT NULL, -- 'consolidated' | 'parent_only' (see README)
    CONSTRAINT pk_fact_financials PRIMARY KEY (club_key, time_key, account_key)
);
GO

IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_fact_financials_time')
    CREATE INDEX ix_fact_financials_time ON mart.fact_financials (time_key);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'ix_fact_financials_account')
    CREATE INDEX ix_fact_financials_account ON mart.fact_financials (account_key);
GO

-- Rebuilds the star schema from dbo.income_statement. Safe to re-run
-- any time (e.g. after reloading income_statement) - it fully clears
-- and reloads the mart tables rather than doing an incremental upsert,
-- to match how income_statement itself is always a full reload.
CREATE OR ALTER PROCEDURE mart.build_kimball_star
AS
BEGIN
    SET NOCOUNT ON;

    DELETE FROM mart.fact_financials;
    DELETE FROM mart.dim_club;
    DELETE FROM mart.dim_time;
    DELETE FROM mart.dim_account;

    INSERT INTO mart.dim_club (club_key, club_code, club_name, cvr)
    SELECT ROW_NUMBER() OVER (ORDER BY club), club, club_name, cvr
    FROM (
        SELECT club, MAX(club_display_name) AS club_name, MAX(cvr) AS cvr
        FROM dbo.income_statement
        GROUP BY club
    ) d;

    INSERT INTO mart.dim_time (time_key, period_start, period_end, fiscal_year, period_type, period_length_days)
    SELECT ROW_NUMBER() OVER (ORDER BY period_end, period_start),
        period_start, period_end, fiscal_year, period_type, period_length_days
    FROM (
        SELECT DISTINCT
            period_start,
            period_end,
            fiscal_year,
            CASE WHEN period_start IS NULL THEN 'instant' ELSE 'duration' END AS period_type,
            CASE WHEN period_start IS NULL THEN NULL ELSE DATEDIFF(day, period_start, period_end) END AS period_length_days
        FROM dbo.income_statement
    ) d;

    INSERT INTO mart.dim_account (account_key, item_code, item_label_da, item_label_en, category, unit_type)
    SELECT ROW_NUMBER() OVER (ORDER BY item_code),
        item_code, item_label_da, item_label_en, category, unit_type
    FROM (
        SELECT DISTINCT item_code, item_label_da, item_label_en, category, unit_type
        FROM dbo.income_statement
    ) d;

    INSERT INTO mart.fact_financials (club_key, time_key, account_key, amount, currency_or_unit, consolidation_scope)
    SELECT c.club_key, t.time_key, a.account_key, s.value, s.currency_or_unit, s.consolidation_scope
    FROM dbo.income_statement s
    JOIN mart.dim_club c ON c.club_code = s.club
    JOIN mart.dim_time t ON t.period_end = s.period_end
        AND (t.period_start = s.period_start OR (t.period_start IS NULL AND s.period_start IS NULL))
    JOIN mart.dim_account a ON a.item_code = s.item_code;
END;
GO

-- EXEC mart.build_kimball_star;
