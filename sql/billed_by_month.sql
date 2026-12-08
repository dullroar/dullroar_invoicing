-- Hours and amounts of the final invoices, for each month and client.
SELECT strftime(invoice_date, '%Y-%m') AS month,
       client,
       count(*) AS invoices,
       sum(hours) AS hours,
       sum(amount) AS amount
FROM invoices
WHERE status = 'final'
GROUP BY ALL
ORDER BY month, client;
