-- Total hours and amounts of the time entries, for each client and year.
SELECT client,
       year(date) AS year,
       count(*) AS entries,
       sum(hours) AS hours,
       sum(amount) AS amount
FROM priced_entries
GROUP BY ALL
ORDER BY client, year;
