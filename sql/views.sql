-- The base views over the CSV files (spec 6.2).
-- `db.connect` sets `file_search_path` to `<data_root>/Invoicing` first.
-- `db.connect` replaces the mark in `time_entries` with the list of the real
-- year files (`time/YYYY.csv` only). So a conflict copy of a sync tool is never
-- read. All column types are explicit. `union_by_name` makes DuckDB read each
-- year file separately. Without it, DuckDB drops rows with no error when the
-- files have different line endings (LF and CRLF).

CREATE OR REPLACE VIEW rates AS
SELECT * FROM read_csv('rates.csv', header=true,
  columns={'client':'VARCHAR','effective_from':'DATE','hourly_rate':'DECIMAL(10,2)'});

CREATE OR REPLACE VIEW time_entries AS
SELECT * FROM read_csv({time_files}, header=true, union_by_name=true,
  columns={'id':'VARCHAR','date':'DATE','client':'VARCHAR','hours':'DECIMAL(6,2)',
           'description':'VARCHAR','invoice_id':'VARCHAR'});

CREATE OR REPLACE VIEW invoices AS
SELECT * FROM read_csv('invoices.csv', header=true,
  columns={'invoice_id':'VARCHAR','client':'VARCHAR','number':'INTEGER','invoice_date':'DATE',
           'period_start':'DATE','period_end':'DATE','hours':'DECIMAL(8,2)','rate':'DECIMAL(10,2)',
           'amount':'DECIMAL(12,2)','pdf_path':'VARCHAR','sent_date':'DATE','paid_date':'DATE',
           'status':'VARCHAR','source':'VARCHAR'});

CREATE OR REPLACE VIEW pay_periods AS
SELECT * FROM read_csv('pay_periods.csv', header=true,
  columns={'period_start':'DATE','period_end':'DATE','pay_date':'DATE'});

CREATE OR REPLACE VIEW priced_entries AS
SELECT t.*, r.hourly_rate, t.hours * r.hourly_rate AS amount
FROM time_entries t
ASOF LEFT JOIN rates r ON t.client = r.client AND t.date >= r.effective_from;
