-- 每个市场以训练期独立发票数排序；同分使用市场名作稳定排序。
CREATE TEMP TABLE markets AS
SELECT Country AS market
FROM sales
WHERE week < :validation_start
GROUP BY Country
ORDER BY COUNT(DISTINCT InvoiceNo) DESC, Country
LIMIT 4;

-- 在上述市场中选交易频繁的 10 个 SKU，大单的数量不会抬高排名。
CREATE TEMP TABLE products AS
SELECT s.StockCode AS sku
FROM sales s JOIN markets m ON s.Country = m.market
WHERE s.week < :validation_start
GROUP BY s.StockCode
ORDER BY COUNT(DISTINCT s.InvoiceNo) DESC, s.StockCode
LIMIT 10;

CREATE TEMP VIEW demand AS
SELECT s.week, p.sku, m.market, SUM(s.Quantity) AS units
FROM sales s
JOIN markets m ON s.Country = m.market
JOIN products p ON s.StockCode = p.sku
GROUP BY s.week, p.sku, m.market;
