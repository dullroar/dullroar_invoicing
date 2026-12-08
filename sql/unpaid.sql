-- Final invoices that are not paid.
SELECT client, number, invoice_date, period_start, period_end, hours, amount, sent_date, invoice_id
FROM invoices
WHERE status = 'final' AND paid_date IS NULL
ORDER BY invoice_date, client, number;
