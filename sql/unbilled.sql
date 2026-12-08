-- Time entries that are not on an invoice, with the rate and the amount.
SELECT date, client, hours, hourly_rate, amount, description, id
FROM priced_entries
WHERE coalesce(invoice_id, '') = ''
ORDER BY client, date, id;
